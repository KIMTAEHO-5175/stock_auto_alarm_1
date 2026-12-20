"""평일 14:00에 한 번 실행되는 [최고수익조합]/[안정형조합] 전략 점검 (작업 스케줄러: StockAlarm_Strategy_1400).

전략(종목 × 조합)마다 보유 포지션이 없으면 매수 조건을 평가해 충족 시 알리고 가상 포지션을 기록한다.
포지션이 있으면 매 거래일 매도 조건을 평가해 매도 신호 또는 '보유 유지' 점검 결과를 알린다.
손절·익절가 도달은 sell_watcher가 장중 실시간으로 먼저 알리고, 여기서는 종가 기준 조건(장대양봉 시가·
이평선 이탈)을 보면서 실시간 감시가 놓친 손절·익절도 다시 확인한다 (같은 날 같은 매도 알림은 한 번만).

2026-11-23부터는 그날 코스피·코스닥 거래량 상위 10종목에도 같은 기존 전략을 그대로 적용한다 (volume_top.py).
"""
from datetime import datetime
from typing import Any, Dict

from . import positions, state_store, volume_top
from .kis_client import KisApiError, KisClient
from .notifier import TelegramNotifier
from .sell_watcher import stop_exit_key
from .settings import load_kis_settings, load_telegram_settings
from .strategies import Bar, Strategy, evaluate_buy, evaluate_sell, load_strategies, sell_levels

REF_TRADE_VALUE = 1e11  # 시총 비례 기준의 원본: 1,000억 원
MIN_BARS = 40  # 매수 조건 계산에 필요한 최소 일봉 수 (20일 신고가·lookback 10일 + 여유)


def _fmt_date(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


class StrategyChecker:
    def __init__(self, dry_run: bool = False, last_session: bool = False, use_latest_rank: bool = False):
        self.dry_run = dry_run
        self.use_latest_rank = use_latest_rank  # 테스트용: 오늘 저장한 순위까지 포함해 가장 최근 순위로 점검
        self.last_session = last_session
        self.kis = KisClient(load_kis_settings())
        self.notifier = None if dry_run else TelegramNotifier(load_telegram_settings())
        self._prices: Dict[str, Dict[str, Any]] = {}
        self._daily: Dict[str, list] = {}
        self._no_signal: list = []  # (전략, 현재가, 충족 수, 전체 수, 미충족 Check들) — 신호 없음 사유 알림용
        self._failures: list = []   # 점검 자체가 실패한 전략 (라벨, 사유)
        self._stopped_today: list = []  # 오늘 장중 손절로 매도해 재매수 점검을 건너뛴 전략
        self._session = None
        self._volume_info = None  # 오늘 거래량 상위 목록 (요약 알림용)
        self._short_history: Dict[str, int] = {}  # 일봉이 부족해 점검하지 않은 종목 {코드: 일봉 수}
        # 2026-12-20부터 매수/매도/보유/신호 없음을 모아 마지막에 '점검 리포트' 한 통으로 보낸다 (report.py)
        self._buys: list = []
        self._sells: list = []
        self._holds: list = []

    def _price(self, code: str) -> Dict[str, Any]:
        if code not in self._prices:
            self._prices[code] = self.kis.get_current_price(code)
        return self._prices[code]

    def _bars(self, code: str, info: Dict[str, Any]):
        """(오늘 잠정 일봉을 포함한 bars, 기준 거래일) — 오늘이 거래일이 아니면 (None, None)."""
        if code not in self._daily:
            self._daily[code] = self.kis.get_daily_ohlcv(code, 260)
        rows = self._daily[code]
        today = datetime.now().strftime("%Y%m%d")
        traded_today = info["volume"] > 0
        if rows and rows[-1]["date"] == today and (traded_today or not self.last_session):
            hist = rows[:-1]
            live = Bar(today, info["open"], info["high"], info["low"], info["current_price"], info["volume"])
            return [Bar(**r) for r in hist] + [live], today
        if self.last_session and rows:
            # 테스트용: 장 시작 전엔 일봉에 빈 '오늘' 행이 있고 현재가 조회의 거래대금도 0이라,
            # 빈 행을 빼고 마지막 거래일 값(종가×거래량 근사)으로 평가한다
            if rows[-1]["date"] == today:
                rows = rows[:-1]
            last = rows[-1]
            info["trade_value"] = last["close"] * last["volume"]
            return [Bar(**r) for r in rows], rows[-1]["date"]
        return None, None

    def _min_trade_value(self, s: Strategy, info: Dict[str, Any]) -> float:
        ref = s.buy.get("min_trade_value_mcap_ref")
        if not ref:
            return float(s.buy.get("min_trade_value", 0))
        ref_cap = self._price(ref)["market_cap"]
        return REF_TRADE_VALUE * info["market_cap"] / ref_cap if ref_cap else REF_TRADE_VALUE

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

    def check(self, s: Strategy) -> None:
        info = self._price(s.code)
        bars, session = self._bars(s.code, info)
        if bars is None:
            print(f"{s.label} 오늘은 거래일이 아니라 건너뜁니다.")
            return
        if len(bars) < MIN_BARS and not positions.get(s.id):
            print(f"{s.label} 일봉 {len(bars)}개뿐이라 (신규 상장 등) 점검하지 않습니다.")
            self._short_history[s.code] = len(bars)
            return
        now = datetime.now().strftime("%H:%M")
        pos = positions.get(s.id)
        sold_by_take_profit = False

        if pos and pos["entry_date"] == session:
            print(f"{s.label} 오늘 매수 신호가 나온 종목이라 매도 점검은 다음 거래일 14:00부터 합니다.")
            return
        if pos:
            # 매수 신호 이후에는 매도 신호가 나올 때까지 매 거래일 매도 조건을 점검하고 결과를 리포트에 넣는다
            self._session = session
            price = bars[-1].close
            ret = (price / pos["entry_price"] - 1) * 100
            sr = evaluate_sell(bars, s.sell, pos["entry_price"], pos.get("setup_open"))
            if not sr.triggered:
                levels = sell_levels(bars, s.sell, pos["entry_price"], pos.get("setup_open"))
                self._holds.append(dict(key=f"strategy:{s.id}:hold:{session}", s=s, price=price, ret=ret,
                                        pos=pos, levels=levels))
                return
            self._sells.append(dict(key=f"strategy:{s.id}:sell:{session}", s=s, price=price, ret=ret,
                                    pos=pos, reason=sr.reason, detail=sr.detail))
            sold_by_take_profit = sr.reason.startswith("익절")
            if not sold_by_take_profit:
                return
        elif state_store.already_alerted(stop_exit_key(s.id, session)):
            print(f"{s.label} 오늘 장중 손절로 매도해서 재매수 점검은 다음 거래일부터 합니다.")
            self._stopped_today.append(s)
            self._session = session
            return

        br = evaluate_buy(bars, s.buy, info["trade_value"], self._min_trade_value(s, info))
        if not br.triggered:
            failed = [c for c in br.checks if not c.ok]
            print(f"{s.label} 매수 조건 미충족: {', '.join(c.name for c in failed)}")
            self._no_signal.append((s, bars[-1].close, len(br.checks) - len(failed), len(br.checks), failed))
            self._session = session
            return
        self._session = session
        self._buys.append(dict(key=f"strategy:{s.id}:buy:{session}", s=s, price=bars[-1].close,
                               checks=br.checks, setup_open=br.setup_open, session=session))

    def _volume_strategies(self, fixed) -> list:
        """전일 거래량 10위 + 외국인 순매수 10위 종목, 종목당 조건 1개 (전일 16:10 volume-top-refresh가 선정·저장).
        저장된 순위가 없으면 보유 중인 종목만 점검한다."""
        held = {k for k in positions.load_all() if volume_top.is_volume_id(k)}
        today = datetime.now().strftime("%Y%m%d")

        def to_strategies(rows):
            return [Strategy(**{k: v for k, v in s.items() if k != "enabled"}) for s in rows]

        snap = volume_top.latest_snapshot(today, inclusive=self.use_latest_rank)
        if snap is None:
            print("[경고] 저장된 전일 거래량·외국인 순위가 없습니다 (volume-top-refresh 미실행)")
            self._failures.append(("전일 거래량·외국인 상위", "저장된 순위 없음 - 보유 중인 종목만 점검"))
            return [s for s in to_strategies(volume_top.load_saved()) if s.id in held]
        data = volume_top.build(snap, held)
        if not self.use_latest_rank:
            try:
                expected = volume_top.last_session(self.kis, before=today)
            except Exception:
                expected = snap["date"]
            if snap["date"] != expected:
                print(f"[경고] 전일({expected}) 순위가 저장되지 않아 {snap['date']} 순위로 점검합니다.")
                self._failures.append(("전일 거래량·외국인 상위",
                                       f"{_fmt_date(expected)} 순위 저장 누락 → {_fmt_date(snap['date'])} 순위 사용"))
        if not self.dry_run:
            volume_top.save(data)
        self._volume_info = data
        print(f"{snap['date']} 거래량·외국인 상위 {len(snap['picks'])}종목 점검 (백테스트로 제외 {len(snap['skipped'])}종목)")
        return to_strategies(data["strategies"])

    def run(self) -> None:
        fixed = load_strategies(include_volume=False)
        print(f"---- 전략 점검: {datetime.now():%Y-%m-%d %H:%M:%S} ----")
        strategies = fixed + self._volume_strategies(fixed)
        if not strategies:
            print("점검할 전략이 없습니다.")
            return
        for s in strategies:
            try:
                self.check(s)
            except KisApiError as e:
                print(f"[경고] {s.label} 시세 조회 실패: {e}")
                self._failures.append((s.label, "시세 조회 실패"))
            except Exception as e:
                print(f"[오류] {s.label} 점검 중 예외: {e}")
                self._failures.append((s.label, f"점검 중 오류: {e}"))
        self._send_report()

    def _send_report(self) -> None:
        """매도 → 매수 → 보유 → 신호 없음 순서의 리포트 한 통. 전송에 성공한 뒤에만 보유 기록을 바꾼다
        (전송 실패 시 매수 기록이 남지 않아 다음 14:00에 다시 점검된다)."""
        from . import report

        # 실시간 매도 감시가 이미 보낸 매도 등 오늘 이미 알린 항목은 빼고 기록에도 반영하지 않는다
        sells = [x for x in self._sells if not state_store.already_alerted(x["key"])]
        buys = [x for x in self._buys if not state_store.already_alerted(x["key"])]
        holds = [x for x in self._holds if not state_store.already_alerted(x["key"])]
        session = self._session or datetime.now().strftime("%Y%m%d")
        report_key = f"strategy:report:{session}"
        has_no_signal = bool(self._no_signal or self._failures or self._stopped_today)
        if not (sells or buys or holds or has_no_signal):
            print("보낼 리포트 내용이 없습니다 (거래일이 아니거나 점검 대상 없음).")
            return
        if state_store.already_alerted(report_key) and not (sells or buys):
            print(f"오늘 리포트를 이미 보냈고 새 매수·매도 신호가 없어 건너뜀: {report_key}")
            return

        text = report.build(
            now=datetime.now(), session=session, sells=sells, buys=buys, holds=holds,
            no_signal=self._no_signal, volume_info=self._volume_info, short_history=self._short_history,
            stopped_today=self._stopped_today, failures=self._failures,
        )
        print(text)
        if self.dry_run:
            print("(dry-run: 전송/기록 안 함)")
            return
        try:
            self.notifier.send(text)
        except Exception as e:
            print(f"[오류] 점검 리포트 텔레그램 전송 실패 (보유 기록은 바꾸지 않음): {e}")
            return
        for x in sells:
            positions.clear(x["s"].id)
        for x in buys:
            positions.set_position(x["s"].id, x["price"], x["session"], x["setup_open"], "alert")
        for x in sells + buys + holds:
            state_store.mark_alerted(x["key"])
        state_store.mark_alerted(report_key)
        print("점검 리포트 전송 완료")

    def _send_volume_summary(self) -> None:
        """거래량·외국인 상위 종목 중 매수 신호가 없는 종목의 미충족 사유 (종목당 조건 1개라 종목당 한 묶음)."""
        info = self._volume_info
        if not info:
            return
        now = datetime.now().strftime("%H:%M")
        session = self._session or datetime.now().strftime("%Y%m%d")
        snap = info["snap"]
        items = {x[0].code: x for x in self._no_signal if x[0].group}
        out = [f"[거래량·외국인 상위 신호 없음 · {now}] {_fmt_date(session)} 점검 "
               f"({_fmt_date(snap['date'])} 코스피·코스닥 거래량 10위 + 외국인 순매수 10위)",
               "(매수 신호·보유 종목은 별도 알림. 종목마다 백테스트로 고른 조건 1개 기준)"]
        for market, _ in volume_top.MARKETS:
            block = []
            for m in [p for p in snap["picks"] if p["market"] == market]:
                tags = "·".join(m["tags"])
                if m["code"] in self._short_history:
                    block.append(f"■ {m['name']} ({tags}) - 일봉 부족, 점검 제외")
                    continue
                x = items.get(m["code"])
                if not x:
                    continue  # 매수 신호가 났거나 보유 중이라 다른 알림으로 나감
                s, price, n_ok, n_all, failed = x
                block.append(f"■ {m['name']} ({tags}) 현재가 {price:,.0f}원 · {s.combo} {n_ok}/{n_all} 충족")
                block += [f"  ✗ {c.name}: {c.detail}" for c in failed]
            skipped = [m for m in snap["skipped"] if m["market"] == market]
            if skipped:
                why = lambda m: "일봉 부족" if "부족" in m.get("reason", "") else (
                    "8개 조건 모두 1년 백테스트 손실" if "수익 난 조건 없음" in m.get("reason", "") else m.get("reason", ""))
                block.append("○ 점검 제외: " + ", ".join(f"{m['name']}({'·'.join(m['tags'])}, {why(m)})" for m in skipped))
            if block:
                out.append(f"\n━ {market} ━")
                out += block
        if snap["overlap"]:
            out.append("\n※ " + " / ".join(snap["overlap"]) + ": 개별 알림 중이라 위 개별 알림에서 점검")
        self._send(f"strategy:volnone:{session}", "\n".join(out))

    def _send_no_signal_summary(self) -> None:
        """매수 신호가 없는 (보유하지 않은) 전략들의 미충족 사유를 종목별로 묶어 한 통으로 보낸다.
        보유 중인 전략은 [매도 점검]/[매도 알림]이 따로 나가므로 여기에 넣지 않는다."""
        if not any(not x[0].group for x in self._no_signal) and not self._failures and not self._stopped_today:
            return
        now = datetime.now().strftime("%H:%M")
        session = self._session or datetime.now().strftime("%Y%m%d")
        out = [f"[신호 없음 · {now}] {_fmt_date(session)} 매수·매도 신호가 없는 조합과 이유"]
        by_stock: Dict[str, list] = {}
        for item in self._no_signal:
            if item[0].group:
                continue  # 거래량 상위 종목은 _send_volume_summary 에서 따로
            by_stock.setdefault(item[0].name, []).append(item)
        for name, items in by_stock.items():
            out.append(f"\n■ {name} (현재가 {items[0][1]:,.0f}원)")
            for s, _, n_ok, n_all, failed in items:
                out.append(f"[{s.combo}] {n_all}개 중 {n_ok}개 충족 · 미충족 {len(failed)}개")
                out += [f"  ✗ {c.name}: {c.detail}" for c in failed]
        if self._stopped_today:
            out.append("\n■ 오늘 장중 손절로 매도한 조합 (재매수 점검은 다음 거래일부터)")
            out += [f"  {s.label}" for s in self._stopped_today]
        if self._failures:
            out.append("\n⚠ 점검하지 못한 조합")
            out += [f"  {label}: {why}" for label, why in self._failures]
        self._send(f"strategy:none:{session}", "\n".join(out))
