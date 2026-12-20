"""매수/매도 조건 정의 및 평가 로직.

새로운 조건 타입을 추가하려면:
1. `_eval_xxx(snap, params) -> ConditionResult` 함수를 작성
2. CONDITION_EVALUATORS, REQUIRED_PARAMS 에 등록
"""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


@dataclass
class MarketSnapshot:
    code: str
    name: str
    current_price: float
    prev_close: float
    change_pct: float  # 전일 대비 등락률(%)
    volume: int  # 당일 누적 거래량
    daily_closes: List[float]  # 과거 종가 (오래된 -> 최근 순, 당일 미포함)
    daily_volumes: List[int]  # 과거 거래량 (오래된 -> 최근 순, 당일 미포함)


@dataclass
class ConditionResult:
    triggered: bool
    message: str = ""


def simple_moving_average(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / period


def _eval_ma_disparity(snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    """현재가가 N일 이동평균선 대비 threshold_pct% 이상 상승/하락 이격."""
    period = int(params["ma_period"])
    direction = params["direction"]  # "above" | "below"
    threshold = float(params["threshold_pct"])
    ma = simple_moving_average(snap.daily_closes, period)
    if not ma:
        return ConditionResult(False)
    disparity_pct = (snap.current_price - ma) / ma * 100
    if direction == "above" and disparity_pct >= threshold:
        return ConditionResult(
            True,
            f"{snap.name}({snap.code}) 현재가 {snap.current_price:,.0f}원이 {period}일 이동평균 "
            f"{ma:,.0f}원 대비 +{disparity_pct:.2f}% 이격 (기준 +{threshold}% 이상)",
        )
    if direction == "below" and disparity_pct <= -threshold:
        return ConditionResult(
            True,
            f"{snap.name}({snap.code}) 현재가 {snap.current_price:,.0f}원이 {period}일 이동평균 "
            f"{ma:,.0f}원 대비 {disparity_pct:.2f}% 이격 (기준 -{threshold}% 이하)",
        )
    return ConditionResult(False)


def _eval_price_change_pct(snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    """전일 종가 대비 당일 등락률 조건."""
    direction = params["direction"]
    threshold = float(params["threshold_pct"])
    if direction == "above" and snap.change_pct >= threshold:
        return ConditionResult(
            True,
            f"{snap.name}({snap.code}) 전일 대비 {snap.change_pct:.2f}% 상승 (기준 +{threshold}% 이상)",
        )
    if direction == "below" and snap.change_pct <= -threshold:
        return ConditionResult(
            True,
            f"{snap.name}({snap.code}) 전일 대비 {snap.change_pct:.2f}% 하락 (기준 -{threshold}% 이하)",
        )
    return ConditionResult(False)


def _eval_price_target(snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    """특정 가격 돌파 조건."""
    direction = params["direction"]
    target = float(params["target_price"])
    if direction == "above" and snap.current_price >= target:
        return ConditionResult(
            True, f"{snap.name}({snap.code}) 현재가 {snap.current_price:,.0f}원이 목표가 {target:,.0f}원 이상 도달"
        )
    if direction == "below" and snap.current_price <= target:
        return ConditionResult(
            True, f"{snap.name}({snap.code}) 현재가 {snap.current_price:,.0f}원이 목표가 {target:,.0f}원 이하 도달"
        )
    return ConditionResult(False)


def _eval_ma_cross(snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    """단기/장기 이동평균 골든크로스·데드크로스 (당일 현재가를 최근 값으로 포함해 계산)."""
    short_p = int(params["short_period"])
    long_p = int(params["long_period"])
    direction = params["direction"]  # "golden" | "dead"
    closes_today = snap.daily_closes + [snap.current_price]
    if len(snap.daily_closes) < long_p:
        return ConditionResult(False)
    short_today = simple_moving_average(closes_today, short_p)
    long_today = simple_moving_average(closes_today, long_p)
    short_yst = simple_moving_average(snap.daily_closes, short_p)
    long_yst = simple_moving_average(snap.daily_closes, long_p)
    if None in (short_today, long_today, short_yst, long_yst):
        return ConditionResult(False)
    if direction == "golden" and short_yst <= long_yst and short_today > long_today:
        return ConditionResult(True, f"{snap.name}({snap.code}) {short_p}일선이 {long_p}일선을 상향 돌파 (골든크로스)")
    if direction == "dead" and short_yst >= long_yst and short_today < long_today:
        return ConditionResult(True, f"{snap.name}({snap.code}) {short_p}일선이 {long_p}일선을 하향 돌파 (데드크로스)")
    return ConditionResult(False)


def _eval_volume_spike(snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    """당일 거래량이 과거 평균 거래량의 multiplier배 이상 급증."""
    period = int(params["avg_period"])
    multiplier = float(params["multiplier"])
    avg_vol = simple_moving_average([float(v) for v in snap.daily_volumes], period)
    if not avg_vol:
        return ConditionResult(False)
    if snap.volume >= avg_vol * multiplier:
        return ConditionResult(
            True,
            f"{snap.name}({snap.code}) 거래량 {snap.volume:,}주가 {period}일 평균 거래량 "
            f"{avg_vol:,.0f}주의 {multiplier}배 이상 (급증)",
        )
    return ConditionResult(False)


CONDITION_EVALUATORS: Dict[str, Callable[[MarketSnapshot, Dict[str, Any]], ConditionResult]] = {
    "ma_disparity": _eval_ma_disparity,
    "price_change_pct": _eval_price_change_pct,
    "price_target": _eval_price_target,
    "ma_cross": _eval_ma_cross,
    "volume_spike": _eval_volume_spike,
}

REQUIRED_PARAMS: Dict[str, set] = {
    "ma_disparity": {"ma_period", "direction", "threshold_pct"},
    "price_change_pct": {"direction", "threshold_pct"},
    "price_target": {"direction", "target_price"},
    "ma_cross": {"short_period", "long_period", "direction"},
    "volume_spike": {"avg_period", "multiplier"},
}


def validate_condition_params(cond_type: str, params: Dict[str, Any]) -> None:
    if cond_type not in CONDITION_EVALUATORS:
        raise ValueError(f"알 수 없는 조건 타입: {cond_type} (사용 가능: {', '.join(CONDITION_EVALUATORS)})")
    missing = REQUIRED_PARAMS[cond_type] - set(params.keys())
    if missing:
        raise ValueError(f"'{cond_type}' 조건에 필요한 파라미터가 없습니다: {', '.join(sorted(missing))}")


def evaluate_condition(cond_type: str, snap: MarketSnapshot, params: Dict[str, Any]) -> ConditionResult:
    evaluator = CONDITION_EVALUATORS.get(cond_type)
    if evaluator is None:
        return ConditionResult(False)
    return evaluator(snap, params)
