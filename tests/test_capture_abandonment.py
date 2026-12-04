"""A lost throw receipt must not freeze all actions for the rest of a session."""
import asyncio
import json
import os
from types import SimpleNamespace

import pytest

from bot.capture import CORPSE_S, CaptureTask
from browser.interaction import Outcome
from browser.pokeidle import CAPTURE_RETIRE_AFTER_S
from core.instance import Status
from tests import test_phase4 as p4
from tests.test_access_browser import browser_page
from tests.test_access_recovery import BALL, state_tick
from tests.test_capture_recovery import RECEIPT, battle, capture_setup
from tests.test_fixes import make_instance


browser_test = pytest.mark.skipif(os.getenv("OAKSLAB_BROWSER_TESTS") != "1",
                                reason="set OAKSLAB_BROWSER_TESTS=1 for local Chromium probes")


@pytest.mark.browser
@browser_test
def test_missing_receipt_retires_expired_target_and_next_throw_succeeds(tmp_path):
    async def scenario():
        async with browser_page() as page:
            session, state, sent = await capture_setup(page, tmp_path)
            assert (await session.send(BALL))["erro"] == "unknown"
            await state_tick(session)
            assert await session.recover() is None
            session.ui.capture_sent_at -= CAPTURE_RETIRE_AFTER_S
            # Production failure: the connection dropped after the request,
            # then welcome restored play without ever replaying the lost receipt.
            generation = session.ui.world_generation
            session._frame("in", json.dumps({'t': 'welcome', 'hunts': state.hunts,
                                              'estado': dict(state.eu, cheio=True)}))
            assert session.ui.world_generation == generation + 1
            assert await session.recover() == Outcome.ABANDONED
            assert session.interactions.halted is None
            assert session.interactions.last_recovery["outcome"] == "abandoned"
            assert session.ui.capture_receipt is None  # never fabricated a receipt
            assert state.balls[1] == 5 and sent == [BALL]
            assert await page.evaluate("captureClicks") == 1

            next_ball = dict(BALL, slot=2)
            async def next_attempt():
                session._frame("out", json.dumps(next_ball))
                battle(session, dict(RECEIPT, slot=2))
            await page.expose_function("nextCaptureAttempt", next_attempt)
            await page.evaluate("""() => {
                const target = document.createElement('button');
                target.className = 'caido'; target.dataset.slot = '2';
                target.textContent = 'Next corpse';
                target.onclick = async () => {
                    captureClicks++; await nextCaptureAttempt(); target.remove();
                };
                document.querySelector('#caidos-lista').append(target);
            }""")
            assert (await session.send(next_ball))["ok"]
            assert sent == [BALL, next_ball] and await page.evaluate("captureClicks") == 2
            assert not session.interactions.halted
    asyncio.run(scenario())


@pytest.mark.browser
@browser_test
def test_reconnect_invalidates_unsubmitted_capture_plan(tmp_path):
    async def scenario():
        async with browser_page() as page:
            session, state, sent = await capture_setup(page, tmp_path)
            plan = await session.ui.plan(BALL)
            assert plan.valid()
            session._frame("in", json.dumps({'t': 'welcome', 'hunts': state.hunts,
                                              'estado': dict(state.eu, cheio=True)}))
            assert not plan.valid()
            result = await session.interactions.execute(plan)
            assert not result.ok and not result.submitted
            assert not session.interactions.halted and not sent
            assert await page.evaluate('captureClicks') == 0
    asyncio.run(scenario())


@pytest.mark.browser
@browser_test
@pytest.mark.parametrize("missing", ["time", "fresh_state", "known_location", "request", "unique_request",
                                     "target_gone", "hidden_target", "active", "visible_tab"])
def test_abandonment_requires_all_evidence_and_respects_pause(tmp_path, missing):
    async def scenario():
        async with browser_page() as page:
            keep = missing in ("target_gone", "hidden_target")
            session, _, sent = await capture_setup(page, tmp_path, remove=not keep)
            assert (await session.send(BALL))["erro"] == "unknown"
            if missing != "time":
                session.ui.capture_sent_at -= CAPTURE_RETIRE_AFTER_S
            if missing != "fresh_state":
                await state_tick(session, hud="Unknown location" if missing == "known_location" else None)
            if missing == "request":
                session.ui.sent = False
                session.ui.capture_sent_at = None
            if missing == "unique_request":
                session._frame("out", json.dumps(BALL))
            if missing == "hidden_target":
                await page.locator('.caido').evaluate("el => el.style.display = 'none'")
            if missing == "active":
                session._can_act = lambda: False
            if missing == "visible_tab":
                await page.evaluate("Object.defineProperty(document, 'visibilityState', {value: 'hidden'})")
            before = list(sent)
            assert await session.recover() is None
            assert session.interactions.halted and session.interactions.last_recovery is None
            assert sent == before and await page.evaluate("captureClicks") == 1
    asyncio.run(scenario())


@pytest.mark.browser
@browser_test
def test_replaced_generation_can_be_abandoned_but_not_marked_success(tmp_path):
    async def scenario():
        async with browser_page() as page:
            session, _, sent = await capture_setup(page, tmp_path, remove=False)
            assert (await session.send(BALL))["erro"] == "unknown"
            session.ui.capture_sent_at -= CAPTURE_RETIRE_AFTER_S
            battle(session, {"k": "spawn", "slot": 1}, {"k": "morte", "slot": 1})
            await state_tick(session)
            assert await session.recover() == Outcome.ABANDONED
            assert session.ui.capture_receipt is None and sent == [BALL]
            assert await page.locator('.caido').is_visible()
    asyncio.run(scenario())


@pytest.mark.parametrize("submitted", [False, True])
def test_instance_retires_only_possible_submissions(make_instance, submitted):
    async def scenario():
        instance = make_instance()
        instance.cfg.access.mode = 'browser'
        instance.cfg.capture.enabled = True
        instance.cfg.capture.targets = 'all'
        instance.cfg.capture.protect_profit = False
        instance.state = p4.make_state()
        instance.status = Status.ONLINE
        async def send(msg, *, valid):
            assert valid()
            return {'ok': False, 'submitted': submitted, 'erro': 'unknown'}
        instance.session = SimpleNamespace(send=send)
        instance.engine.on_battle_events([p4.spawn(1, 46, 'Paras'), p4.death(1, 'Paras')])
        task = next(t for t in instance.engine.tasks if t.key == 'capture')
        corpse = task.corpses[1]
        assert not await instance.send(BALL)
        assert task.uncertain_throws == int(submitted)
        assert task.throws == int(submitted)
        if submitted:
            assert 1 not in task.corpses and corpse.uncertain
            assert not await instance.send(BALL)  # fresh plan cannot replay this corpse
            task.retire_uncertain(corpse)
            assert task.uncertain_throws == 1  # idempotent accounting
        else:
            assert task.corpses[1] is corpse and not corpse.uncertain
    asyncio.run(scenario())


def test_retirement_does_not_discard_a_new_generation_in_the_same_slot():
    task = CaptureTask()
    task.on_events([p4.spawn(1, 46, 'Paras'), p4.death(1, 'Paras')], lambda _: None)
    old = task.corpses[1]
    task.on_events([p4.spawn(1, 90, 'Shellder'), p4.death(1, 'Shellder')], lambda _: None)
    task.retire_uncertain(old)
    assert task.corpses[1] is not old and task.corpses[1].species_id == 90
    assert task.uncertain_throws == 1


@pytest.mark.parametrize('blocked', ['paused', 'halted'])
def test_expired_corpses_and_species_do_not_accumulate_while_blocked(blocked):
    engine, host, clock, task = p4.setup()
    if blocked == 'paused':
        host.cfg.actions_enabled = False
    else:
        host.action_block_reason = lambda: 'ball.throw: unknown'
    for slot in range(1000):
        clock.t += 1
        engine.on_battle_events([p4.spawn(slot, 46, 'Paras'), p4.death(slot, 'Paras')])
    assert len(task.corpses) <= CORPSE_S
    assert not task.slot_species and not host.sent
    assert task.expired_unattempted == 1000 - len(task.corpses)


def test_repeated_uncertain_attempts_back_off_capture_but_maintenance_runs():
    from tests.test_capture_throughput import setup
    engine, host, task, maintenance, _ = setup()
    for slot in range(3):
        engine.on_battle_events([p4.spawn(slot, 46, 'Paras'), p4.death(slot, 'Paras')])
        task.retire_uncertain(task.corpses[slot])
    asyncio.run(engine.tick())
    assert task.retry_at > engine.clock() and task._silence_pause
    assert maintenance.calls == 1 and not host.sent
