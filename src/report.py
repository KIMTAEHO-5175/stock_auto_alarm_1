"""14:00 전략 점검 결과를 '점검 리포트' 한 통으로 만든다 (2026-12-20, 사용자가 고른 안2 형식).

순서: 요약 → 🔴 매도 → 🟢 매수 → 🔵 보유 → ⚪ 신호 없음 (+ 1개만 미충족, 장중 손절, 점검 실패).
장중 실시간 손절·익절 알림(sell_watcher)은 즉시 따로 나간다.
"""
import re
from datetime import datetime
from typing import Any, Dict, List

from . import volume_top

_DATE8 = re.compile(r"\b(\d{4})(\d{2})(\d{2})\b")
_PULLBACK = re.compile(r"(\d+일선) [\d,.]+ \(현재가가 ([+-][\d.]+%)\)")
_GAP = re.compile(r"\(현재가가 ([+-][\d.]+%)\)")


def _md(d: str) -> str:
    """YYYYMMDD → M/D"""
    return f"{int(d[4:6])}/{int(d[6:])}"


def _short_dates(text: str) -> str:
    return _DATE8.sub(lambda m: f"{int(m.group(2))}/{int(m.group(3))}", text)


def _combo_short(s) -> str:
    """개별 종목: 최고수익조합→최고, 안정형조합→안정 / 거래량 상위: 조건 이름 (손절·익절 부분 제외)."""
    if not s.group:
        return s.combo.replace("수익조합", "").replace("형조합", "").replace("조합", "")
    return s.combo.split(" / ")[0]


def _where(s) -> str:
    """종목이 어디서 왔는지 (개별 / 코스피 거래량 3위 / 보유 추적)."""
    return s.group.replace("전일 ", "") if s.group else "개별"


def _exit_rule(s, price: float) -> str:
    sell = s.sell
    stop = price * (1 - sell["stop_pct"] / 100)
    tp = sell.get("take_profit_pct")
    tp_text = f"익절 {price * (1 + tp / 100):,.0f}(+{tp}%)" if tp else "익절 없음"
    trail = "·".join(str(m) for m in sell["trail_mas"]) + "일선"
    return f"손절 {stop:,.0f}(-{sell['stop_pct']}%) · {tp_text} · {trail} 이탈 매도"


def _reasons(checks) -> str:
    """매수 근거: 선행 상승 내용 + 눌림 지지 이평선과의 거리."""
    lead, pulls = [], []
    for c in checks:
        if "선행 상승" in c.name and c.detail and not lead:
            lead.append(_short_dates(c.detail))
        elif c.name.endswith("눌림 지지"):
            m = _PULLBACK.search(c.detail)
            if m:
                pulls.append(f"{m.group(1)} {m.group(2)}")
    return ", ".join(lead + pulls)


def _bt(note: str) -> str:
    """'조건 선정 백테스트(…): +81.3% / MDD -8.8% / 18회 7승' → '백테스트 +81.3% · MDD -8.8% · 18회 7승'"""
    if not note:
        return ""
    body = note.split(": ", 1)[-1]
    return "백테스트 " + body.replace(" / ", " · ")


def _failed_short(failed) -> str:
    out = []
    for c in failed:
        m = _GAP.search(c.detail or "")
        out.append(f"{c.name}({m.group(1)})" if m and c.name.endswith("선 위") else c.name)
    return ", ".join(out)


def build(now: datetime, session: str, sells: List[Dict[str, Any]], buys: List[Dict[str, Any]],
          holds: List[Dict[str, Any]], no_signal: list, volume_info, short_history: Dict[str, int],
          stopped_today: list, failures: list) -> str:
    # 매수: 같은 종목의 여러 조합(개별 종목 최고+안정)은 한 항목으로 묶는다
    buy_groups: Dict[str, List[Dict[str, Any]]] = {}
    for b in buys:
        buy_groups.setdefault(b["s"].code, []).append(b)

    fixed_none: Dict[str, list] = {}
    vol_none: Dict[str, tuple] = {}
    for item in no_signal:
        if item[0].group:
            vol_none[item[0].code] = item
        else:
            fixed_none.setdefault(item[0].name, []).append(item)
    n_none = len(fixed_none) + len(vol_none)

    head = [f"📊 {_md(session)} {now:%H:%M} 점검 리포트"]
    summary = [f"🔴 매도 {len(sells)}", f"🟢 매수 {len(buy_groups)}종목"
               + (f"({len(buys)}조합)" if len(buys) != len(buy_groups) else ""),
               f"🔵 보유 {len(holds)}", f"⚪ 신호 없음 {n_none}"]
    head.append(" · ".join(summary))
    out = head

    if sells:
        out.append("\n━━ 🔴 매도 ━━")
        for x in sells:
            s, pos = x["s"], x["pos"]
            out.append(f"{s.name} {x['price']:,.0f}원 ({x['ret']:+.1f}%) [{_where(s)} · {_combo_short(s)}]")
            out.append(f"  {x['reason']}: {x['detail']}")
            out.append(f"  매수 {pos['entry_price']:,.0f} ({_md(pos['entry_date'])}) · 보유 기록 정리됨")

    if buy_groups:
        out.append("\n━━ 🟢 매수 ━━")
        circled = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
        for i, (code, items) in enumerate(buy_groups.items()):
            s0, price = items[0]["s"], items[0]["price"]
            num = circled[i] if i < len(circled) else f"{i + 1}."
            if len(items) == 1:
                out.append(f"{num} {s0.name} {price:,.0f}원 [{_where(s0)} · {_combo_short(s0)}]")
                out.append(f"  {_exit_rule(s0, price)}")
            else:
                combos = "+".join(_combo_short(x["s"]) for x in items)
                out.append(f"{num} {s0.name} {price:,.0f}원 [{_where(s0)} · {combos}]")
                for x in items:
                    out.append(f"  {_combo_short(x['s'])}: {_exit_rule(x['s'], price)}")
            reasons = []
            for x in items:
                for r in _reasons(x["checks"]).split(", "):
                    if r and r not in reasons:
                        reasons.append(r)
            if reasons:
                out.append(f"  근거: {', '.join(reasons)}")
            tail = [t for t in [_bt(s0.note), "id " + " / ".join(x["s"].id for x in items)] if t]
            out.append("  " + " · ".join(tail))
            out.append("")
        if out[-1] == "":
            out.pop()
        out.append(f"※ 가격은 {now:%H:%M} 기준 잠정. 손절·익절은 다음 거래일부터 장중 실시간, 이평선 이탈은 매일 14:00 점검.")
        out.append("※ 실제 매수가가 다르면 position-set, 안 샀으면 position-clear")

    if holds:
        out.append("\n━━ 🔵 보유 ━━")
        for x in holds:
            s, pos = x["s"], x["pos"]
            out.append(f"{s.name} {x['price']:,.0f}원 ({x['ret']:+.1f}%) · 매수 {pos['entry_price']:,.0f} "
                       f"({_md(pos['entry_date'])}) [{_where(s)} · {_combo_short(s)}]")
            out += [f"  · {lv}" for lv in x["levels"]]

    if n_none or short_history:
        out.append(f"\n━━ ⚪ 신호 없음 {n_none} ━━")
        if fixed_none:
            out.append("[개별 종목]")
            for name, items in fixed_none.items():
                counts = ", ".join(f"{_combo_short(s)} {ok}/{n}" for s, _, ok, n, _ in items)
                out.append(f"{name} {items[0][1]:,.0f} · {counts}")
                seen, failed = set(), []
                for it in items:
                    for c in it[4]:
                        if c.name not in seen:
                            seen.add(c.name)
                            failed.append(c)
                out.append(f"  ✗ {_failed_short(failed)}")
        if volume_info:
            snap = volume_info["snap"]
            out.append("\n[거래량·외국인 상위] (충족/전체)")
            for market, _ in volume_top.MARKETS:
                names = [f"{vol_none[m['code']][0].name} {vol_none[m['code']][2]}/{vol_none[m['code']][3]}"
                         for m in snap["picks"] if m["market"] == market and m["code"] in vol_none]
                if names:
                    out.append(f"{market}: " + " · ".join(names))

        near = []
        for item in list(no_signal):
            s, failed = item[0], item[4]
            if len(failed) == 1 and not any(n.startswith(s.name + "(") for n in near):
                near.append(f"{s.name}({failed[0].name})")
        if near:
            out.append("\n👀 1개만 미충족: " + " · ".join(near))

        if volume_info:
            snap = volume_info["snap"]
            n_loss = sum(1 for m in snap["skipped"] if "수익 난 조건 없음" in m.get("reason", ""))
            n_short = sum(1 for m in snap["skipped"] if "부족" in m.get("reason", "")) + len(short_history)
            n_etc = len(snap["skipped"]) + len(short_history) - n_loss - n_short
            parts = [p for p in [f"백테스트 손실 {n_loss}" if n_loss else "", f"일봉 부족 {n_short}" if n_short else "",
                                 f"기타 {n_etc}" if n_etc else ""] if p]
            if parts:
                out.append(f"(점검 제외 {n_loss + n_short + n_etc}종목: {' · '.join(parts)})")
            if snap.get("overlap"):
                out.append("※ " + " / ".join(snap["overlap"]) + ": 개별 종목에서 점검")

    if stopped_today:
        out.append("\n⛔ 오늘 장중 손절 매도 (재매수 점검은 다음 거래일부터)")
        out += [f"  {s.name} [{_where(s)} · {_combo_short(s)}]" for s in stopped_today]
    if failures:
        out.append("\n⚠ 점검하지 못한 항목")
        out += [f"  {label}: {why}" for label, why in failures]
    return "\n".join(out)
