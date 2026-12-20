"""Windows 업데이트 재시작 감지 → 텔레그램 경고.

알람 작업(14:00 전략 점검, 실시간 매도 감시 등)은 '사용자가 로그온할 때만 실행'으로 등록되어 있어서,
Windows 업데이트가 PC를 재시작해 로그아웃되면 다시 로그인할 때까지 매수/매도 알림이 발송되지 않는다
(2026-12-09 21:29 업데이트 재시작 → 12/10·12/11 알림 누락).

- restarting: 작업 스케줄러가 System 이벤트 1074(재시작 시작) 발생 시 실행. 가장 최근 1074 이벤트가
  Windows 업데이트(MoUsoCoreWorker / TrustedInstaller / wuauclt 등)가 시작한 재시작일 때만 경고를 보낸다.
- pending: 매일 1회 실행. 업데이트 설치 후 재시작 대기 상태(레지스트리)이면 미리 경고를 보낸다.
같은 종류의 경고는 상태 파일(data/update_guard_state.json)로 중복 발송을 막는다.
"""
import json
import subprocess
import winreg
from datetime import datetime, timedelta

from .notifier import TelegramNotifier
from .paths import DATA_DIR
from .settings import load_telegram_settings

STATE_PATH = DATA_DIR / "update_guard_state.json"

UPDATE_PROCESS_KEYWORDS = ("mousocoreworker", "trustedinstaller", "wuauclt", "usoclient", "musnotification")

# 재시작 대기 표시 레지스트리 키 (존재하면 대기 중). 일반 사용자 권한으로 읽기 가능.
PENDING_KEYS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
)

NOTICE_TAIL = (
    "재시작 후 PC에 다시 로그인하기 전까지는 매수/매도 알림이 발송되지 않습니다.\n"
    "(14:00 매수·매도 점검, 장중 실시간 매도 감시, 16:10 거래량 순위 저장 모두 중단)\n"
    "재시작이 끝나면 PC에 로그인해 주세요."
)


def _load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _latest_restart_event() -> str:
    """가장 최근 System 1074 이벤트 메시지 (없으면 빈 문자열)."""
    ps = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$e=Get-WinEvent -FilterHashtable @{LogName='System';Id=1074} -MaxEvents 1 -ErrorAction SilentlyContinue;"
        "if($e){$e.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss');$e.Message}"
    )
    out = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", ps],
        capture_output=True, timeout=20,
    )
    return out.stdout.decode("utf-8", errors="replace").strip()


def _reboot_pending() -> bool:
    for key in PENDING_KEYS:
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key))
            return True
        except OSError:
            continue
    return False


def run(mode: str, dry_run: bool = False) -> None:
    now = datetime.now()
    state = _load_state()

    if mode == "restarting":
        event = _latest_restart_event()
        if not event:
            print("1074 이벤트 없음 → 전송 안 함")
            return
        if not any(k in event.lower() for k in UPDATE_PROCESS_KEYWORDS):
            print("업데이트가 아닌 재시작(사용자 직접 재시작 등) → 전송 안 함")
            return
        last = state.get("restarting_sent_at")
        if last and now - datetime.fromisoformat(last) < timedelta(minutes=30):
            print("30분 이내 이미 전송 → 중복 전송 안 함")
            return
        text = (
            f"⚠️ [윈도우 업데이트 재시작] {now:%m/%d %H:%M}\n"
            "Windows 업데이트로 PC가 지금 재시작됩니다.\n" + NOTICE_TAIL
        )
        state["restarting_sent_at"] = now.isoformat(timespec="seconds")

    elif mode == "pending":
        if not _reboot_pending():
            print("재시작 대기 중인 업데이트 없음")
            state.pop("pending_sent_date", None)
            if not dry_run:
                _save_state(state)
            return
        if state.get("pending_sent_date") == now.strftime("%Y-%m-%d"):
            print("오늘 이미 전송함")
            return
        text = (
            f"⚠️ [윈도우 업데이트 재시작 예정] {now:%m/%d %H:%M}\n"
            "업데이트가 설치되어 PC 재시작을 기다리고 있습니다. 곧 자동 재시작될 수 있습니다.\n"
            + NOTICE_TAIL
        )
        state["pending_sent_date"] = now.strftime("%Y-%m-%d")

    else:
        raise ValueError(f"알 수 없는 mode: {mode}")

    print(text)
    if dry_run:
        print("(dry-run: 텔레그램 전송 안 함)")
        return
    TelegramNotifier(load_telegram_settings()).send(text)
    _save_state(state)
    print("텔레그램 전송 완료")
