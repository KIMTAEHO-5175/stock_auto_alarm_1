import requests

from .settings import TelegramSettings


class TelegramNotifier:
    def __init__(self, settings: TelegramSettings):
        self.settings = settings

    MAX_LEN = 4000  # 텔레그램 한 통 최대 4096자

    def send(self, text: str) -> None:
        """긴 메시지는 줄 단위로 나눠 여러 통으로 보낸다."""
        chunk = ""
        for line in text.split("\n"):
            if chunk and len(chunk) + len(line) + 1 > self.MAX_LEN:
                self._send_one(chunk)
                chunk = ""
            chunk = f"{chunk}\n{line}" if chunk else line[: self.MAX_LEN]
        if chunk:
            self._send_one(chunk)

    def _send_one(self, text: str) -> None:
        resp = requests.post(
            f"https://api.telegram.org/bot{self.settings.bot_token}/sendMessage",
            json={"chat_id": self.settings.chat_id, "text": text},
            timeout=10,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"텔레그램 전송 실패: {resp.status_code} {resp.text}")
