"""08:30 장전 리포트 — 어떤 종목을, 어떤 가격에.

선별 순서 (참고자료 11장 '전전날·전날·당일' + 13장 '추세'):
1. 최근 거래대금 폭발 종목 중 하방 거래량 없이 유지(🟢)했거나 전일 상방 재점화(🔥)한 종목
2. 그 종목의 테마가 최근 3일 거래대금 상위에 계속 머무는지(순환매 체류)
3. 종목이 20일선 위인지, 시장 추세가 받쳐 주는지
4. 바이 타이밍으로 진입가·돌파가·손절가·목표가 계산
5. 08:30~09:00에는 예상체결가로 갭을 보고 '시초 추격 금지' 여부 판단
"""
from __future__ import annotations

import pandas as pd

from force import fit, STATUS, buy_timing, evaluate


def build_picks(hist, stocks, themes, rotation: pd.DataFrame, mkt: dict, rules=None, top_n=8):
    hot = {}
    if rotation is not None and len(rotation):
        for _, r in rotation.iterrows():
            hot[r["테마"]] = r["흐름"]
    th_of = themes.groupby("code")["theme"].apply(list).to_dict()
    rows = []
    for code, df in hist.items():
        if len(df) < 30:
            continue
        cap = (rules or {}).get("max_price", 0) or 0
        if cap and df["close"].iloc[-1] > cap:
            continue
        ev = evaluate(df, rules)
        if not ev or ev["status"] not in ("hold", "fire"):
            continue
        bt = buy_timing(df, ev, rules)
        score, why = 0.0, []
        if ev["status"] == "fire":
            score += 3
            why.append("전일 상방 재점화")
        else:
            score += 2
            why.append(f"폭발 후 {ev['days']}일째 하방 거래량 없이 유지")
        if ev.get("quiet"):
            score += 0.5
        if ev.get("lower_wicks"):
            score += 0.5
        if ev.get("upper_warn"):
            score -= 1.5
        flows = [(t, hot[t]) for t in th_of.get(code, []) if t in hot]
        best = None
        for t, f in flows:
            pts = {"3일 연속 체류": 2, "2일 연속": 1.5, "신규 유입": 1, "이탈(쉬는 중)": 0.5}.get(f, 0)
            if best is None or pts > best[2]:
                best = (t, f, pts)
        if best:
            score += best[2]
            why.append(f"테마 [{best[0]}] {best[1]}")
        ma20 = df["close"].iloc[-20:].mean()
        if df["close"].iloc[-1] > ma20:
            score += 0.5
        else:
            why.append("20일선 아래(보수적)")
        if mkt.get("label") == "하락 추세":
            score -= 1
        dist = df["close"].iloc[-1] / bt["zone"][1] - 1
        if ev["status"] == "hold" and dist > 0.08:
            score -= 1  # 유지선과 너무 멀면 장전 매수 매력 낮음
        rows.append({"code": code, "name": stocks.loc[code, "name"] if code in stocks.index else code,
                     "score": round(score, 2), "status": ev["status"], "ev": ev, "bt": bt,
                     "theme": best[0] if best else (th_of.get(code, ["-"])[0]), "why": why,
                     "prev_close": df["close"].iloc[-1], "date": df.index[-1].date()})
    rows.sort(key=lambda x: -x["score"])
    return rows[:top_n]


def open_plan(p: dict, exp: dict | None) -> str:
    """시초가(예상체결가) 기준 행동 지침."""
    bt = p["bt"]
    pc = p["prev_close"]
    z1, z2 = bt["zone"], bt["zone2"]
    if not exp or not exp.get("price"):
        add = f"{z2[1]:,.0f}원 아래 눌림 시 추가 → " if z2[1] < z1[0] else ""
        return (f"1차 {z1[0]:,.0f}~{z1[1]:,.0f}원 → {add}"
                f"{bt['breakout']:,.0f}원 돌파+거래량이면 추가 · {bt['stop']:,.0f}원 이탈 시 손절")
    px = exp["price"]
    gap = px / pc - 1
    if px < bt["stop"]:
        return f"예상체결 {px:,.0f}원({gap:+.1%}) — 손절선 아래 시작 예상 → 오늘은 패스"
    loss = 1 - bt["stop"] / px
    warn = f" (손절까지 {loss:.0%} → 비중 절반)" if loss > 0.08 else ""
    if px <= z1[1]:
        return (f"예상체결 {px:,.0f}원({gap:+.1%}) — 1차 범위 안 → 시초가 {fit(px):,.0f}원 지정가 1차 매수, "
                f"손절 {bt['stop']:,.0f}{warn}")
    if gap < 0.07:
        a, b = fit(px * 0.98), fit(px * 0.995)
        return (f"예상체결 {px:,.0f}원({gap:+.1%}) 갭상승 — 시초 직후 첫 눌림 {a:,.0f}~{b:,.0f}원 1차, "
                f"손절 {bt['stop']:,.0f}{warn}")
    a = fit(px * 0.95)
    return f"예상체결 {gap:+.1%} 큰 갭상승 — 시초 추격 금지, {a:,.0f}원 이하로 밀릴 때만 소량"


def telegram_text(picks, mkt, now_str) -> str:
    lines = [f"⚡ 장전 선별 종목 ({now_str})", f"시장: {mkt.get('label', '-')} (20일선 위 {mkt.get('pct', 0):.0%})", ""]
    for i, p in enumerate(picks, 1):
        bt = p["bt"]
        icon = STATUS[p["status"]][0]
        lines.append(f"{i}. {icon} {p['name']}({p['code']}) 전일 {p['prev_close']:,.0f}원")
        z2 = f" / 2차(눌림) {bt['zone2'][0]:,.0f}~{bt['zone2'][1]:,.0f}" if bt["zone2"][1] < bt["zone"][0] else ""
        lines.append(f"   1차 {bt['zone'][0]:,.0f}~{bt['zone'][1]:,.0f}{z2}")
        lines.append(f"   돌파 {bt['breakout']:,.0f} / 손절 {bt['stop']:,.0f} / 목표 {bt['t1']:,.0f}·{bt['t2']:,.0f}")
        lines.append(f"   {' · '.join(p['why'])}")
    lines += ["", "※ 규칙 기반 자동 선별 · 투자 권유 아님"]
    return "\n".join(lines)
