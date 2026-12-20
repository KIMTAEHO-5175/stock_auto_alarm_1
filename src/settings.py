import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass
class KisSettings:
    app_key: str
    app_secret: str
    is_virtual: bool


@dataclass
class TelegramSettings:
    bot_token: str
    chat_id: str


@dataclass
class SheetsSettings:
    spreadsheet_id: str


def load_kis_settings() -> KisSettings:
    app_key = os.environ.get("KIS_APP_KEY", "").strip()
    app_secret = os.environ.get("KIS_APP_SECRET", "").strip()
    is_virtual = os.environ.get("KIS_IS_VIRTUAL", "true").strip().lower() == "true"
    if not app_key or not app_secret:
        raise RuntimeError(
            "KIS_APP_KEY / KIS_APP_SECRET가 설정되어 있지 않습니다. "
            ".env 파일을 만들고 값을 채워주세요 (.env.example 참고)."
        )
    return KisSettings(app_key=app_key, app_secret=app_secret, is_virtual=is_virtual)


def load_telegram_settings() -> TelegramSettings:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID가 설정되어 있지 않습니다. "
            ".env 파일을 만들고 값을 채워주세요 (.env.example 참고)."
        )
    return TelegramSettings(bot_token=token, chat_id=chat_id)


def load_sheets_settings() -> SheetsSettings:
    spreadsheet_id = os.environ.get("SHEETS_SPREADSHEET_ID", "").strip()
    if not spreadsheet_id:
        raise RuntimeError(
            "SHEETS_SPREADSHEET_ID가 설정되어 있지 않습니다. "
            ".env 파일에 구글시트 ID를 채워주세요 (.env.example 참고)."
        )
    return SheetsSettings(spreadsheet_id=spreadsheet_id)
