import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.conditions import MarketSnapshot, evaluate_condition, simple_moving_average


def make_snapshot(**overrides) -> MarketSnapshot:
    base = dict(
        code="005930",
        name="삼성전자",
        current_price=100.0,
        prev_close=95.0,
        change_pct=5.26,
        volume=1_000_000,
        daily_closes=[90, 92, 94, 96, 98],
        daily_volumes=[500_000, 550_000, 600_000, 650_000, 700_000],
    )
    base.update(overrides)
    return MarketSnapshot(**base)


def test_simple_moving_average():
    assert simple_moving_average([1, 2, 3, 4, 5], 5) == 3
    assert simple_moving_average([1, 2, 3], 5) is None


def test_ma_disparity_sell_trigger():
    # 5일 이동평균 = (90+92+94+96+98)/5 = 94, 현재가 100 -> +6.38% 이격
    snap = make_snapshot(current_price=100.0)
    result = evaluate_condition(
        "ma_disparity", snap, {"ma_period": 5, "direction": "above", "threshold_pct": 3.0}
    )
    assert result.triggered
    assert "삼성전자" in result.message


def test_ma_disparity_no_trigger_below_threshold():
    snap = make_snapshot(current_price=95.0)  # (95-94)/94 = 1.06%
    result = evaluate_condition(
        "ma_disparity", snap, {"ma_period": 5, "direction": "above", "threshold_pct": 3.0}
    )
    assert not result.triggered


def test_ma_disparity_buy_trigger_below():
    snap = make_snapshot(current_price=85.0)  # (85-94)/94 = -9.57%
    result = evaluate_condition(
        "ma_disparity", snap, {"ma_period": 5, "direction": "below", "threshold_pct": 3.0}
    )
    assert result.triggered


def test_price_change_pct():
    snap = make_snapshot(change_pct=5.26)
    assert evaluate_condition(
        "price_change_pct", snap, {"direction": "above", "threshold_pct": 5.0}
    ).triggered
    assert not evaluate_condition(
        "price_change_pct", snap, {"direction": "above", "threshold_pct": 10.0}
    ).triggered


def test_price_target():
    snap = make_snapshot(current_price=100.0)
    assert evaluate_condition(
        "price_target", snap, {"direction": "above", "target_price": 100.0}
    ).triggered
    assert not evaluate_condition(
        "price_target", snap, {"direction": "above", "target_price": 101.0}
    ).triggered


def test_ma_cross_golden():
    # 과거 종가: 단기(2일) < 장기(4일) 였다가, 오늘 현재가 포함시 단기 > 장기로 역전
    closes = [100, 90, 80, 70]  # 어제까지: short(2)=(80+70)/2=75, long(4)=(100+90+80+70)/4=85 -> short<long
    snap = make_snapshot(daily_closes=closes, current_price=200.0)
    # 오늘 포함 4일: [90,80,70,200] long4=110, short2=(70+200)/2=135 -> short>long : golden
    result = evaluate_condition(
        "ma_cross", snap, {"short_period": 2, "long_period": 4, "direction": "golden"}
    )
    assert result.triggered


def test_volume_spike():
    snap = make_snapshot(volume=2_000_000, daily_volumes=[500_000, 500_000, 500_000])
    result = evaluate_condition("volume_spike", snap, {"avg_period": 3, "multiplier": 2.0})
    assert result.triggered

    snap2 = make_snapshot(volume=900_000, daily_volumes=[500_000, 500_000, 500_000])
    result2 = evaluate_condition("volume_spike", snap2, {"avg_period": 3, "multiplier": 2.0})
    assert not result2.triggered


def test_unknown_condition_type_returns_false():
    snap = make_snapshot()
    result = evaluate_condition("no_such_type", snap, {})
    assert not result.triggered
