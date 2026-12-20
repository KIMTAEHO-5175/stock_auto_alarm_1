"""보유 중인 전략의 손절·익절가 도달을 장중 실시간으로 감시한다 (작업 스케줄러: StockAlarm_SellWatch).

평일 장 시작 전에 시작해서 15:30 장 마감 후 스스로 종료한다. 보유 기록(data/positions.json)이 있는
종목만 현재가를 조회하므로, 보유 종목이 없으면 KIS API를 부르지 않는다.
- 손절·익절: 당일 저가/고가가 기준가에 닿으면 즉시 [매도 알림] → 보유 기록 정리
- 장대양봉 시가 이탈·이평선 이탈: 종가 기준이라 여기서는 보지 않고 14:00 strategy-check가 점검
매수 당일 포지션은 백테스트(신호일 종가 매수)와 같게 다음 거래일부터 감시한다.
"""
import time
from datetime import datetime
from datetime import time as dtime
from typing import Dict, Optional

from . import positions, state_store
from .kis_client import KisApiError, KisClient
from .notifier import TelegramNotifier
from .settings import load_kis_settings, load_telegram_settings
from .strategies import Strategy, evaluate_intraday_sell, load_strategies

MARKET_OPEN = dtime(9, 0)
MARKET_CLOSE = dtime(15, 30)


def stop_exit_key(strategy_id: str, session: str) -> str:
    """장중 손절로 매도한 날 표시. 14:00 점검은 이 표시가 있으면 그날 재매수 신호를 보지 않는다
    (백테스트도 손절한 날은 다시 사지 않고, 익절한 날만 같은 날 재매수를 허용한다)."""
    return f"strategy:{strategy_id}:stopped:{session}"


class SellWatcher:
    def __init__(self, interval_sec: int = 60, dry_run: bool = False, once: bool = False):
        self.interval_sec = interval_sec
        self.dry_run = dry_run
        self.once = once
        self.kis = KisClient(load_kis_settings())
        self.notifier = None if dry_run else TelegramNotifier(load_telegram_settings())
        self.strategies: Dict[str, Strategy] = {s.id: s for s in load_strategies()}
        self._trading_day: Optional[bool] = None  # 오늘이 거래일인지 (첫 체결 확인 후 확정)

    def _is_trading_day(self, code: str, today: str) -> bool:
        """공휴일에는 현재가 조회가 직전 거래일 값을 돌려주므로, 일봉에 오늘 체결 행이 있는지로 판단한다."""
        if self._trading_day is None:
            rows = self.kis.get_daily_ohlcv(code, 5)
            if rows and rows[-1]["date"] == today and rows[-1]["volume"] > 0:
                self._trading_day = True
            elif datetime.now().time() >= dtime(9, 30):
                self._trading_day = False  # 9:30까지 체결이 없으면 휴장일
        return bool(self._trading_day)

    def _send(self, key: str, text: str) -> None:
        print(text)
        if self.dry_run:
            print("(dry-run: 전송/기록 안 함)")
            return
        if state_store.already_alerted(key):
            print(f"오늘 이미 보낸 알림이라 건너뜀: {key}")
            return
        self.notifier.send(text)
        state_store.mark_alerted(key)

    def check_once(self) -> int:
        """보유 포지션을 한 번 점검한다. 감시한 포지션 수를 돌려준다."""
        today = datetime.now().strftime("%Y%m%d")
        held = {k: p for k, p in positions.load_all().items()
                if k in self.strategies and p["entry_date"] != today}
        if not held:
            return 0
        if not self._is_trading_day(self.strategies[next(iter(held))].code, today):
            return 0
        prices: Dict[str, dict] = {}
        for sid, pos in held.items():
            s = self.strategies[sid]
            try:
                if s.code not in prices:
                    prices[s.code] = self.kis.get_current_price(s.code)
                info = prices[s.code]
                sr = evaluate_intraday_sell(s.sell, pos["entry_price"], info["low"], info["high"])
                if not sr.triggered:
                    continue
                now = datetime.now().strftime("%H:%M:%S")
                price = info["current_price"]
                ret = (price / pos["entry_price"] - 1) * 100
                text = (f"[매도 알림 · {now} 실시간] {s.label} - {sr.reason}\n"
                        f"{sr.detail}\n"
                        f"매수가 {pos['entry_price']:,.0f}원({pos['entry_date'][:4]}-{pos['entry_date'][4:6]}-{pos['entry_date'][6:]})"
                        f" → 현재가 {price:,.0f}원 ({ret:+.2f}%)\n"
                        f"보유 기록을 정리했습니다.")
                self._send(f"strategy:{sid}:sell:{today}", text)
                if not self.dry_run:
                    positions.clear(sid)
                    if sr.reason.startswith("손절"):
                        state_store.mark_alerted(stop_exit_key(sid, today))
            except KisApiError as e:
                print(f"[경고] {s.label} 시세 조회 실패: {e}")
            except Exception as e:  # 텔레그램 실패 등: 보유 기록을 지우지 않았으니 다음 주기에 다시 시도
                print(f"[오류] {s.label} 실시간 매도 감시 중 예외: {e}")
        return len(held)

    def run(self) -> None:
        print(f"---- 실시간 매도 감시 시작: {datetime.now():%Y-%m-%d %H:%M:%S} (주기 {self.interval_sec}초) ----")
        if self.once:
            n = self.check_once()
            print(f"감시한 보유 포지션: {n}개")
            return
        if datetime.now().weekday() >= 5:
            print("주말이라 종료합니다.")
            return
        last_count = -1
        while datetime.now().time() <= MARKET_CLOSE:
            if datetime.now().time() >= MARKET_OPEN:
                try:
                    n = self.check_once()
                    if n != last_count:
                        print(f"[{datetime.now():%H:%M:%S}] 감시 중인 보유 포지션 {n}개")
                        last_count = n
                except Exception as e:
                    print(f"[오류] 실시간 매도 감시 루프 예외: {e}")
                if self._trading_day is False:
                    print("오늘은 휴장일이라 종료합니다.")
                    return
            time.sleep(self.interval_sec)
        print("장 마감으로 실시간 매도 감시를 종료합니다.")
