"""관심종목/매수·매도 조건 저장소 (config/watchlist.json)."""
import json
from typing import Any, Dict, List, Optional

from .conditions import validate_condition_params
from .paths import WATCHLIST_FILE

MAX_STOCKS = 20
MAX_CONDITIONS_PER_SIDE = 10


def _load_raw() -> Dict[str, Any]:
    if not WATCHLIST_FILE.exists():
        return {"stocks": []}
    with open(WATCHLIST_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_raw(data: Dict[str, Any]) -> None:
    WATCHLIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(WATCHLIST_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_watchlist() -> List[Dict[str, Any]]:
    return _load_raw().get("stocks", [])


def save_watchlist(stocks: List[Dict[str, Any]]) -> None:
    _save_raw({"stocks": stocks})


def find_stock(stocks: List[Dict[str, Any]], code: str) -> Optional[Dict[str, Any]]:
    for s in stocks:
        if s["code"] == code:
            return s
    return None


def add_stock(code: str, name: str) -> None:
    stocks = load_watchlist()
    if find_stock(stocks, code):
        raise ValueError(f"이미 등록된 종목입니다: {code}")
    if len(stocks) >= MAX_STOCKS:
        raise ValueError(f"관심종목은 최대 {MAX_STOCKS}개까지 등록 가능합니다.")
    stocks.append({"code": code, "name": name, "buy_conditions": [], "sell_conditions": []})
    save_watchlist(stocks)


def remove_stock(code: str) -> None:
    stocks = load_watchlist()
    new_stocks = [s for s in stocks if s["code"] != code]
    if len(new_stocks) == len(stocks):
        raise ValueError(f"등록되지 않은 종목입니다: {code}")
    save_watchlist(new_stocks)


def _side_key(side: str) -> str:
    if side not in ("buy", "sell"):
        raise ValueError("side는 'buy' 또는 'sell' 이어야 합니다.")
    return f"{side}_conditions"


def add_condition(code: str, side: str, cond_type: str, params: Dict[str, Any]) -> str:
    key = _side_key(side)
    validate_condition_params(cond_type, params)
    stocks = load_watchlist()
    stock = find_stock(stocks, code)
    if not stock:
        raise ValueError(f"등록되지 않은 종목입니다: {code}")
    if len(stock[key]) >= MAX_CONDITIONS_PER_SIDE:
        raise ValueError(f"{side} 조건은 종목당 최대 {MAX_CONDITIONS_PER_SIDE}개까지 등록 가능합니다.")
    existing_ids = {c["id"] for c in stock[key]}
    n = 1
    while f"{side[0]}{n}" in existing_ids:
        n += 1
    cond_id = f"{side[0]}{n}"
    stock[key].append({"id": cond_id, "type": cond_type, "enabled": True, "params": params})
    save_watchlist(stocks)
    return cond_id


def remove_condition(code: str, side: str, cond_id: str) -> None:
    key = _side_key(side)
    stocks = load_watchlist()
    stock = find_stock(stocks, code)
    if not stock:
        raise ValueError(f"등록되지 않은 종목입니다: {code}")
    new_conds = [c for c in stock[key] if c["id"] != cond_id]
    if len(new_conds) == len(stock[key]):
        raise ValueError(f"조건을 찾을 수 없습니다: {cond_id}")
    stock[key] = new_conds
    save_watchlist(stocks)


def set_condition_enabled(code: str, side: str, cond_id: str, enabled: bool) -> None:
    key = _side_key(side)
    stocks = load_watchlist()
    stock = find_stock(stocks, code)
    if not stock:
        raise ValueError(f"등록되지 않은 종목입니다: {code}")
    for c in stock[key]:
        if c["id"] == cond_id:
            c["enabled"] = enabled
            save_watchlist(stocks)
            return
    raise ValueError(f"조건을 찾을 수 없습니다: {cond_id}")
