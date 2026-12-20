"""전략 알림용 보유 포지션 기록 (data/positions.json).

매수 알림이 나가면 알림 시점 가격으로 '가상 포지션'을 자동 기록하고, 다음 거래일부터 매도 조건을
평가한다. 실제 매수가가 다르면 `position-set`으로 고치고, 사지 않았으면 `position-clear`로 지운다.
키는 전략 id(예: 000660_best, 000660_stable)라서 같은 종목도 조합마다 따로 기록된다.
"""
import json
from typing import Any, Dict, Optional

from .paths import POSITIONS_FILE


def load_all() -> Dict[str, Dict[str, Any]]:
    if not POSITIONS_FILE.exists():
        return {}
    try:
        data = json.loads(POSITIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    # 조합이 하나(안정형)뿐이던 때는 종목코드가 키였다 → 안정형조합 id로 옮긴다
    # (거래량·외국인 상위 종목 키 V005930 처럼 '_'가 없어도 6자리 숫자 코드가 아니면 그대로 둔다)
    return {(f"{k}_stable" if k.isdigit() and len(k) == 6 else k): v for k, v in data.items()}


def _save(data: Dict[str, Dict[str, Any]]) -> None:
    POSITIONS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get(key: str) -> Optional[Dict[str, Any]]:
    return load_all().get(key)


def set_position(key: str, entry_price: float, entry_date: str, setup_open: Optional[float], source: str) -> None:
    data = load_all()
    data[key] = {"entry_price": entry_price, "entry_date": entry_date, "setup_open": setup_open, "source": source}
    _save(data)


def clear(key: str) -> bool:
    data = load_all()
    if key not in data:
        return False
    del data[key]
    _save(data)
    return True
