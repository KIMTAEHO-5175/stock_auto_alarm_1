import json

from src import backtest, volume_top
from src.notifier import TelegramNotifier
from src.strategies import Bar


def _rows(names):
    return [dict(rank=i + 1, code=f"{i + 1:06d}", name=n, volume=1) for i, n in enumerate(names)]


def test_pick_top_skips_etf_preferred_and_counts_tracked():
    names = ["삼성전자", "KODEX 레버리지", "삼성전자우", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
    rows = _rows(names)
    picked, overlap = volume_top.pick_top(rows, tracked_codes={rows[3]["code"]})
    assert [r["name"] for r in picked] == ["삼성전자", "B", "C", "D", "E", "F", "G", "H", "I"]
    assert overlap == ["4위 A"]


def _setup(tmp_path, monkeypatch, saved=None):
    strat = tmp_path / "strategies.json"
    strat.write_text(json.dumps({"strategies": [
        {"id": "126340_best", "code": "126340", "name": "비나텍", "combo": "최고수익조합", "enabled": True,
         "buy": {"min_trade_value": 1e11, "big_pct": 5, "lookback": 5, "depth_pct": 20, "touch_ma": 10},
         "sell": {"stop_pct": 8, "trail_mas": [5, 10]}},
    ]}), encoding="utf-8")
    vol = tmp_path / "volume_strategies.json"
    vol.write_text(json.dumps({"strategies": saved or []}), encoding="utf-8")
    monkeypatch.setattr(volume_top, "STRATEGIES_FILE", strat)
    monkeypatch.setattr(volume_top, "VOLUME_STRATEGIES_FILE", vol)


def test_build_one_strategy_per_stock_and_keeps_held(tmp_path, monkeypatch):
    held_old = {"id": "V000002", "code": "000002", "name": "보유종목", "combo": "옛 조건", "enabled": True,
                "buy": {}, "sell": {"stop_pct": 3}, "group": "g", "note": ""}
    gone = dict(held_old, id="V000009", code="000009")
    _setup(tmp_path, monkeypatch, [held_old, gone])
    bt = {"ret": 10.0, "mdd": -5.0, "trades": 3, "wins": 2}
    snap = {"date": "20261127", "picks": [
        {"code": "000001", "name": "A", "market": "코스피", "tags": ["거래량 1위", "외국인 3위"], "template": "126340_best", "bt": bt},
        {"code": "000002", "name": "보유종목", "market": "코스닥", "tags": ["외국인 1위"], "template": "126340_best", "bt": bt},
    ]}
    data = volume_top.build(snap, held_ids={"V000002", "V000009"})
    by_id = {s["id"]: s for s in data["strategies"]}
    assert list(by_id) == ["V000001", "V000002", "V000009"]
    a = by_id["V000001"]
    assert a["combo"] == "10일선 눌림 / 손절8%·익절없음" and a["group"] == "전일 코스피 거래량 1위·외국인 3위"
    assert a["buy"]["min_trade_value_mcap_ref"] == "000660" and "min_trade_value" not in a["buy"]
    assert "+10.0%" in a["note"]
    assert by_id["V000002"]["combo"] == "옛 조건" and by_id["V000002"]["group"] == "전일 코스닥 외국인 1위"  # 보유 중 조건 유지
    assert by_id["V000009"]["group"] == "보유 추적"
    assert volume_top.is_volume_id("V000001") and volume_top.is_volume_id("V000001_126340_best")
    assert not volume_top.is_volume_id("000660_best")


def test_latest_snapshot_uses_previous_day_new_format(tmp_path, monkeypatch):
    monkeypatch.setattr(volume_top, "SNAPSHOT_DIR", tmp_path)
    (tmp_path / "20261119.json").write_text(json.dumps({"date": "20261119", "picks": []}), encoding="utf-8")
    (tmp_path / "20261120.json").write_text(json.dumps({"date": "20261120", "markets": {}}), encoding="utf-8")  # 옛 형식
    (tmp_path / "20261123.json").write_text(json.dumps({"date": "20261123", "picks": []}), encoding="utf-8")
    assert volume_top.latest_snapshot("20261123")["date"] == "20261119"
    assert volume_top.latest_snapshot("20261123", inclusive=True)["date"] == "20261123"


def test_backtest_select_rules():
    bars = [Bar(f"d{i:03d}", 1000 + i, 1010 + i, 990 + i, 1005 + i, 1_000_000) for i in range(300)]
    tpl = {"id": "t", "buy": {"big_pct": 5, "lookback": 5, "depth_pct": 20, "touch_ma": 10},
           "sell": {"stop_pct": 8, "setup_open_stop": False, "take_profit_pct": None, "trail_mas": [20]}}
    # 최소 거래대금을 못 넘으면 매매 0회 → 수익 난 조건 없음 → 제외
    none = backtest.select(bars, [1e30] * len(bars), [tpl])
    assert none["template"] is None and "수익 난 조건 없음" in none["reason"]
    assert none["results"][0]["trades"] == 0
    # 일봉이 짧으면 기간 부족으로 제외
    short = backtest.select(bars[:100], [0.0] * 100, [tpl])
    assert short["template"] is None and "부족" in short["reason"]


def test_notifier_splits_long_messages(monkeypatch):
    sent = []
    n = TelegramNotifier(settings=None)
    monkeypatch.setattr(n, "_send_one", sent.append)
    n.send("\n".join(["가" * 100] * 100))
    assert len(sent) == 3 and all(len(x) <= n.MAX_LEN for x in sent)
