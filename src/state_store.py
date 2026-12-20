"""당일 중복 알림 방지를 위한 상태 저장소 (data/alert_state.json).

같은 조건은 하루에 한 번만 알림을 보내고, 날짜가 바뀌면 자동으로 초기화된다.
"""
import json
from datetime import date
from typing import Any, Dict

from .paths import STATE_FILE


def _load() -> Dict[str, Any]:
    if not STATE_FILE.exists():
        return {"date": str(date.today()), "alerted": {}}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"date": str(date.today()), "alerted": {}}
    if data.get("date") != str(date.today()):
        return {"date": str(date.today()), "alerted": {}}
    return data


def _save(data: Dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def already_alerted(key: str) -> bool:
    return _load()["alerted"].get(key, False)


def mark_alerted(key: str) -> None:
    data = _load()
    data["alerted"][key] = True
    _save(data)
