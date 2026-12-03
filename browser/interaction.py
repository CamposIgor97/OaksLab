"""Serialized, observable browser actions with a separate readiness/reaction/outcome loop."""
from __future__ import annotations

import asyncio
import math
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Awaitable, Callable, Literal

from playwright.async_api import Error as BrowserError, TimeoutError as BrowserTimeout

from core.timing import AccessConfig, ActionKind, TimingContext, TimingPolicy

Guard = Callable[[], bool]
Probe = Callable[[], Awaitable["Outcome"]]
Emit = Callable[[dict], None]


class Outcome(StrEnum):
    WAIT = "wait"
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = "unknown"
    REPLAN = "replan"


class ActionStopped(Exception):
    """The current plan is no longer valid; it must be recomputed, never replayed."""


class TargetReplaced(ActionStopped):
    """A UI refresh removed the pinned node before submitting an action."""


@dataclass
class InputStep:
    selector: str
    kind: ActionKind = ActionKind.NEW_TARGET
    method: Literal["click", "press", "text"] = "click"
    value: str = ""
    # Optional UI state already achieved (e.g. the chosen ball is selected).
    skip: Callable[[], Awaitable[bool]] | None = None
    ensure: Callable[[], Awaitable[bool]] | None = None
    # Menu navigation/selection is reversible; only the final action submits.
    commits: bool = True
    # Opt in only for controls with stable semantic identity and a fresh ensure
    # guard (e.g. the same NPC item/quantity). Never for a reused corpse slot.
    refreshable: bool = False


@dataclass
class ActionPlan:
    name: str
    key: str
    steps: list[InputStep]
    outcome: Probe
    valid: Guard = lambda: True
    # Observe-only recovery, explicitly supplied for safe navigation. Never replay
    # an input here; consumed items still require their original confirmation.
    reconcile: Probe | None = None


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    status: str
    submitted: bool = False


class BrowserInput:
    """Only this helper operates mouse/keyboard. Evaluations only observe the DOM."""
    def __init__(self, page, config: AccessConfig, timing: TimingPolicy, emit: Emit,
                 sleep=asyncio.sleep, clock=time.monotonic):
        self.page, self.config, self.timing = page, config, timing
        self.emit, self.sleep, self.clock = emit, sleep, clock
        self.position: tuple[float, float] | None = None
        self.dispatched = False

    async def check(self, valid: Guard) -> None:
        if not valid() or self.page.is_closed():
            raise ActionStopped("state changed or actions paused")
        if self.config.hidden_tab == "pause":
            visible = await self.page.evaluate("() => document.visibilityState === 'visible'")
            if not visible:
                raise ActionStopped("tab hidden")

    async def move(self, x: float, y: float, duration_ms: float, valid: Guard) -> None:
        origin = self.position or (x, y)
        steps = max(1, min(120, math.ceil(duration_ms / 16)))
        for i in range(1, steps + 1):
            await self.check(valid)
            f = i / steps
            await self.page.mouse.move(origin[0] + (x - origin[0]) * f,
                                       origin[1] + (y - origin[1]) * f)
            if duration_ms:
                await self.sleep(duration_ms / steps / 1000)
        self.position = (x, y)

    async def perform(self, step: InputStep, valid: Guard, context: TimingContext, before_input=None) -> bool:
        await self.check(valid)
        if step.skip and await step.skip():
            return False
        if before_input is not None:
            await before_input()
            await self.check(valid)
        target = self.page.locator(step.selector)
        # An ElementHandle deliberately pins this exact node: a replacement with the
        # same slot/selector during reaction must not receive the old decision.
        handle = await target.element_handle(timeout=self.config.ready_timeout_ms)
        if handle is None:
            raise ActionStopped("target missing")
        try:
            await handle.click(trial=True, timeout=self.config.ready_timeout_ms)
            await self.check(valid)
            ready_at = self.clock()
            delay = self.timing.delay_ms(step.kind, context)
            self.emit({"event": "ready", "action_type": step.kind.value, "delay_ms": delay})
            await self.sleep(delay / 1000)
            await self.check(valid)
            if not await handle.evaluate("el => el.isConnected"):
                raise TargetReplaced("target replaced during reaction")
            await handle.click(trial=True, timeout=self.config.ready_timeout_ms)
            box = await handle.bounding_box()
            if not box:
                raise TargetReplaced("target no longer visible")
            center = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            distance = math.dist(self.position, center) if self.position else 0
            sample = self.timing.pointer(distance)
            point = {"x": box["width"] * sample.x, "y": box["height"] * sample.y}
            await self.move(box["x"] + point["x"], box["y"] + point["y"], sample.movement_ms, valid)
            await handle.click(trial=True, position=point, timeout=self.config.ready_timeout_ms)
            await self.check(valid)
            if step.ensure and not await step.ensure():
                raise ActionStopped("control value changed during reaction")
            if not await handle.evaluate("el => el.isConnected"):
                raise TargetReplaced("target replaced before input")
            # From this point a timeout/cancellation may have occurred after input.
            # The controller will stop instead of blindly duplicating it.
            self.dispatched = self.dispatched or step.commits
            self.emit({"event": "dispatch", "action_type": step.kind.value,
                       "reaction_ms": (self.clock() - ready_at) * 1000})
            if step.method == "click":
                try:
                    await handle.click(position=point, delay=sample.hold_ms,
                                       timeout=self.config.ready_timeout_ms)
                except BaseException:
                    await self.page.mouse.up()
                    raise
            elif step.method == "press":
                try:
                    await handle.press(step.value, delay=sample.hold_ms,
                                       timeout=self.config.ready_timeout_ms)
                except BaseException:
                    await self.page.keyboard.up(step.value)
                    raise
            else:
                await handle.click(position=point, timeout=self.config.ready_timeout_ms)
                await self.check(valid)
                await handle.press("ControlOrMeta+A", timeout=self.config.ready_timeout_ms)
                if step.value:
                    await self.page.keyboard.type(step.value)
                else:
                    await handle.press("Backspace", timeout=self.config.ready_timeout_ms)
        finally:
            await handle.dispose()
        return True


class InteractionController:
    def __init__(self, page, config: AccessConfig, *, emit: Emit = lambda row: None,
                 before_input=None, sleep=asyncio.sleep, clock=time.monotonic):
        self.config, self.emit, self.sleep, self.clock = config, emit, sleep, clock
        self.timing = TimingPolicy(config.timing)
        self.input = BrowserInput(page, config, self.timing, emit, sleep, clock)
        self._lock = asyncio.Lock()
        self.pending: str | None = None
        self.halted: str | None = None
        self._halted_plan: ActionPlan | None = None
        self._last_key: str | None = None
        self._burst = 0
        self.before_input = before_input

    @property
    def halted_action(self) -> str | None:
        return self._halted_plan.name if self._halted_plan else None

    @property
    def can_reconcile(self) -> bool:
        return bool(self._halted_plan and self._halted_plan.reconcile)

    def _halt(self, plan: ActionPlan, reason: str) -> None:
        self._halted_plan = plan
        self.halted = f"{plan.name}: {reason}"

    async def _reconcile(self, plan: ActionPlan, active: Guard) -> Outcome:
        if plan.reconcile is None:
            return Outcome.UNKNOWN
        try:
            async with asyncio.timeout(self.config.ready_timeout_ms / 1000):
                await self.input.check(active)
                result = await plan.reconcile()
                await self.input.check(active)
                if result in (Outcome.SUCCESS, Outcome.FAILURE, Outcome.REPLAN):
                    return result
        except (TimeoutError, ActionStopped, BrowserError):
            pass
        return Outcome.UNKNOWN

    async def recover(self, active: Guard = lambda: True) -> Outcome | None:
        """Reconcile a late navigation result without sending another input."""
        async with self._lock:
            if not self.halted or not self.can_reconcile:
                return None
            plan = self._halted_plan
            outcome = await self._reconcile(plan, active)
            if outcome == Outcome.UNKNOWN:
                return None
            self.halted = None
            self._halted_plan = None
            self.emit({"event": "outcome", "action": plan.name, "outcome": outcome.value})
            return outcome

    async def execute(self, plan: ActionPlan, active: Guard = lambda: True) -> ActionResult:
        async with self._lock:
            if self.halted:
                return ActionResult(False, self.halted)
            self.pending = plan.name
            self.input.dispatched = False
            try:
                for step in plan.steps:
                    for attempt in range(self.config.max_ready_attempts):
                        try:
                            performed = await self.input.perform(step, lambda: active() and plan.valid(),
                                TimingContext(plan.key == self._last_key, attempt, self._burst), self.before_input)
                            if performed and self.config.timing.burst_size and self._burst >= self.config.timing.burst_size:
                                self._burst = 0
                            break
                        except (BrowserError, TargetReplaced) as exc:
                            # The live market rebuilds its controls when loot or stock
                            # changes. Reacquire reversible preparation or an explicitly
                            # guarded stable control, and only before any submission.
                            retryable = isinstance(exc, BrowserTimeout) or (
                                (not step.commits or step.refreshable) and (isinstance(exc, TargetReplaced)
                                    or "not attached to the DOM" in str(exc)))
                            if not retryable or self.input.dispatched or attempt + 1 >= self.config.max_ready_attempts:
                                raise
                            await self.sleep(self.timing.delay_ms(ActionKind.RECOVERY,
                                TimingContext(failures=attempt)) / 1000)
                deadline = self.clock() + self.config.outcome_timeout_ms / 1000
                while True:
                    await self.input.check(active)
                    try:
                        async with asyncio.timeout(max(0.001, deadline - self.clock())):
                            outcome = await plan.outcome()
                    except TimeoutError:
                        outcome = Outcome.UNKNOWN
                    if outcome != Outcome.WAIT:
                        break
                    if self.clock() >= deadline:
                        outcome = Outcome.UNKNOWN
                        break
                    await self.sleep(0.05)
                if outcome == Outcome.UNKNOWN:
                    outcome = await self._reconcile(plan, active)
                self.emit({"event": "outcome", "action": plan.name, "outcome": outcome.value})
                if outcome == Outcome.UNKNOWN:
                    self._halt(plan, "outcome unknown; inspect the game and reopen the account")
                if outcome == Outcome.SUCCESS:
                    await self.sleep(self.timing.delay_ms(ActionKind.RESULT) / 1000)
                    self._last_key = plan.key
                    self._burst += 1
                    if self.config.timing.burst_size and self._burst > self.config.timing.burst_size:
                        self._burst = 1
                return ActionResult(outcome == Outcome.SUCCESS, outcome.value, self.input.dispatched)
            except asyncio.CancelledError:
                if self.input.dispatched:
                    self._halt(plan, "cancelled after input; inspect before reopening")
                raise
            except (ActionStopped, BrowserError) as exc:
                reason = str(exc).splitlines()[0]
                if self.input.dispatched:
                    self._halt(plan, "interrupted after input; inspect the game and reopen the account")
                self.emit({"event": "stopped", "action": plan.name, "reason": type(exc).__name__})
                return ActionResult(False, self.halted or reason, self.input.dispatched)
            finally:
                self.pending = None
