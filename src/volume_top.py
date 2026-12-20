"""전일 거래량 10위 + 외국인 순매수 10위(코스피·코스닥 각각) 종목에 '종목당 조건 1개'로 매수·매도 알림.

1) 평일 16:10 `volume-top-refresh` (작업 스케줄러 StockAlarm_VolumeTop_1610), 장 마감 후:
   - KIS 거래량순위(FHPST01710000)와 외국인 순매수 순위(FHPTJ04400000, 금액 기준)를 시장별로 받아
     거래량 10위와 외국인 순매수 10위를 합친다 (겹치면 한 번, 시장별 최대 20종목).
   - 종목마다 config/strategies.json 의 기존 조건 8개(하이닉스·비나텍·OCI홀딩스·금호건설의 최고수익/안정형)를
     최근 1년 일봉으로 백테스트해서(backtest.py, 실시간과 같은 판정 함수) 성적이 가장 좋은 조건 1개를 고른다.
   - 결과를 data/volume_top/<거래일>.json 에 저장한다.
2) 다음 거래일 14:00 strategy-check: 저장된 종목마다 고른 조건 하나로 매수를 점검하고, 보유 중이면 그 조건의
   매도 규칙으로 점검한다. 전략 id는 종목당 하나 `V<종목코드>` (목록은 config/volume_strategies.json).
- 매수 후 순위에서 빠져도 매도 신호가 나올 때까지 계속 추적하고, 보유 중엔 조건을 바꾸지 않는다.
- ETF·ETN·스팩·우선주는 빼고 다음 순위로 채운다. 이미 개별 알림 중인 종목은 순위에 세되 중복 점검하지 않는다.
- 최소 거래대금은 '1,000억 × 종목 시총 / SK하이닉스 시총' (시총 비례).
"""
import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import backtest
from .kis_client import REQUEST_TIMEOUT_SEC, KisApiError, KisClient, _request
from .paths import DATA_DIR, STRATEGIES_FILE, VOLUME_STRATEGIES_FILE
from .strategies import Bar

TOP_N = 10
MARKETS = (("코스피", "0001"), ("코스닥", "1001"))
ID_PREFIX = "V"  # 거래량·외국인 상위 전략 id: V<종목코드> (종목당 1개)
SNAPSHOT_DIR = DATA_DIR / "volume_top"
CALENDAR_CODE = "005930"  # 거래일 판정용
REF_CODE = "000660"       # 최소 거래대금 시총 비례 기준 (SK하이닉스)
REF_TRADE_VALUE = 1e11
HISTORY_BARS = 480        # 1년 백테스트 + 200일선 계산 여유

_EXCLUDE = re.compile(
    r"^(KODEX|TIGER|KBSTAR|RISE|ACE|SOL|HANARO|KOSEF|ARIRANG|PLUS|TIMEFOLIO|KIWOOM|1Q|WON|BNK|파워|마이티|히어로즈|"
    r"에셋플러스|TRUSTON|UNICORN|VITA|DAISHIN|FOCUS|KCGI|마이다스|더제이|TREX|HK)\b|ETN|ETF|스팩|선물|인버스|레버리지"
)


def is_volume_id(sid: str) -> bool:
    """V005930 (현재) 또는 V005930_126340_best (2026-11-23~27 조합별 방식) 형식."""
    return sid.startswith(ID_PREFIX) and len(sid) >= 7 and sid[1:7].isalnum() and (len(sid) == 7 or sid[7] == "_")


def excluded(name: str) -> bool:
    return bool(_EXCLUDE.search(name)) or name.endswith("우") or re.search(r"우[A-C]$", name) is not None


def _get(kis: KisClient, path: str, tr_id: str, params: Dict[str, str]) -> List[Dict[str, Any]]:
    kis._throttle()
    resp = _request("GET", f"{kis.base_url}/uapi/domestic-stock/v1/quotations/{path}",
                    headers=kis._headers(tr_id), params=params, timeout=REQUEST_TIMEOUT_SEC)
    if resp.status_code != 200:
        raise KisApiError(f"{path} 조회 실패: {resp.status_code} {resp.text}")
    body = resp.json()
    if body.get("rt_cd") != "0":
        raise KisApiError(f"{path} 조회 오류: {body.get('msg1')}")
    return body.get("output") or []


def fetch_volume_rank(kis: KisClient, iscd: str) -> List[Dict[str, Any]]:
    """거래량 상위 30종목 (장 마감 후엔 그날 최종)."""
    out = _get(kis, "volume-rank", "FHPST01710000", dict(
        FID_COND_MRKT_DIV_CODE="J", FID_COND_SCR_DIV_CODE="20171", FID_INPUT_ISCD=iscd, FID_DIV_CLS_CODE="0",
        FID_BLNG_CLS_CODE="0", FID_TRGT_CLS_CODE="111111111", FID_TRGT_EXLS_CLS_CODE="0000000000",
        FID_INPUT_PRICE_1="", FID_INPUT_PRICE_2="", FID_VOL_CNT="", FID_INPUT_DATE_1=""))
    return [dict(rank=int(o["data_rank"]), code=o["mksc_shrn_iscd"], name=o["hts_kor_isnm"].strip(),
                 volume=int(o["acml_vol"])) for o in out]


def fetch_foreign_rank(kis: KisClient, iscd: str) -> List[Dict[str, Any]]:
    """외국인 순매수 금액 상위 (국내기관_외국인 매매종목 가집계). 순매수 금액이 0보다 큰 종목만."""
    out = _get(kis, "foreign-institution-total", "FHPTJ04400000", dict(
        FID_COND_MRKT_DIV_CODE="V", FID_COND_SCR_DIV_CODE="16449", FID_INPUT_ISCD=iscd,
        FID_DIV_CLS_CODE="1", FID_RANK_SORT_CLS_CODE="0", FID_ETC_CLS_CODE="1"))
    rows = [dict(code=o["mksc_shrn_iscd"], name=o["hts_kor_isnm"].strip(),
                 net_buy_mil=int(o.get("frgn_ntby_tr_pbmn") or 0)) for o in out]
    rows = [r for r in rows if r["net_buy_mil"] > 0]
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


def pick_top(rows: List[Dict[str, Any]], tracked_codes: set) -> Tuple[List[Dict[str, Any]], List[str]]:
    """(따로 점검할 종목, 개별 알림과 겹친 종목 설명). 둘을 합쳐 TOP_N개 (ETF·우선주 등은 건너뛰고 다음 순위)."""
    picked, overlap = [], []
    for r in rows:
        if len(picked) + len(overlap) >= TOP_N:
            break
        if excluded(r["name"]):
            continue
        if r["code"] in tracked_codes:
            overlap.append(f"{r['rank']}위 {r['name']}")
        else:
            picked.append(r)
    return picked, overlap


def last_session(kis: KisClient, before: Optional[str] = None) -> str:
    rows = [r for r in kis.get_daily_ohlcv(CALENDAR_CODE, 10) if r["volume"] > 0]
    if before:
        rows = [r for r in rows if r["date"] < before]
    return rows[-1]["date"]


def describe(buy: Dict[str, Any], sell: Dict[str, Any]) -> str:
    """조건 내용으로 만든 이름. 예: '5일선 눌림 반등 / 손절3%·익절20%' (수치를 바꾸면 이름도 따라 바뀜)."""
    parts = []
    if buy.get("close_above_ma"):
        parts.append(f"{buy['close_above_ma']}일선 위")
    if buy.get("ma_fast_over_slow"):
        f, s = buy["ma_fast_over_slow"]
        parts.append(f"{f}>{s}일선")
    parts.append(f"{buy['touch_ma']}일선 눌림" + (" 반등" if buy.get("bullish_candle") else ""))
    tp = sell.get("take_profit_pct")
    return "·".join(parts) + f" / 손절{sell['stop_pct']:g}%·" + (f"익절{tp:g}%" if tp else "익절없음")


def templates() -> List[Dict[str, Any]]:
    """기존 조건 8개. 최소 거래대금은 모두 시총 비례로 바꿔 쓴다."""
    data = json.loads(STRATEGIES_FILE.read_text(encoding="utf-8"))
    out = []
    for t in data.get("strategies", []):
        if not t.get("enabled", True):
            continue
        buy = {k: v for k, v in t["buy"].items() if k != "min_trade_value"}
        buy["min_trade_value_mcap_ref"] = REF_CODE
        out.append({"id": t["id"], "label": describe(buy, t["sell"]),
                    "origin": f"{t['name']} {t['combo'].replace('조합', '')}",
                    "buy": buy, "sell": dict(t["sell"])})
    return out


def _bars(kis: KisClient, code: str, session: str) -> List[Bar]:
    return [Bar(**r) for r in kis.get_daily_ohlcv(code, HISTORY_BARS) if r["date"] <= session and r["volume"] > 0]


def refresh(kis: KisClient, tracked_codes: set, log=print) -> Dict[str, Any]:
    """장 마감 후: 거래량·외국인 상위 종목을 고르고 종목마다 조건 1개를 백테스트로 선정해 저장한다."""
    session = last_session(kis)
    tpls = templates()
    ref_bars = {b.date: b.close for b in _bars(kis, REF_CODE, session)}
    ref_info = kis.get_current_price(REF_CODE)
    ref_shares = ref_info["market_cap"] * 1e8 / ref_info["current_price"]
    snap: Dict[str, Any] = {"date": session, "fetched_at": datetime.now().isoformat(timespec="seconds"),
                            "markets": {}, "picks": [], "skipped": [], "overlap": []}
    for market, iscd in MARKETS:
        vol, frg = fetch_volume_rank(kis, iscd), fetch_foreign_rank(kis, iscd)
        snap["markets"][market] = {"volume": vol, "foreign": frg}
        merged: Dict[str, Dict[str, Any]] = {}
        for kind, rows in (("거래량", vol), ("외국인", frg)):
            picked, ov = pick_top(rows, tracked_codes)
            snap["overlap"] += [f"{market} {kind} {x}" for x in ov]
            for r in picked:
                m = merged.setdefault(r["code"], {"code": r["code"], "name": r["name"], "market": market, "tags": []})
                m["tags"].append(f"{kind} {r['rank']}위")
        for m in merged.values():
            try:
                bars = _bars(kis, m["code"], session)
                info = kis.get_current_price(m["code"])
                shares = info["market_cap"] * 1e8 / info["current_price"] if info["current_price"] else 0
                last_ref = None
                thr = []
                for b in bars:
                    last_ref = ref_bars.get(b.date, last_ref)
                    thr.append(REF_TRADE_VALUE * b.close * shares / (last_ref * ref_shares) if last_ref else REF_TRADE_VALUE)
                sel = backtest.select(bars, thr, tpls)
            except Exception as e:
                sel = {"template": None, "reason": f"백테스트 실패: {e}", "results": []}
            m["period"] = sel.get("period")
            m["results"] = sel["results"]
            if sel["template"] is None:
                m["reason"] = sel["reason"]
                snap["skipped"].append(m)
                log(f"  {market} {m['name']} ({', '.join(m['tags'])}): 제외 - {sel['reason']}")
            else:
                m["template"] = sel["template"]
                m["bt"] = sel["best"]
                snap["picks"].append(m)
                b = sel["best"]
                log(f"  {market} {m['name']} ({', '.join(m['tags'])}): {next(x['label'] for x in tpls if x['id'] == sel['template'])} "
                    f"1년 {b['ret']:+.1f}% / MDD {b['mdd']:.1f}% / {b['trades']}회 {b['wins']}승")
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    (SNAPSHOT_DIR / f"{session}.json").write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    return snap


def latest_snapshot(before: str, inclusive: bool = False) -> Optional[Dict[str, Any]]:
    """before(YYYYMMDD) 이전(inclusive면 당일 포함) 날짜로 저장된 가장 최근 순위 중 새 형식(picks 있음)."""
    if not SNAPSHOT_DIR.exists():
        return None
    files = sorted(p for p in SNAPSHOT_DIR.glob("*.json")
                   if p.stem.isdigit() and (p.stem <= before if inclusive else p.stem < before))
    for p in reversed(files):
        snap = json.loads(p.read_text(encoding="utf-8"))
        if "picks" in snap:
            return snap
    return None


def _group(m: Dict[str, Any]) -> str:
    return f"전일 {m['market']} " + "·".join(m["tags"])


def build(snap: Dict[str, Any], held_ids: set) -> Dict[str, Any]:
    """종목당 전략 1개. 보유 중인 종목은 산 때의 조건(매도 규칙)을 그대로 유지한다."""
    tpls = {t["id"]: t for t in templates()}
    saved = {s["id"]: s for s in load_saved()}
    strategies: List[Dict[str, Any]] = []
    for m in snap["picks"]:
        sid = f"{ID_PREFIX}{m['code']}"
        if sid in held_ids and sid in saved:
            s = dict(saved[sid])
            s["group"] = _group(m)
        else:
            t = tpls.get(m["template"])
            if t is None:
                continue
            b = m["bt"]
            s = dict(id=sid, code=m["code"], name=m["name"], combo=t["label"], enabled=True,
                     buy=t["buy"], sell=t["sell"], group=_group(m),
                     note=f"조건 선정 백테스트({m.get('period') or '최근 1년'}): {b['ret']:+.1f}% / MDD {b['mdd']:.1f}% / "
                          f"{b['trades']}회 {b['wins']}승")
        strategies.append(s)
    ids = {s["id"] for s in strategies}
    for sid in held_ids:  # 보유 중인데 오늘 목록에 없는 종목: 이전 목록 그대로 매도 점검
        if sid not in ids and sid in saved:
            s = dict(saved[sid])
            s["group"] = "보유 추적"
            strategies.append(s)
    return {"rank_date": snap["date"], "snap": snap, "strategies": strategies}


def load_saved() -> List[Dict[str, Any]]:
    if not VOLUME_STRATEGIES_FILE.exists():
        return []
    try:
        return json.loads(VOLUME_STRATEGIES_FILE.read_text(encoding="utf-8")).get("strategies", [])
    except Exception:
        return []


def save(data: Dict[str, Any]) -> None:
    VOLUME_STRATEGIES_FILE.write_text(json.dumps({"rank_date": data["rank_date"], "strategies": data["strategies"]},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
