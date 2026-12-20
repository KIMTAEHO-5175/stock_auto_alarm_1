import time
from datetime import datetime
from datetime import time as dtime
from typing import Any, Dict, List

from . import config, sheets_sync, state_store
from .conditions import MarketSnapshot, evaluate_condition
from .kis_client import KisApiError, KisClient
from .notifier import TelegramNotifier
from .settings import load_kis_settings, load_telegram_settings

MARKET_OPEN = dtime(9, 0)
MARKET_CLOSE = dtime(15, 30)
SHEET_SYNC_INTERVAL_SEC = 1800  # 장중 구글시트 재동기화 주기(30분)

# 이동평균 등 계산에 필요한 파라미터 키
_PERIOD_PARAM_KEYS = ("ma_period", "short_period", "long_period", "avg_period")


def is_market_open(now: datetime = None) -> bool:
    now = now or datetime.now()
    if now.weekday() >= 5:  # 토(5), 일(6)
        return False
    return MARKET_OPEN <= now.time() <= MARKET_CLOSE


class Monitor:
    def __init__(self, poll_interval_sec: int = 15):
        self.poll_interval_sec = poll_interval_sec
        self.kis = KisClient(load_kis_settings())
        self.notifier = TelegramNotifier(load_telegram_settings())
        self._daily_cache: Dict[str, List[Dict[str, Any]]] = {}
        self._daily_cache_date: str = ""
        self._last_sheet_sync: float = 0.0

    def _get_daily_data(self, code: str, needed_period: int) -> List[Dict[str, Any]]:
        today = datetime.now().strftime("%Y%m%d")
        if self._daily_cache_date != today:
            self._daily_cache = {}
            self._daily_cache_date = today
        if code not in self._daily_cache:
            self._daily_cache[code] = self.kis.get_daily_closes(code, count=max(needed_period + 5, 30))
        return self._daily_cache[code]

    @staticmethod
    def _max_period_needed(stock: Dict[str, Any]) -> int:
        periods = [0]
        for cond in stock["buy_conditions"] + stock["sell_conditions"]:
            params = cond["params"]
            for key in _PERIOD_PARAM_KEYS:
                if key in params:
                    periods.append(int(params[key]))
        return max(periods)

    def check_once(self) -> None:
        stocks = config.load_watchlist()
        for stock in stocks:
            code, name = stock["code"], stock["name"]
            try:
                price_info = self.kis.get_current_price(code)
            except KisApiError as e:
                print(f"[경고] {name}({code}) 시세 조회 실패: {e}")
                continue

            needed_period = self._max_period_needed(stock)
            daily_rows: List[Dict[str, Any]] = []
            if needed_period > 0:
                try:
                    daily_rows = self._get_daily_data(code, needed_period)
                except KisApiError as e:
                    print(f"[경고] {name}({code}) 일별시세 조회 실패: {e}")

            snap = MarketSnapshot(
                code=code,
                name=name or price_info.get("name", code),
                current_price=price_info["current_price"],
                prev_close=price_info["prev_close"],
                change_pct=price_info["change_pct"],
                volume=price_info["volume"],
                daily_closes=[r["close"] for r in daily_rows],
                daily_volumes=[r["volume"] for r in daily_rows],
            )

            self._check_conditions(stock, "buy", snap)
            self._check_conditions(stock, "sell", snap)

    def _check_conditions(self, stock: Dict[str, Any], side: str, snap: MarketSnapshot) -> None:
        key = f"{side}_conditions"
        label = "매수" if side == "buy" else "매도"
        for cond in stock[key]:
            if not cond.get("enabled", True):
                continue
            result = evaluate_condition(cond["type"], snap, cond["params"])
            if not result.triggered:
                continue
            state_key = f"{stock['code']}:{side}:{cond['id']}"
            if state_store.already_alerted(state_key):
                continue
            text = f"[{label} 알림] {result.message}"
            try:
                self.notifier.send(text)
                print(f"알림 전송: {text}")
            except Exception as e:
                print(f"[오류] 텔레그램 전송 실패: {e}")
                continue
            state_store.mark_alerted(state_key)

    def _maybe_sync_sheet(self) -> None:
        now = time.monotonic()
        if now - self._last_sheet_sync < SHEET_SYNC_INTERVAL_SEC:
            return
        self._last_sheet_sync = now
        try:
            result = sheets_sync.sync_from_sheet()
            if result != "변경 사항 없음.":
                print(f"[시트 동기화] {result}")
        except sheets_sync.SheetSyncError as e:
            print(f"[경고] 시트 동기화 실패, 기존 설정 유지: {e}")
        except Exception as e:
            print(f"[오류] 시트 동기화 중 예외: {e}")

    def run_forever(self) -> None:
        print("주식 알림 모니터링을 시작합니다. (Ctrl+C로 종료)")
        while True:
            try:
                self._maybe_sync_sheet()
                if is_market_open():
                    self.check_once()
                else:
                    print(f"[{datetime.now():%H:%M:%S}] 장 운영시간이 아닙니다. 대기 중...")
            except Exception as e:
                print(f"[오류] 모니터링 루프 예외: {e}")
            time.sleep(self.poll_interval_sec)
