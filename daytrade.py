"""🎯 단타(당일 매수·당일 매도) 엔진.

장전 (07:30/08:30)
  1) 전일 대금 유입: 전일 상승 + 거래대금 큰 종목 → 대표 테마로 묶어 '주도 테마' 순위
     (어젯밤 미국장에서 오른 테마면 가점)
  2) 테마마다 대장(전일 거래대금 1등)·2등
  3) 차트 필터: 일봉 상승추세(종가>5일선>20일선, 20일선 상승) + SJ2 지지/저항
     → 바로 위 저항까지 여유가 목표(+2%)보다 작으면 경고, 저항을 막 뚫어 지지로 바뀐 자리면 가점
  4) 08:30 예상체결가로 갭 판단

장중 (1분봉)
  상승추세(가격>VWAP, 1분 5선>20선, 20선 상승) 안에서
  · 눌림 매수: 지지(VWAP·1분 20선·박스 하단·SJ2 선) 0.4% 안까지 내려왔다가 양봉으로 버팀
  · 박스 돌파: 최근 15분 박스(폭 2.5% 이내) 상단을 거래량 2배로 돌파
  → 매수 신호 후 목표 +2% / 손절(지지 -0.5%, 최대 -1.5%) / 15:10 당일 청산을 추적해 알림
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

import sj2
from force import fit

DT = {
    "min_value_eok": 300,   # 전일 거래대금 하한(억) — 이 이상이면서 상승한 종목 = 대금 유입
    "burst_x": 3.0,         # 또는 20일 평균의 몇 배 이상(거래대금 100억 이상)
    "top_themes": 3,
    "per_theme": 2,         # 테마당 대장·2등
    "target": 2.0,          # 목표 %
    "stop": 1.5,            # 최대 손절 %
    "gap_chase": 12.0,      # 08:30 예상 갭이 이 이상이면 추격 금지
    "start": "0905",        # 장중 신호 시작 (시초 3~5분 흔들림 피함)
    "end": "1500",
    "box_n": 15, "box_pct": 2.5, "near_pct": 0.4, "vol_x": 2.0,
    "lead_r5": 5.0,         # 가점: 5일 수익률 하한 %
    "lead_hi": 15.0,        # 가점: 60일 고점 대비 몇 % 안
    "max_signals": 3,       # 종목당 하루 최대 매수 신호
    "live_end": "1450",     # 장중 감시 끝 (GitHub 작업은 최대 6시간 → 08:57 시작이면 14:50이 한계)
}


# ---------------------------------------------------------------- 장전
def weekly_hist(client, code: str, weeks: int = 200) -> pd.DataFrame:
    """주봉 약 200주(4년) — 100주씩 두 번."""
    if not hasattr(client, "weekly_chart"):
        return pd.DataFrame()
    t = date.today()
    parts = []
    for a, b in ((t - timedelta(weeks=weeks), t - timedelta(weeks=weeks // 2)), (t - timedelta(weeks=weeks // 2 - 1), t)):
        try:
            parts.append(client.weekly_chart(code, a.strftime("%Y%m%d"), b.strftime("%Y%m%d")))
        except Exception:
            pass
    parts = [p for p in parts if p is not None and len(p)]
    if not parts:
        return pd.DataFrame()
    w = pd.concat(parts)
    return w[~w.index.duplicated(keep="last")].sort_index()


def trend_daily(df: pd.DataFrame) -> tuple[str, bool]:
    c = df["close"]
    ma5, ma20 = c.rolling(5).mean(), c.rolling(20).mean()
    if len(df) < 25 or np.isnan(ma20.iloc[-1]):
        return "데이터 부족", False
    up = c.iloc[-1] > ma5.iloc[-1] > ma20.iloc[-1] and ma20.iloc[-1] > ma20.iloc[-6]
    if up:
        return "일봉 상승추세 ✔", True
    if c.iloc[-1] > ma20.iloc[-1]:
        return "20일선 위 △", False
    return "20일선 아래 ✘", False


def inflow_themes(hist: dict, stocks: pd.DataFrame, themes: pd.DataFrame, us_hot: set | None = None,
                  rules: dict | None = None) -> list[dict]:
    R = {**DT, **(rules or {})}
    th = themes.drop_duplicates("code").set_index("code")["theme"]
    rows = []
    for code, df in hist.items():
        if len(df) < 22 or code not in th.index:
            continue
        v = df["value"].iloc[-1] / 1e8
        chg = df["close"].iloc[-1] / df["close"].iloc[-2] - 1
        vx = df["value"].iloc[-1] / max(df["value"].iloc[-21:-1].mean(), 1)
        if chg > 0 and (v >= R["min_value_eok"] or (vx >= R["burst_x"] and v >= 100)):
            rows.append({"code": code, "theme": th[code], "value": v, "chg": chg * 100, "vx": vx})
    if not rows:
        return []
    d = pd.DataFrame(rows)
    out = []
    for t, g in d.groupby("theme"):
        g = g.sort_values("value", ascending=False)
        us = bool(us_hot and t in us_hot)
        sc = math.log1p(g["value"].sum()) * 2 + len(g) * 1.5 + g["chg"].median() * 0.2 + (3 if us else 0)
        out.append({"theme": t, "score": sc, "n": len(g), "value": g["value"].sum(), "chg": g["chg"].median(),
                    "us": us, "members": g.to_dict("records")})
    out.sort(key=lambda x: -x["score"])
    return out[: R["top_themes"]]


def chart_check(df: pd.DataFrame, wk: pd.DataFrame | None, rules: dict | None = None) -> dict:
    """일봉 추세 + SJ2 지지/저항 + 윗꼬리·상한가 경고 → 점수와 메모."""
    R = {**DT, **(rules or {})}
    tr_txt, tr_ok = trend_daily(df)
    lv = sj2.levels_for(df, wk)
    c = lv["close"]
    notes, pts = [tr_txt], (2 if tr_ok else 0)
    sup, res = lv["sup"], lv["res"]
    if res:
        room = (res[0] / c - 1) * 100
        if room < R["target"]:
            notes.append(f"바로 위 저항 {res[0]:,.0f}(+{room:.1f}%) — 돌파 확인 후")
            pts -= 1.5
        else:
            notes.append(f"저항 {res[0]:,.0f}까지 +{room:.1f}% 여유")
            pts += 0.5
    if sup:
        gap = (1 - sup[0] / c) * 100
        if gap <= 3:
            notes.append(f"지지 {sup[0]:,.0f}(-{gap:.1f}%) 바로 아래 ✔")
            pts += 1
    # 리딩방 픽 공통점(2026-11 분석): 최근 5일 +5% 이상 강세 + 60일 고점 -15% 이내
    if len(df) >= 62:
        r5 = (c / df["close"].iloc[-6] - 1) * 100
        hi60 = df["high"].iloc[-61:-1].max()
        to_hi = (c / hi60 - 1) * 100 if hi60 else -99
        if r5 >= R.get("lead_r5", 5.0) and to_hi >= -R.get("lead_hi", 15.0):
            notes.append(f"리딩방형 ✔ (5일 {r5:+.0f}%, 60일 고점 {to_hi:+.0f}%)")
            pts += 1
    h, l, o = df["high"].iloc[-1], df["low"].iloc[-1], df["open"].iloc[-1]
    if h > l and (h - max(o, c)) / (h - l) > 0.5:
        notes.append("전일 긴 윗꼬리 — 매도 물량 주의")
        pts -= 1
    if c / df["close"].iloc[-2] - 1 >= 0.29:
        notes.append("전일 상한가 — 시초 변동 큼")
    return {"pts": pts, "trend": tr_ok, "notes": notes, "sup": sup, "res": res, "lines": lv["lines"], "close": c}


def build_picks(client, hist, stocks, themes, us_hot=None, rules=None, weekly=True) -> dict:
    R = {**DT, **(rules or {})}
    cap = (rules or {}).get("max_price", 0) or 0
    tops = inflow_themes(hist, stocks, themes, us_hot, R)
    picks = []
    for ti, t in enumerate(tops):
        k = 0
        for m in t["members"]:
            if k >= R["per_theme"]:
                break
            df = hist[m["code"]]
            if cap and df["close"].iloc[-1] > cap:
                continue
            wk = weekly_hist(client, m["code"]) if weekly else None
            cc = chart_check(df, wk, R)
            role = "대장" if k == 0 else "2등"
            c = cc["close"]
            picks.append({
                "code": m["code"], "name": stocks.loc[m["code"], "name"] if m["code"] in stocks.index else m["code"],
                "theme": t["theme"], "theme_rank": ti + 1, "role": role, "us": t["us"],
                "prev_close": c, "value": m["value"], "chg": m["chg"], "vx": m["vx"],
                "pts": cc["pts"], "trend": cc["trend"], "notes": cc["notes"],
                "sup": cc["sup"][0] if cc["sup"] else None, "res": cc["res"][0] if cc["res"] else None,
                "lines": [(round(v, 2), n) for v, n in cc["lines"] if 0.85 * c < v < 1.2 * c],
                "target": fit(c * (1 + R["target"] / 100), up=True), "stop": fit(c * (1 - R["stop"] / 100)),
            })
            k += 1
    return {"themes": [{k: v for k, v in t.items() if k != "members"} for t in tops], "picks": picks}


def gap_plan(p: dict, exp_price: float | None, rules=None) -> str:
    R = {**DT, **(rules or {})}
    if not exp_price:
        return "예상체결 없음 — 9:05 이후 1분봉 눌림 신호 대기"
    gap = (exp_price / p["prev_close"] - 1) * 100
    s = f"KRX 예상체결 {exp_price:,.0f}원({gap:+.1f}%) — "
    if gap >= R["gap_chase"]:
        return s + "갭 과다, 추격 금지 (첫 눌림이 VWAP까지 와도 소량만)"
    if gap >= 5:
        return s + "강한 갭 — 시초 고점 위험, 9:05 이후 VWAP 눌림만"
    if gap <= -3:
        return s + "약세 시작 — 전일 종가 회복(돌파) 확인 후"
    tail = f", 저항 {p['res']:,.0f}" if p.get("res") else ""
    return s + f"정상 범위 — 1분봉 눌림 매수 신호 대기{tail}"


def telegram_text(res: dict, now_str: str, us_line: str = "", cfg: dict | None = None) -> str:
    import sizing as SZ
    L = [f"🎯 [단타 후보] {now_str}", "전일 대금 유입 주도 테마 → 대장·2등 (당일 매수·당일 매도)",
         "※ 가격은 모두 '전일 정규장 종가' 기준 — 지금 앱의 현재가(넥스트레이드 08:00~ 포함)와 다름", ""]
    if us_line:
        L += [us_line, ""]
    if not res["picks"]:
        return "\n".join(L + ["전일 대금 유입 테마 없음 — 오늘은 쉬는 것도 기준"])
    for t in res["themes"]:
        L.append(f"🔥 {t['theme']} · 유입 {t['n']}종목 · {t['value']:,.0f}억 · 중앙 {t['chg']:+.1f}%"
                 + (" · 🇺🇸 미국장 동반 상승" if t["us"] else ""))
        for p in [x for x in res["picks"] if x["theme"] == t["theme"]]:
            star = "⭐ " if p["trend"] and p["pts"] >= 2 else ""
            L.append(f"  {star}[{p['role']}] {p['name']}({p['code']}) 전일종가 {p['prev_close']:,.0f}원 "
                     f"(전일 {p['chg']:+.1f}%) · 전일대금 {p['value']:,.0f}억")
            sr = []
            if p["sup"]:
                sr.append(f"지지 {p['sup']:,.0f}")
            if p["res"]:
                sr.append(f"저항 {p['res']:,.0f}")
            L.append(f"     {' / '.join(sr) or 'S/R 없음'} · 목표 +2% {p['target']:,.0f} · 손절 −1.5% {p['stop']:,.0f}")
            L.append(f"     {' · '.join(p['notes'][:4])}")
            try:
                L.append("     " + SZ.short_line(SZ.make_plan(p["prev_close"], p["stop"], target=p["target"], rules=cfg), cfg)
                         .replace("💰 ", "💰 전일 종가 진입 시 "))
            except Exception:
                pass
        L.append("")
    L.append("⏱ 9:05부터 1분봉 눌림·박스 돌파 신호를 따로 보냅니다 (장중 감시 실행 시)")
    L.append("※ 규칙 기반 자동 선별 · 투자 권유 아님")
    return "\n".join(L)


# ---------------------------------------------------------------- 장중 1분봉
def minute_state(m: pd.DataFrame, levels: list[float] | None = None, rules=None) -> dict:
    """1분봉 현재 상태: VWAP·이평·박스·지지 후보·신호."""
    R = {**DT, **(rules or {})}
    if m is None or len(m) < 22:
        return {"ok": False, "why": "1분봉 부족"}
    c, h, l, o, v = (m[k].to_numpy(float) for k in ("close", "high", "low", "open", "volume"))
    tp = (h + l + c) / 3
    vwap = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
    s = pd.Series(c)
    ma5, ma20 = s.rolling(5).mean().to_numpy(), s.rolling(20).mean().to_numpy()
    i = len(m) - 1
    trend = c[i] > vwap[i] and ma5[i] > ma20[i] and ma20[i] > ma20[i - 5]
    above = float((c[-20:] > vwap[-20:]).mean())
    n = R["box_n"]
    bh, bl = h[i - n:i].max(), l[i - n:i].min()
    box = (bh / bl - 1) * 100 <= R["box_pct"]
    vavg = v[max(0, i - 20):i].mean()
    sups = [("VWAP", vwap[i]), ("1분 20선", ma20[i])]
    if box:
        sups.append(("박스 하단", bl))
    for lv in levels or []:
        if lv < c[i] * 1.003:
            sups.append(("SJ2 지지", lv))
    if len(m) >= 40:
        for lv, sc, _, _ in sj2.sr_levels(m, {"sr_k": 3, "sr_sep": 0.8, "lookback": 60, "sj_pct": 0.15},
                                          touch_pct=0.2):
            if lv < c[i] * 1.003:
                sups.append(("1분 S/R", lv))
    near = R["near_pct"] / 100
    touched = [(nm, x) for nm, x in sups if l[i] <= x * (1 + near) and c[i] >= x * (1 - near / 2)]
    sig = None
    if above >= 0.7 and ma20[i] > ma20[i - 5] and touched and c[i] >= o[i] and c[i] > l[i]:
        nm, x = max(touched, key=lambda t: t[1])
        sig = ("눌림 매수", nm, x)
    elif box and trend and c[i] > bh and v[i] >= vavg * R["vol_x"]:
        sig = ("박스 돌파", "박스 상단", bh)
    return {"ok": True, "price": c[i], "vwap": vwap[i], "ma20": ma20[i], "trend": trend, "above": above,
            "box": (bl, bh) if box else None, "sig": sig, "time": m.index[i], "high": h[i], "low": l[i],
            "day_high": h.max(), "open": o[0]}


def plan_from_signal(st: dict, rules=None) -> dict:
    R = {**DT, **(rules or {})}
    entry = st["price"]
    kind, nm, lv = st["sig"]
    stop = max(fit(lv * 0.995), fit(entry * (1 - R["stop"] / 100)))
    if stop >= entry:
        stop = fit(entry * (1 - R["stop"] / 100))
    return {"kind": kind, "basis": nm, "level": lv, "entry": entry, "stop": stop,
            "target": fit(entry * (1 + R["target"] / 100), up=True), "time": str(st["time"])[11:16]}


def backtest_minutes(m: pd.DataFrame, levels=None, rules=None) -> list[dict]:
    """하루치 1분봉에서 신호를 순서대로 재생 → 결과(익절/손절/청산). 화면 검증용."""
    R = {**DT, **(rules or {})}
    out, pos, last_exit = [], None, -99
    for i in range(22, len(m)):
        t = m.index[i].strftime("%H%M")
        bar = m.iloc[i]
        if pos:
            if bar["low"] <= pos["stop"]:
                pos.update(exit=pos["stop"], result="손절", out=t)
            elif bar["high"] >= pos["target"]:
                pos.update(exit=pos["target"], result="익절", out=t)
            elif t >= "1510":
                pos.update(exit=bar["close"], result="청산", out=t)
            if "result" in pos:
                pos["ret"] = (pos["exit"] / pos["entry"] - 1) * 100
                out.append(pos)
                pos, last_exit = None, i
            continue
        if t < R["start"] or t > R["end"] or i - last_exit < 10 or len(out) >= R["max_signals"]:
            continue
        st = minute_state(m.iloc[: i + 1], levels, R)
        if st.get("sig"):
            pos = plan_from_signal(st, R)
    if pos:
        pos.update(exit=float(m["close"].iloc[-1]), result="보유중", out=m.index[-1].strftime("%H%M"))
        pos["ret"] = (pos["exit"] / pos["entry"] - 1) * 100
        out.append(pos)
    return out
