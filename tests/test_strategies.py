from src.strategies import Bar, evaluate_buy, evaluate_sell

BUY_CFG = {"big_pct": 5, "lookback": 5, "depth_pct": 20, "touch_ma": 5}
SELL_CFG = {"stop_pct": 5, "setup_open_stop": True, "take_profit_pct": 20, "trail_mas": [10]}


def _flat(n, price=100.0):
    return [Bar(f"d{i:03d}", price, price + 1, price - 1, price) for i in range(n)]


def _pullback_bars(today_close=104.0, today_low=102.0):
    """평탄한 30일 → 장대양봉(+6%) → 이틀 횡보 → 오늘 5일선까지 눌림."""
    bars = _flat(30)
    bars.append(Bar("d030", 100, 107, 100, 106))
    bars += [Bar("d031", 105, 106, 104, 105), Bar("d032", 105, 106, 104, 105)]
    bars.append(Bar("d033", 105, 105, today_low, today_close))
    return bars


def test_buy_triggers_on_pullback_after_big_candle():
    r = evaluate_buy(_pullback_bars(), BUY_CFG, trade_value=2e11, min_trade_value=1e11)
    assert r.triggered, [c for c in r.checks if not c.ok]
    assert r.setup_open == 100


def test_buy_blocked_by_low_trade_value():
    r = evaluate_buy(_pullback_bars(), BUY_CFG, trade_value=5e10, min_trade_value=1e11)
    assert not r.triggered
    assert [c.name for c in r.checks if not c.ok] == ["거래대금"]


def test_buy_needs_touch_of_moving_average():
    r = evaluate_buy(_pullback_bars(today_close=110, today_low=108), BUY_CFG, 2e11, 1e11)
    assert not r.triggered
    assert "5일선 눌림 지지" in [c.name for c in r.checks if not c.ok]


def test_buy_without_setup_is_rejected():
    bars = _flat(40)
    r = evaluate_buy(bars, BUY_CFG, 2e11, 1e11)
    assert not r.triggered
    assert "최근 5일 선행 상승" in [c.name for c in r.checks if not c.ok]


def test_sell_stop_checked_before_take_profit():
    bars = _flat(20) + [Bar("t", 100, 130, 90, 100)]
    r = evaluate_sell(bars, SELL_CFG, entry_price=100, setup_open=None)
    assert r.triggered and r.reason.startswith("손절")


def test_sell_take_profit():
    bars = _flat(20) + [Bar("t", 110, 121, 109, 115)]
    r = evaluate_sell(bars, SELL_CFG, entry_price=100, setup_open=None)
    assert r.triggered and r.reason.startswith("익절")


def test_sell_setup_open_break():
    bars = _flat(20) + [Bar("t", 100, 101, 98, 99)]
    r = evaluate_sell(bars, SELL_CFG, entry_price=100, setup_open=99.5)
    assert r.triggered and r.reason == "장대양봉 시가 이탈"


def test_sell_trail_requires_all_moving_averages_broken():
    cfg = {**SELL_CFG, "trail_mas": [5, 10]}
    rising = [Bar(f"d{i}", 100 + i, 101 + i, 99 + i, 100 + i) for i in range(20)]
    below_ma5_only = rising + [Bar("t", 117, 118, 116.5, 117)]  # 5일선(117.4) 아래, 10일선(115.2) 위
    assert not evaluate_sell(below_ma5_only, cfg, entry_price=117, setup_open=None).triggered
    below_both = rising + [Bar("t", 113, 114, 112.5, 113)]
    r = evaluate_sell(below_both, cfg, entry_price=113, setup_open=None)
    assert r.triggered and "이탈" in r.reason


def test_no_sell_while_holding_quietly():
    bars = _flat(20) + [Bar("t", 100, 102, 98, 101)]
    assert not evaluate_sell(bars, SELL_CFG, entry_price=100, setup_open=None).triggered


def test_sell_without_take_profit_holds_through_big_gain():
    cfg = {"stop_pct": 8, "setup_open_stop": False, "take_profit_pct": None, "trail_mas": [5, 10]}
    rising = [Bar(f"d{i}", 100 + i, 101 + i, 99 + i, 100 + i) for i in range(20)]
    today = Bar("t", 125, 160, 124, 150)  # +50% 고가여도 익절 없이 보유
    assert not evaluate_sell(rising + [today], cfg, entry_price=100, setup_open=None).triggered


def test_sell_levels_lists_every_exit_rule():
    from src.strategies import sell_levels

    bars = _flat(20) + [Bar("t", 100, 102, 98, 101)]
    lines = sell_levels(bars, SELL_CFG, entry_price=100, setup_open=95)
    assert [x.split(":")[0] for x in lines] == ["손절 -5%", "장대양봉 시가 이탈", "익절 +20%", "종가가 10일선 아래면 매도"]


def test_legacy_position_keys_map_to_stable_combo(tmp_path, monkeypatch):
    import json

    from src import positions

    f = tmp_path / "positions.json"
    f.write_text(json.dumps({"000660": {"entry_price": 1}, "126340_best": {"entry_price": 2}}), encoding="utf-8")
    monkeypatch.setattr(positions, "POSITIONS_FILE", f)
    assert set(positions.load_all()) == {"000660_stable", "126340_best"}


def test_bullish_candle_required_when_configured():
    cfg = {**BUY_CFG, "bullish_candle": True}
    r = evaluate_buy(_pullback_bars(), cfg, 2e11, 1e11)  # 오늘 시가 105 > 현재가 104 → 음봉
    assert not r.triggered
    assert [c.name for c in r.checks if not c.ok] == ["반등 양봉"]


def test_intraday_sell_stop_and_take_profit():
    from src.strategies import evaluate_intraday_sell

    cfg = {"stop_pct": 8, "take_profit_pct": 10, "trail_mas": [5, 10]}
    assert not evaluate_intraday_sell(cfg, 100.0, 93.0, 109.0).triggered
    assert evaluate_intraday_sell(cfg, 100.0, 92.0, 105.0).reason.startswith("손절")
    assert evaluate_intraday_sell(cfg, 100.0, 95.0, 110.1).reason.startswith("익절")
    # 같은 날 둘 다 닿으면 백테스트처럼 손절 우선, 익절 없는 조합은 손절만 본다
    assert evaluate_intraday_sell(cfg, 100.0, 91.0, 111.0).reason.startswith("손절")
    assert not evaluate_intraday_sell({**cfg, "take_profit_pct": None}, 100.0, 95.0, 150.0).triggered


def _watcher(tmp_path, monkeypatch, held, info):
    import json
    from datetime import datetime

    from src import positions, sell_watcher, state_store
    from src.strategies import Strategy

    monkeypatch.setattr(positions, "POSITIONS_FILE", tmp_path / "positions.json")
    monkeypatch.setattr(state_store, "STATE_FILE", tmp_path / "state.json")
    (tmp_path / "positions.json").write_text(json.dumps(held), encoding="utf-8")
    today = datetime.now().strftime("%Y%m%d")

    class FakeKis:
        calls = 0

        def get_current_price(self, code):
            FakeKis.calls += 1
            return info

        def get_daily_ohlcv(self, code, count):
            return [{"date": today, "volume": 100}]

    sent = []
    w = sell_watcher.SellWatcher.__new__(sell_watcher.SellWatcher)
    w.interval_sec, w.dry_run, w.once, w._trading_day = 15, False, True, None
    w.kis = FakeKis()
    w.notifier = type("N", (), {"send": lambda self, t: sent.append(t)})()
    sell = {"stop_pct": 8, "take_profit_pct": 10, "trail_mas": [5, 10]}
    w.strategies = {sid: Strategy(sid, "010060", "OCI홀딩스", "안정형조합", {}, sell) for sid in ("010060_stable", "010060_best")}
    return w, sent, FakeKis, today


def test_sell_watch_stop_clears_position_and_blocks_rebuy(tmp_path, monkeypatch):
    from src import positions, state_store
    from src.sell_watcher import stop_exit_key

    held = {"010060_stable": {"entry_price": 100.0, "entry_date": "20260101", "setup_open": None}}
    info = {"current_price": 93.0, "low": 91.0, "high": 101.0}
    w, sent, _, today = _watcher(tmp_path, monkeypatch, held, info)
    assert w.check_once() == 1
    assert len(sent) == 1 and "실시간" in sent[0] and "손절" in sent[0]
    assert positions.get("010060_stable") is None
    assert state_store.already_alerted(stop_exit_key("010060_stable", today))
    assert w.check_once() == 0  # 이미 정리됐으니 다시 보내지 않음
    assert len(sent) == 1


def test_sell_watch_skips_entry_day_and_no_api_without_positions(tmp_path, monkeypatch):
    from datetime import datetime

    today = datetime.now().strftime("%Y%m%d")
    held = {"010060_best": {"entry_price": 100.0, "entry_date": today, "setup_open": None}}
    w, sent, kis, _ = _watcher(tmp_path, monkeypatch, held, {"current_price": 80.0, "low": 80.0, "high": 120.0})
    assert w.check_once() == 0
    assert sent == [] and kis.calls == 0


def test_sell_watch_take_profit_allows_rebuy(tmp_path, monkeypatch):
    from src import state_store
    from src.sell_watcher import stop_exit_key

    held = {"010060_best": {"entry_price": 100.0, "entry_date": "20260101", "setup_open": None}}
    w, sent, _, today = _watcher(tmp_path, monkeypatch, held, {"current_price": 110.0, "low": 99.0, "high": 110.5})
    w.check_once()
    assert "익절" in sent[0]
    assert not state_store.already_alerted(stop_exit_key("010060_best", today))
