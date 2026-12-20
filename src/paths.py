from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
DATA_DIR = BASE_DIR / "data"

WATCHLIST_FILE = CONFIG_DIR / "watchlist.json"
STRATEGIES_FILE = CONFIG_DIR / "strategies.json"
VOLUME_STRATEGIES_FILE = CONFIG_DIR / "volume_strategies.json"  # 매일 14:00 자동 생성 (거래량 상위)
POSITIONS_FILE = DATA_DIR / "positions.json"
TOKEN_CACHE_FILE = DATA_DIR / "kis_token.json"
STATE_FILE = DATA_DIR / "alert_state.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
