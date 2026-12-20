"""구글시트(종목/조건 관리 시트) -> config/watchlist.json 동기화.

시트는 "링크가 있는 모든 사용자 - 뷰어"로 공유되어 있어야 하며,
gviz CSV 내보내기 엔드포인트를 통해 인증 없이 읽어온다.
"""
import csv
import hashlib
import io
import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests

from . import config
from .conditions import validate_condition_params
from .notifier import TelegramNotifier
from .settings import load_sheets_settings, load_telegram_settings

CODE_RE = re.compile(r"^\d{6}$")

STOCK_SHEET = "종목"
STOCK_HEADERS = ["종목코드", "종목명", "활성화"]

# (탭 이름, 조건 타입, 파라미터 컬럼 순서) - 탭/행 순서가 조건 id(b1,b2.../s1,s2...) 부여 순서를 결정한다.
CONDITION_SHEETS = [
    ("MA괴리율", "ma_disparity", ["ma_period", "direction", "threshold_pct"]),
    ("전일대비등락률", "price_change_pct", ["direction", "threshold_pct"]),
    ("목표가", "price_target", ["direction", "target_price"]),
    ("이동평균교차", "ma_cross", ["short_period", "long_period", "direction"]),
    ("거래량급증", "volume_spike", ["avg_period", "multiplier"]),
]

_FALSY = {"FALSE", "0", "N", "NO"}


class SheetSyncError(Exception):
    pass


def _stable_condition_id(side: str, cond_type: str, params: Dict[str, Any]) -> str:
    """조건 내용(타입+파라미터) 기반 id. 시트 행 순서가 바뀌어도 같은 조건이면 항상 같은 id를 유지해서,
    state_store의 '오늘 이미 알림 보냄' 기록이 엉뚱한 조건에 잘못 매칭되는 것을 방지한다."""
    payload = cond_type + "|" + "|".join(f"{k}={params[k]}" for k in sorted(params))
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:8]
    return f"{side[0]}_{digest}"


def _is_truthy(raw: str) -> bool:
    return raw.strip().upper() not in _FALSY


def _coerce_value(raw: str) -> Any:
    raw = raw.strip()
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def _pad(row: List[str], length: int) -> List[str]:
    if len(row) < length:
        return row + [""] * (length - len(row))
    return row


def _check_header(tab_name: str, header_row: List[str], expected: List[str]) -> None:
    got = [h.strip() for h in header_row[: len(expected)]]
    if got != expected:
        raise SheetSyncError(
            f"'{tab_name}' 탭의 열 제목이 예상과 다릅니다 (기대: {expected}, 실제: {got}). "
            "시트가 '링크가 있는 모든 사용자 - 뷰어'로 공유되어 있는지, 열 제목을 수정하지 않았는지 확인해주세요."
        )


def _fetch_tab_rows(spreadsheet_id: str, tab_name: str) -> List[List[str]]:
    url = (
        f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={quote(tab_name)}"
    )
    try:
        resp = requests.get(url, timeout=15)
    except requests.RequestException as e:
        raise SheetSyncError(f"'{tab_name}' 탭 조회 중 네트워크 오류: {e}")
    if resp.status_code != 200:
        raise SheetSyncError(
            f"'{tab_name}' 탭을 불러오지 못했습니다 (HTTP {resp.status_code}). "
            "시트가 '링크가 있는 모든 사용자 - 뷰어'로 공유되어 있는지 확인해주세요."
        )
    resp.encoding = "utf-8"
    rows = list(csv.reader(io.StringIO(resp.text)))
    if not rows:
        raise SheetSyncError(f"'{tab_name}' 탭이 비어 있습니다.")
    return rows


def build_watchlist_from_sheet(spreadsheet_id: str) -> List[Dict[str, Any]]:
    stock_rows = _fetch_tab_rows(spreadsheet_id, STOCK_SHEET)
    _check_header(STOCK_SHEET, stock_rows[0], STOCK_HEADERS)

    stocks_by_code: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for row in stock_rows[1:]:
        code, name, active = _pad(row, len(STOCK_HEADERS))[:3]
        code = code.strip()
        if not CODE_RE.match(code):
            continue  # 예시/빈 행
        if not _is_truthy(active):
            continue  # 비활성 종목은 동기화 대상에서 제외
        if code in stocks_by_code:
            raise SheetSyncError(f"'{STOCK_SHEET}' 탭에 종목코드 {code}가 중복되어 있습니다.")
        stocks_by_code[code] = {
            "code": code,
            "name": name.strip() or code,
            "buy_conditions": [],
            "sell_conditions": [],
        }
        order.append(code)

    if len(stocks_by_code) > config.MAX_STOCKS:
        raise SheetSyncError(f"종목이 {len(stocks_by_code)}개로 최대 {config.MAX_STOCKS}개를 초과합니다.")

    for tab_name, cond_type, param_headers in CONDITION_SHEETS:
        expected_headers = ["종목코드", "매수_매도", "활성화"] + param_headers
        rows = _fetch_tab_rows(spreadsheet_id, tab_name)
        _check_header(tab_name, rows[0], expected_headers)

        for row_idx, raw_row in enumerate(rows[1:], start=2):
            row = _pad(raw_row, len(expected_headers))
            code = row[0].strip()
            if not CODE_RE.match(code):
                continue  # 예시/빈 행
            stock = stocks_by_code.get(code)
            if stock is None:
                continue  # 미등록/비활성 종목의 조건은 무시

            side_raw = row[1].strip().lower()
            if side_raw not in ("buy", "sell"):
                raise SheetSyncError(
                    f"'{tab_name}' 탭 {row_idx}행: 매수_매도 값은 buy 또는 sell 이어야 합니다 (입력값: '{row[1]}')."
                )
            enabled = _is_truthy(row[2])
            params = {h: _coerce_value(v) for h, v in zip(param_headers, row[3 : 3 + len(param_headers)])}
            try:
                validate_condition_params(cond_type, params)
            except ValueError as e:
                raise SheetSyncError(f"'{tab_name}' 탭 {row_idx}행: {e}")

            key = f"{side_raw}_conditions"
            if len(stock[key]) >= config.MAX_CONDITIONS_PER_SIDE:
                raise SheetSyncError(
                    f"{stock['name']}({code})의 {side_raw} 조건이 {config.MAX_CONDITIONS_PER_SIDE}개를 초과합니다."
                )
            cond_id = _stable_condition_id(side_raw, cond_type, params)
            if any(c["id"] == cond_id for c in stock[key]):
                raise SheetSyncError(
                    f"'{tab_name}' 탭 {row_idx}행: {stock['name']}({code})에 완전히 동일한 조건이 이미 있습니다 "
                    f"(같은 타입+파라미터를 가진 행이 중복됩니다)."
                )
            stock[key].append({"id": cond_id, "type": cond_type, "enabled": enabled, "params": params})

    return [stocks_by_code[c] for c in order]


def _summarize_changes(old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> Optional[str]:
    old_map = {s["code"]: s for s in old}
    new_map = {s["code"]: s for s in new}
    lines: List[str] = []

    for code, stock in new_map.items():
        if code not in old_map:
            lines.append(f"+ 종목 추가: {stock['name']}({code})")
    for code, stock in old_map.items():
        if code not in new_map:
            lines.append(f"- 종목 삭제: {stock['name']}({code})")
    for code, new_stock in new_map.items():
        old_stock = old_map.get(code)
        if old_stock is None:
            continue
        for side, label in (("buy_conditions", "매수"), ("sell_conditions", "매도")):
            if old_stock[side] != new_stock[side]:
                lines.append(
                    f"~ {new_stock['name']}({code}) {label} 조건 변경 "
                    f"({len(old_stock[side])}개 -> {len(new_stock[side])}개)"
                )
    return "\n".join(lines) if lines else None


def sync_from_sheet(notify_on_change: bool = True) -> str:
    """시트에서 최신 설정을 읽어와 watchlist.json에 반영한다.

    검증 실패 시 SheetSyncError를 던지며, 이 경우 기존 watchlist.json은 그대로 유지된다.
    """
    settings = load_sheets_settings()
    new_stocks = build_watchlist_from_sheet(settings.spreadsheet_id)
    old_stocks = config.load_watchlist()

    if new_stocks == old_stocks:
        return "변경 사항 없음."

    diff_summary = _summarize_changes(old_stocks, new_stocks)
    config.save_watchlist(new_stocks)

    if notify_on_change and diff_summary:
        try:
            TelegramNotifier(load_telegram_settings()).send(
                f"[설정 동기화] 구글시트 변경사항이 반영되었습니다.\n{diff_summary}"
            )
        except Exception:
            pass  # 알림 실패가 동기화 자체를 막지는 않는다

    return diff_summary or "동기화 완료."
