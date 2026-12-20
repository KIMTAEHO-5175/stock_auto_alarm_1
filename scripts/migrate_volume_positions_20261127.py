"""1회용(2026-11-27): 조합별 거래량 보유 기록(V<코드>_<전략id>)을 종목당 1건(V<코드>)으로 합친다.
같은 종목은 가장 먼저 산 기록(매수일 → 파일 순서) 하나를 남기고, 그 조건의 매도 규칙으로 계속 추적한다."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import positions, volume_top
from src.paths import POSITIONS_FILE, VOLUME_STRATEGIES_FILE

shutil.copy(POSITIONS_FILE, str(POSITIONS_FILE) + ".bak_20261127")
if VOLUME_STRATEGIES_FILE.exists():
    shutil.copy(VOLUME_STRATEGIES_FILE, str(VOLUME_STRATEGIES_FILE) + ".bak_20261127")
data = positions.load_all()
old_strats = {s["id"]: s for s in volume_top.load_saved()}
tpls = {t["id"]: t for t in volume_top.templates()}
keep, merged = {}, {}
for key, p in data.items():
    if not (volume_top.is_volume_id(key) and len(key) > 7):
        keep[key] = p
        continue
    code, tid = key[1:7], key[8:]
    cur = merged.get(code)
    if cur is None or p["entry_date"] < cur[1]["entry_date"]:
        merged[code] = (tid, p, old_strats.get(key, {}).get("name", code))
new_strats = []
for code, (tid, p, name) in merged.items():
    sid = f"V{code}"
    keep[sid] = p
    t = tpls[tid]
    new_strats.append(dict(id=sid, code=code, name=name, combo=t["label"], enabled=True, buy=t["buy"], sell=t["sell"],
                           group="보유 추적", note=""))
    print(f"{sid} {name}: {tid} 매수가 {p['entry_price']:,.0f} ({p['entry_date']})")
POSITIONS_FILE.write_text(json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
VOLUME_STRATEGIES_FILE.write_text(json.dumps({"rank_date": "migrated", "strategies": new_strats}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
print(f"보유 기록 {len(data)}건 → {len(keep)}건 (개별 종목 {len(keep) - len(merged)}건 + 거래량 {len(merged)}종목)")
