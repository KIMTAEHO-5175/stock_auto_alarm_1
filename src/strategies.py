"""백테스트로 찾은 [최고수익조합]/[안정형조합] 매수/매도 전략 평가 로직 (config/strategies.json).

시뮬레이션과 같은 규칙을 일봉에 적용한다. 장중 실행 시에는 당일 시가/고가/저가/현재가를
'잠정 일봉'으로 마지막에 붙여서 평가한다 (현재가 = 잠정 종가).
"""
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .paths import STRATEGIES_FILE, VOLUME_STRATEGIES_FILE


@dataclass
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int = 0


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class BuyResult:
    triggered: bool
    checks: List[Check]
    setup_open: Optional[float] = None  # 직전 장대양봉 시가 (손절 기준), 없으면 None


@dataclass
class SellResult:
    triggered: bool
    reason: str = ""
    detail: str = ""


@dataclass
class Strategy:
    id: str     # 보유 포지션·중복 알림 키 (예: 000660_best). 같은 종목이라도 조합마다 따로 관리
    code: str
    name: str
    combo: str  # 최고수익조합 / 안정형조합
    buy: Dict[str, Any] = field(default_factory=dict)
    sell: Dict[str, Any] = field(default_factory=dict)
    group: str = ""  # 거래량 상위 전략이면 '거래량 코스피 3위' 등, 개별 종목 전략은 빈 값
    note: str = ""   # 거래량·외국인 상위 전략: 조건 선정 백테스트 성적 (매수 알림에 표시)

    @property
    def label(self) -> str:
        if self.group:
            return f"[{self.group}] {self.name} · {self.combo}"
        return f"[{self.combo}] {self.name}"


def _read(path) -> List[Strategy]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [Strategy(**s) for s in data.get("strategies", []) if s.pop("enabled", True)]


def load_strategies(include_volume: bool = True) -> List[Strategy]:
    """개별 종목 전략(strategies.json) + 거래량 상위 전략(volume_strategies.json, 14:00에 자동 생성)."""
    out = _read(STRATEGIES_FILE)
    return out + _read(VOLUME_STRATEGIES_FILE) if include_volume else out


def sma(closes: List[float], period: int) -> Optional[float]:
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def _gap(price: float, ma: Optional[float]) -> str:
    """현재가가 이평선보다 몇 % 위/아래인지 (신호 없음 사유 알림에서 '얼마나 모자란지' 보이도록)."""
    return f" (현재가가 {(price / ma - 1) * 100:+.1f}%)" if ma else ""


def evaluate_buy(bars: List[Bar], cfg: Dict[str, Any], trade_value: float, min_trade_value: float) -> BuyResult:
    """bars의 마지막 원소(오늘)에 대해 매수 조건을 평가한다."""
    i = len(bars) - 1
    today = bars[i]
    closes = [b.close for b in bars]
    lookback = int(cfg["lookback"])
    big = float(cfg["big_pct"]) / 100
    checks: List[Check] = []

    checks.append(Check("거래대금", trade_value >= min_trade_value,
                        f"{trade_value / 1e8:,.1f}억 (기준 {min_trade_value / 1e8:,.1f}억 이상)"))

    above = cfg.get("close_above_ma")
    if above:
        m = sma(closes, int(above))
        ok = m is not None and today.close > m
        checks.append(Check(f"{above}일선 위", ok, f"현재가 {today.close:,.0f} / {above}일선 {m or 0:,.0f}{_gap(today.close, m)}"))
    order = cfg.get("ma_fast_over_slow")
    if order:
        f, s = sma(closes, int(order[0])), sma(closes, int(order[1]))
        ok = f is not None and s is not None and f > s
        checks.append(Check(f"{order[0]}일선 > {order[1]}일선", ok, f"{f or 0:,.0f} / {s or 0:,.0f}"))

    # 선행 상승: 최근 lookback일(오늘 제외) 안의 장대양봉 또는 20일 신고가
    lo = max(i - lookback, 21)
    big_open = None
    setup_desc = "없음"
    for j in range(lo, i):
        b = bars[j]
        if b.close > b.open and b.close / bars[j - 1].close - 1 >= big:
            big_open = b.open
            setup_desc = f"{b.date} 장대양봉 +{(b.close / bars[j - 1].close - 1) * 100:.1f}%"
        elif b.close > max(closes[j - 20:j]) and big_open is None:
            setup_desc = f"{b.date} 20일 신고가"
    has_setup = setup_desc != "없음"
    checks.append(Check(f"최근 {lookback}일 선행 상승", has_setup, setup_desc))

    peak = max(b.high for b in bars[i - lookback:i])
    depth = float(cfg["depth_pct"]) / 100
    checks.append(Check(f"고점 대비 -{cfg['depth_pct']}% 이내", today.close >= peak * (1 - depth),
                        f"고점 {peak:,.0f} 대비 {(today.close / peak - 1) * 100:+.1f}%"))

    tp = int(cfg["touch_ma"])
    m = sma(closes, tp)
    touch = m is not None and today.low <= m * 1.01 and today.close >= m * 0.995
    checks.append(Check(f"{tp}일선 눌림 지지", touch,
                        f"저가 {today.low:,.0f} / 현재가 {today.close:,.0f} / {tp}일선 {m or 0:,.0f}{_gap(today.close, m)}"))

    if cfg.get("bullish_candle"):
        checks.append(Check("반등 양봉", today.close > today.open,
                            f"시가 {today.open:,.0f} / 현재가 {today.close:,.0f}"))

    if big_open is not None:
        checks.append(Check("장대양봉 시가 위", today.close >= big_open, f"장대양봉 시가 {big_open:,.0f}"))

    return BuyResult(all(c.ok for c in checks), checks, big_open)


def evaluate_sell(bars: List[Bar], cfg: Dict[str, Any], entry_price: float,
                  setup_open: Optional[float]) -> SellResult:
    """보유 중일 때 오늘(bars 마지막) 매도 조건. 백테스트와 같은 순서로 먼저 걸리는 것 하나만 반환."""
    today = bars[-1]
    closes = [b.close for b in bars]
    stop = entry_price * (1 - float(cfg["stop_pct"]) / 100)
    tp_pct = cfg.get("take_profit_pct")  # null 이면 익절 없음 (이탈선으로만 청산)
    target = entry_price * (1 + float(tp_pct) / 100) if tp_pct else None
    if today.low <= stop:
        return SellResult(True, f"손절 -{cfg['stop_pct']}%",
                          f"저가 {today.low:,.0f}원이 손절가 {stop:,.0f}원 이하 (매수가 {entry_price:,.0f}원)")
    if cfg.get("setup_open_stop") and setup_open and today.close < setup_open:
        return SellResult(True, "장대양봉 시가 이탈",
                          f"현재가 {today.close:,.0f}원이 장대양봉 시가 {setup_open:,.0f}원 아래")
    if target is not None and today.high >= target:
        return SellResult(True, f"익절 +{cfg['take_profit_pct']}% (전량)",
                          f"고가 {today.high:,.0f}원이 익절가 {target:,.0f}원 이상 (매수가 {entry_price:,.0f}원)")
    mas = [int(p) for p in cfg["trail_mas"]]
    vals = [sma(closes, p) for p in mas]
    if all(v is not None and today.close < v for v in vals):
        names = "·".join(f"{p}일선" for p in mas)
        return SellResult(True, f"{names} 이탈",
                          f"현재가 {today.close:,.0f}원이 " + ", ".join(f"{p}일선 {v:,.0f}" for p, v in zip(mas, vals)) + " 아래")
    return SellResult(False)


def evaluate_intraday_sell(cfg: Dict[str, Any], entry_price: float, low: float, high: float) -> SellResult:
    """장중 실시간 매도 감시용: 손절·익절만 (당일 저가/고가가 기준가에 닿았는지).
    장대양봉 시가 이탈·이평선 이탈은 종가 기준이라 장중에 판단하지 않고 14:00 점검에서 본다."""
    stop = entry_price * (1 - float(cfg["stop_pct"]) / 100)
    if low and low <= stop:
        return SellResult(True, f"손절 -{cfg['stop_pct']}%",
                          f"저가 {low:,.0f}원이 손절가 {stop:,.0f}원 이하 (매수가 {entry_price:,.0f}원)")
    tp_pct = cfg.get("take_profit_pct")
    if tp_pct:
        target = entry_price * (1 + float(tp_pct) / 100)
        if high >= target:
            return SellResult(True, f"익절 +{tp_pct}% (전량)",
                              f"고가 {high:,.0f}원이 익절가 {target:,.0f}원 이상 (매수가 {entry_price:,.0f}원)")
    return SellResult(False)


def sell_levels(bars: List[Bar], cfg: Dict[str, Any], entry_price: float, setup_open: Optional[float]) -> List[str]:
    """보유 중 매도 조건별 기준가와 현재가 거리 (매도 신호가 없을 때 보유 점검 알림에 쓴다)."""
    close = bars[-1].close
    closes = [b.close for b in bars]

    def gap(level: float) -> str:
        return f"{level:,.0f}원 (현재가 대비 {(level / close - 1) * 100:+.1f}%)"

    lines = [f"손절 -{cfg['stop_pct']}%: {gap(entry_price * (1 - float(cfg['stop_pct']) / 100))}"]
    if cfg.get("setup_open_stop") and setup_open:
        lines.append(f"장대양봉 시가 이탈: {gap(setup_open)}")
    if cfg.get("take_profit_pct"):
        lines.append(f"익절 +{cfg['take_profit_pct']}%: {gap(entry_price * (1 + float(cfg['take_profit_pct']) / 100))}")
    else:
        lines.append("익절: 없음 (이탈선으로만 매도)")
    mas = [int(p) for p in cfg["trail_mas"]]
    vals = [sma(closes, p) for p in mas]
    cond = " 모두" if len(mas) > 1 else ""
    lines.append("종가가 " + "·".join(f"{p}일선" for p in mas) + f"{cond} 아래면 매도: "
                 + ", ".join(f"{p}일선 {gap(v)}" for p, v in zip(mas, vals) if v is not None))
    return lines
