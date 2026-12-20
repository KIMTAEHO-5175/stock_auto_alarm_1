"""종목별 조건 선정용 간이 백테스트 — 실시간 알림과 같은 evaluate_buy / evaluate_sell 로 매매를 재현한다.

체결 규칙은 연구용 백테스트(hynix_backtest/grid.py simulate, 1회 전량 매수·전량 익절·타임컷 없음)와 같다.
- 매수: 신호일 종가, 수수료 0.015%
- 매도: 손절은 min(시가, 손절가), 익절은 max(시가, 익절가), 장대양봉 시가·이평선 이탈은 종가. 수수료+세금 0.215%
- 손절·이탈로 판 날은 재매수하지 않고, 익절한 날은 같은 날 재매수 가능
"""
from typing import Any, Dict, List, Optional, Sequence

from .strategies import Bar, evaluate_buy, evaluate_sell

CAPITAL = 100_000_000
BUY_FEE = 0.00015
SELL_FEE = 0.00015 + 0.0020
WINDOW = 230  # 매수·매도 평가에 넘기는 최근 일봉 수 (200일선 + lookback·20일 신고가 여유)


def simulate(bars: Sequence[Bar], thresholds: Sequence[float], buy: Dict[str, Any], sell: Dict[str, Any],
             start: int, end: int) -> Dict[str, Any]:
    """bars[start..end] 구간 매매 결과. thresholds[i] = i일 최소 거래대금(원)."""
    cash, sh, basis = float(CAPITAL), 0, 0.0
    setup_open: Optional[float] = None
    peak, mdd, trades, wins = float(CAPITAL), 0.0, 0, 0
    for i in range(start, end + 1):
        b = bars[i]
        win = list(bars[max(0, i - WINDOW):i + 1])
        sold = False
        if sh > 0:
            avg = basis / sh
            sr = evaluate_sell(win, sell, avg, setup_open)
            if sr.triggered:
                if sr.reason.startswith("손절"):
                    px = min(b.open, avg * (1 - float(sell["stop_pct"]) / 100))
                elif sr.reason.startswith("익절"):
                    px = max(b.open, avg * (1 + float(sell["take_profit_pct"]) / 100))
                else:
                    px = b.close
                cash += sh * px * (1 - SELL_FEE)
                wins += px * (1 - SELL_FEE) > avg
                sh, basis, setup_open = 0, 0.0, None
                sold = not sr.reason.startswith("익절")
        if sh == 0 and not sold and len(win) > 30:
            br = evaluate_buy(win, buy, b.close * b.volume, thresholds[i])
            if br.triggered:
                qty = int(min(CAPITAL, cash) // (b.close * (1 + BUY_FEE)))  # 1회 최대 1억 (복리 없음, grid.py와 동일)
                if qty > 0:
                    cash -= qty * b.close * (1 + BUY_FEE)
                    basis = qty * b.close * (1 + BUY_FEE)
                    sh, setup_open = qty, br.setup_open
                    trades += 1
        eq = cash + sh * b.close
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    final = cash + sh * bars[end].close
    return {"ret": round((final / CAPITAL - 1) * 100, 2), "mdd": round(mdd * 100, 2), "trades": trades, "wins": int(wins)}


def select(bars: List[Bar], thresholds: List[float], templates: List[Dict[str, Any]],
           test_days: int = 250, min_days: int = 120) -> Dict[str, Any]:
    """최근 test_days 거래일(부족하면 있는 만큼, min_days 미만이면 제외)에서 템플릿별 성적을 내고 하나를 고른다.
    규칙: 매매 1회 이상 + 1년 수익 > 0 인 조건 중, 상·하반기 모두 손실이 아닌 조건을 우선해 1년 수익 1위.
    수익 난 조건이 없으면 template=None."""
    end = len(bars) - 1
    start = max(end - test_days + 1, 40)
    if end - start + 1 < min_days:
        return {"template": None, "reason": f"일봉 {len(bars)}개로 백테스트 기간 부족", "results": []}
    mid = (start + end) // 2
    results = []
    for t in templates:
        r = simulate(bars, thresholds, t["buy"], t["sell"], start, end)
        r["h1"] = simulate(bars, thresholds, t["buy"], t["sell"], start, mid)["ret"]
        r["h2"] = simulate(bars, thresholds, t["buy"], t["sell"], mid + 1, end)["ret"]
        results.append({"template": t["id"], **r})
    ok = [r for r in results if r["trades"] > 0 and r["ret"] > 0]
    steady = [r for r in ok if r["h1"] >= 0 and r["h2"] >= 0]
    pool = steady or ok
    period = f"{bars[start].date}~{bars[end].date}"
    if not pool:
        return {"template": None, "reason": f"{period} 백테스트에서 수익 난 조건 없음", "results": results, "period": period}
    best = max(pool, key=lambda r: r["ret"])
    return {"template": best["template"], "best": best, "results": results, "period": period}
