import argparse
import sys
from typing import Any, Dict, List, Optional

from datetime import datetime

from . import config, positions, sheets_sync
from .conditions import CONDITION_EVALUATORS, REQUIRED_PARAMS
from .kis_client import KisApiError, KisClient
from .monitor import Monitor
from .notifier import TelegramNotifier
from .settings import load_kis_settings, load_telegram_settings


def _parse_value(raw: str) -> Any:
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def _parse_params(pairs: Optional[List[str]]) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise SystemExit(f"--param 값은 key=value 형식이어야 합니다: {pair}")
        key, value = pair.split("=", 1)
        params[key.strip()] = _parse_value(value.strip())
    return params


def cmd_add_stock(args):
    config.add_stock(args.code, args.name)
    print(f"등록 완료: {args.name}({args.code})")


def cmd_remove_stock(args):
    config.remove_stock(args.code)
    print(f"삭제 완료: {args.code}")


def cmd_list(args):
    stocks = config.load_watchlist()
    if not stocks:
        print("등록된 관심종목이 없습니다.")
        return
    for s in stocks:
        print(f"\n[{s['name']}] {s['code']}")
        for side, label in (("buy_conditions", "매수"), ("sell_conditions", "매도")):
            print(f"  {label} 조건:")
            if not s[side]:
                print("    (없음)")
            for c in s[side]:
                status = "" if c.get("enabled", True) else " (비활성)"
                print(f"    - {c['id']}: {c['type']} {c['params']}{status}")


def cmd_list_condition_types(args):
    print("사용 가능한 조건 타입:")
    for t, req in REQUIRED_PARAMS.items():
        print(f"  - {t}: 필수 파라미터 = {', '.join(sorted(req))}")


def cmd_add_condition(args):
    params = _parse_params(args.param)
    cond_id = config.add_condition(args.code, args.side, args.type, params)
    print(f"조건 등록 완료: {args.code} / {args.side} / {cond_id} = {args.type} {params}")


def cmd_remove_condition(args):
    config.remove_condition(args.code, args.side, args.id)
    print(f"조건 삭제 완료: {args.code} / {args.side} / {args.id}")


def cmd_enable_condition(args):
    config.set_condition_enabled(args.code, args.side, args.id, True)
    print("활성화 완료")


def cmd_disable_condition(args):
    config.set_condition_enabled(args.code, args.side, args.id, False)
    print("비활성화 완료")


def cmd_test_telegram(args):
    notifier = TelegramNotifier(load_telegram_settings())
    notifier.send("[테스트] 주식 알림 프로그램이 정상적으로 연결되었습니다.")
    print("텔레그램 테스트 메시지를 전송했습니다.")


def cmd_test_connection(args):
    client = KisClient(load_kis_settings())
    try:
        info = client.get_current_price(args.code)
        print(f"현재가 조회 성공: {info}")
    except KisApiError as e:
        print(f"현재가 조회 실패: {e}")
        sys.exit(1)


def cmd_sync_sheet(args):
    try:
        result = sheets_sync.sync_from_sheet()
        print(result)
    except sheets_sync.SheetSyncError as e:
        print(f"동기화 실패: {e}\n기존 설정을 유지합니다.")
        try:
            TelegramNotifier(load_telegram_settings()).send(
                f"[시트 동기화 실패] {e}\n기존 설정을 유지합니다."
            )
        except Exception:
            pass
        sys.exit(1)


def cmd_run(args):
    monitor = Monitor(poll_interval_sec=args.interval)
    monitor.run_forever()


def cmd_strategy_check(args):
    from .strategy_runner import StrategyChecker

    StrategyChecker(dry_run=args.dry_run, last_session=args.last_session,
                    use_latest_rank=args.use_latest_rank).run()


def cmd_sell_watch(args):
    from .sell_watcher import SellWatcher

    SellWatcher(interval_sec=args.interval, dry_run=args.dry_run, once=args.once).run()


def cmd_update_guard(args):
    from . import update_guard

    update_guard.run(args.mode, dry_run=args.dry_run)


def cmd_volume_top_refresh(args):
    from . import volume_top
    from .strategies import load_strategies

    tracked = {s.code for s in load_strategies(include_volume=False)}
    print(f"---- {datetime.now():%Y-%m-%d %H:%M:%S} 거래량·외국인 순매수 상위 선정 + 종목별 조건 백테스트 ----")
    snap = volume_top.refresh(KisClient(load_kis_settings()), tracked)
    print(f"거래일 {snap['date']} 저장: 점검 {len(snap['picks'])}종목 / 제외 {len(snap['skipped'])}종목 "
          f"(다음 거래일 14:00 점검에 사용)")


def _strategy_labels():
    from .strategies import load_strategies

    return {s.id: s.label for s in load_strategies()}


def cmd_position_list(args):
    data = positions.load_all()
    if not data:
        print("기록된 보유 포지션이 없습니다.")
        return
    labels = _strategy_labels()
    for key, p in data.items():
        setup = f"{p['setup_open']:,.0f}원" if p.get("setup_open") else "없음"
        print(f"{key} {labels.get(key, '')}: 매수가 {p['entry_price']:,.0f}원 / 매수일 {p['entry_date']} / "
              f"장대양봉 시가 {setup} / 출처 {p.get('source', '')}")


def cmd_position_set(args):
    entry_date = args.date or datetime.now().strftime("%Y%m%d")
    if args.id not in _strategy_labels():
        print(f"알 수 없는 전략 id: {args.id} (사용 가능: {', '.join(_strategy_labels())})")
        return
    old = positions.get(args.id) or {}
    setup_open = args.setup_open if args.setup_open is not None else old.get("setup_open")
    positions.set_position(args.id, args.price, entry_date, setup_open, "manual")
    print(f"보유 기록 저장: {args.id} 매수가 {args.price:,.0f}원 / 매수일 {entry_date}")


def cmd_position_clear(args):
    if positions.clear(args.id):
        print(f"보유 기록 삭제: {args.id}")
    else:
        print(f"보유 기록이 없습니다: {args.id}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stock_auto_alarm", description="국내주식 매수/매도 알림 프로그램")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-stock", help="관심종목 추가 (최대 20개)")
    p.add_argument("--code", required=True, help="종목코드 (예: 005930)")
    p.add_argument("--name", required=True, help="종목명 (예: 삼성전자)")
    p.set_defaults(func=cmd_add_stock)

    p = sub.add_parser("remove-stock", help="관심종목 삭제")
    p.add_argument("--code", required=True)
    p.set_defaults(func=cmd_remove_stock)

    p = sub.add_parser("list", help="등록된 관심종목/조건 목록 조회")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("list-condition-types", help="사용 가능한 조건 타입 목록")
    p.set_defaults(func=cmd_list_condition_types)

    p = sub.add_parser("add-condition", help="매수/매도 조건 추가 (종목당 최대 10개씩)")
    p.add_argument("--code", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--type", required=True, choices=list(CONDITION_EVALUATORS.keys()))
    p.add_argument(
        "--param",
        action="append",
        help="key=value 형식, 여러 번 사용 가능 "
        "(예: --param ma_period=5 --param direction=above --param threshold_pct=3)",
    )
    p.set_defaults(func=cmd_add_condition)

    p = sub.add_parser("remove-condition", help="조건 삭제")
    p.add_argument("--code", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--id", required=True)
    p.set_defaults(func=cmd_remove_condition)

    p = sub.add_parser("enable-condition", help="조건 활성화")
    p.add_argument("--code", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--id", required=True)
    p.set_defaults(func=cmd_enable_condition)

    p = sub.add_parser("disable-condition", help="조건 비활성화")
    p.add_argument("--code", required=True)
    p.add_argument("--side", required=True, choices=["buy", "sell"])
    p.add_argument("--id", required=True)
    p.set_defaults(func=cmd_disable_condition)

    p = sub.add_parser("test-telegram", help="텔레그램 연결 테스트 (테스트 메시지 전송)")
    p.set_defaults(func=cmd_test_telegram)

    p = sub.add_parser("test-connection", help="KIS API 연결 테스트 (현재가 1건 조회)")
    p.add_argument("--code", default="005930", help="테스트할 종목코드 (기본: 005930 삼성전자)")
    p.set_defaults(func=cmd_test_connection)

    p = sub.add_parser("sync-sheet", help="구글시트 내용을 watchlist.json에 동기화")
    p.set_defaults(func=cmd_sync_sheet)

    p = sub.add_parser("run", help="장중 모니터링 시작 (Ctrl+C로 종료)")
    p.add_argument("--interval", type=int, default=15, help="폴링 주기(초), 기본 15초")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("strategy-check", help="[최고수익조합]/[안정형조합] 매수/매도 조건 1회 점검 (평일 14:00 자동 실행)")
    p.add_argument("--dry-run", action="store_true", help="텔레그램 전송/보유 기록 없이 결과만 출력")
    p.add_argument("--use-latest-rank", action="store_true",
                   help="테스트용: 오늘 저장한 거래량·외국인 순위까지 포함해 가장 최근 순위로 점검")
    p.add_argument("--last-session", action="store_true",
                   help="오늘이 거래일이 아니면 마지막 거래일 기준으로 점검 (테스트용, --dry-run과 함께)")
    p.set_defaults(func=cmd_strategy_check)

    p = sub.add_parser("sell-watch", help="보유 중인 전략의 손절·익절가 도달을 장중 실시간 감시 (평일 자동 실행, 15:30에 종료)")
    p.add_argument("--interval", type=int, default=60, help="조회 주기(초), 기본 60초")
    p.add_argument("--dry-run", action="store_true", help="텔레그램 전송/보유 기록 정리 없이 결과만 출력")
    p.add_argument("--once", action="store_true", help="한 번만 점검하고 종료 (테스트용)")
    p.set_defaults(func=cmd_sell_watch)

    p = sub.add_parser("volume-top-refresh", help="장 마감 후 코스피·코스닥 거래량 순위 저장 (평일 16:10 자동 실행, 다음 거래일 14:00 점검용)")
    p.set_defaults(func=cmd_volume_top_refresh)

    p = sub.add_parser("update-guard", help="윈도우 업데이트 재시작 시 '알림 중단' 경고를 텔레그램으로 전송 (작업 스케줄러에서 자동 실행)")
    p.add_argument("mode", choices=["restarting", "pending"], help="restarting: 재시작 시작 이벤트(1074) 시, pending: 재시작 대기 여부 일일 점검")
    p.add_argument("--dry-run", action="store_true", help="텔레그램 전송 없이 메시지만 출력")
    p.set_defaults(func=cmd_update_guard)

    p = sub.add_parser("position-list", help="전략 알림용 보유 포지션 목록")
    p.set_defaults(func=cmd_position_list)

    p = sub.add_parser("position-set", help="실제 매수가로 보유 포지션 기록/수정")
    p.add_argument("--id", required=True, help="전략 id (position-list로 확인). 예: 000660_best, 거래량 상위는 V<종목코드>_<기존 전략 id> (V005930_010060_best)")
    p.add_argument("--price", required=True, type=float, help="실제 매수가")
    p.add_argument("--date", help="매수일 YYYYMMDD (기본: 오늘)")
    p.add_argument("--setup-open", type=float, help="장대양봉 시가 손절 기준 (기본: 기존 기록 유지)")
    p.set_defaults(func=cmd_position_set)

    p = sub.add_parser("position-clear", help="보유 포지션 기록 삭제 (매수하지 않았거나 매도한 경우)")
    p.add_argument("--id", required=True, help="전략 id (position-list로 확인). 예: 000660_best, 거래량 상위는 V<종목코드>_<기존 전략 id> (V005930_010060_best)")
    p.set_defaults(func=cmd_position_clear)

    return parser


def main(argv=None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, RuntimeError) as e:
        print(f"오류: {e}")
        sys.exit(1)
