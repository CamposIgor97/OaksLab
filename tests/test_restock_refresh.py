"""Restocking must survive frequent market redraws without duplicate purchases."""
import asyncio
import json
import os

import pytest

from browser.interaction import InteractionController
from browser.pokeidle import PokeIdleUI
from browser.session import BrowserSession
from core.state import GameState
from core.timing import ActionKind, TimingConfig
from tests.test_access_browser import FIXTURE, browser_page, config
from tests.test_fixes import stock_engine


browser_test = pytest.mark.skipif(os.getenv('OAKSLAB_BROWSER_TESTS') != '1',
                                reason='set OAKSLAB_BROWSER_TESTS=1 for local Chromium probes')
BUY = {'t': 'shop.buy', 'kind': 'ball', 'id': 1, 'qty': 575}


async def setup(page, tmp_path, *, reply=True):
    await page.set_content(FIXTURE.with_name('access_routes.html').read_text(encoding='utf-8'))
    state = GameState(eu={'balls': {}, 'items': {}})
    cfg = config()
    # Several redraws must happen inside each reaction delay.
    cfg.timing = TimingConfig(samples={kind: [300] for kind in ActionKind})
    session = BrowserSession(tmp_path, 'http://fixture.invalid', 'chrome', lambda *args: None,
                             lambda *args: None, access=cfg, state=lambda: state)
    session.page = page
    session.ui = PokeIdleUI(page, lambda: state)
    session.interactions = InteractionController(page, cfg)
    async def action(data):
        session._frame('out', json.dumps(data['packet']))
        if reply:
            state.eu.update(data['patch'])
            session._frame('in', json.dumps({'t': 'batalha', 'ev': data['events']}))
    await page.expose_function('action', action)
    await page.evaluate("""() => {
        window.redraws = 0; window.trustedBuy = [];
        document.addEventListener('click', ev => {
            if (ev.target.closest('.mk-pal-comprar')) trustedBuy.push(ev.isTrusted);
        });
        window.marketRefresh = setInterval(() => {
            document.querySelectorAll('#mk-modos button, .mk-cat, .mk-qtd input, .mk-pal-comprar')
                .forEach(el => {
                    // Preserve semantic state exactly as the market does on loot updates.
                    const copy = el.cloneNode(true);
                    copy.onclick = el.onclick; copy.oninput = el.oninput;
                    if (el.tagName === 'INPUT') copy.value = el.value;
                    el.replaceWith(copy); redraws++;
                });
        }, 120);
    }""")
    return session


@pytest.mark.browser
@browser_test
def test_continuous_market_redraws_still_buy_exactly_the_requested_batch(tmp_path):
    async def scenario():
        async with browser_page() as page:
            session = await setup(page, tmp_path)
            result = await session.send(BUY)
            assert result['ok'], result
            assert await page.evaluate('packets') == [BUY]
            assert await page.evaluate('trustedBuy') == [True]
            assert await page.evaluate('redraws') >= 10
            assert session.interactions.halted is None
            probe = await session.ui.debug_snapshot()
            assert probe['market']['cards'][0] == {
                'key': 'b1', 'quantity': 575, 'owned': 575, 'can_buy': True}
    asyncio.run(scenario())


@pytest.mark.browser
@browser_test
def test_missing_purchase_receipt_remains_blocked_without_rebuying(tmp_path):
    async def scenario():
        async with browser_page() as page:
            session = await setup(page, tmp_path, reply=False)
            first = await session.send(BUY)
            assert not first['ok'] and first['submitted'] and first['erro'] == 'unknown'
            assert session.interactions.halted
            assert not (await session.send(BUY))['ok']
            assert await page.evaluate('packets') == [BUY]
            assert await page.evaluate('trustedBuy') == [True]
    asyncio.run(scenario())


@pytest.mark.browser
@browser_test
@pytest.mark.parametrize('change', ['quantity', 'budget', 'pause'])
def test_refreshed_purchase_still_checks_quantity_budget_and_pause(tmp_path, change):
    async def scenario():
        async with browser_page() as page:
            session = await setup(page, tmp_path)
            allowed = True
            async def changed():
                nonlocal allowed
                if change == 'quantity':
                    await page.locator('.mk-qtd input').evaluate('el => el.value = "9999"')
                else:
                    allowed = False
            tasks = []
            def observe(row):
                if row.get('event') == 'ready' and row.get('action_type') == 'new_target':
                    tasks.append(asyncio.create_task(changed()))
            session.interactions.emit = session.interactions.input.emit = observe
            if change == 'pause':
                session._can_act = lambda: allowed
            result = await session.send(BUY, valid=lambda: allowed)
            await asyncio.gather(*tasks)
            assert not result['ok'] and not result['submitted']
            assert await page.evaluate('packets') == []
            assert not session.interactions.halted
    asyncio.run(scenario())


def test_unsent_purchase_retries_within_thirty_seconds_without_booking_cost():
    engine, host, clock, task = stock_engine()
    host.cfg.access.mode = 'browser'
    async def not_sent(msg):
        host.sent.append(msg)
        return False
    host.send = not_sent
    for _ in range(10):
        asyncio.run(engine.tick())
        wait = task.retry_at - clock.t
        assert 5 <= wait <= 30
        assert task._pending is None and task.spent_last_hour(clock.t) == 0
        sent = len(host.sent)
        asyncio.run(engine.tick())
        assert len(host.sent) == sent  # no burst inside the retry window
        clock.t = task.retry_at + 0.1


def test_pending_purchase_timeout_keeps_the_transaction_backoff():
    engine, host, clock, task = stock_engine()
    host.cfg.access.mode = 'browser'
    asyncio.run(engine.tick())
    assert task._pending is not None
    clock.t = task._pending.deadline + 0.1
    asyncio.run(engine.tick())
    assert task.retry_at - clock.t >= 60
    assert len(host.sent) == 1
