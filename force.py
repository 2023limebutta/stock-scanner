"""세력 흔적 스캔 · 매집 각인 — 참고자료 '거래대금과 거래량 그리고 캔들 구조' 규칙화.

흐름: 거래대금 폭발(기준 캔들) → 하방 거래량 유무 → 기준 캔들 가격 유지 → 수렴·아랫꼬리 → 상방 재점화
모든 숫자 기준은 RULES 기본값이며 화면에서 바꿔 저장할 수 있습니다(자료 12장 '본인만의 지표').
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RULES = {
    "max_price": 0,        # 주가 상한(원). 0 = 제한 없음. 이보다 비싼 종목은 선별에서 뺌
    "burst_mult": 4.0,     # 거래대금이 직전 20일 평균의 몇 배면 '폭발'
    "burst_min_eok": 100,  # 폭발로 인정할 최소 거래대금(억)
    "lookback": 20,        # 며칠 전 폭발까지 추적
    "down_ratio": 0.5,     # 하락일 거래량이 기준일 거래량의 이 비율 이상이면 '하방 거래량'
    "quiet_ratio": 0.35,   # 최근 3일 평균 거래량이 기준일의 이 비율 이하면 '거래 잠잠'
    "hold_line": "mid",    # 유지선: mid=기준 캔들 몸통 중간, low=기준 캔들 저가
    "reignite_mult": 2.0,  # 오늘 거래량이 직전 5일 평균의 몇 배 + 양봉이면 '상방 재점화'
    "stop_pad": 2.0,       # 손절 = 유지 기준 가격 아래 몇 %
    "entry_mode": "open",  # open=전일 종가 근처~약간 위(시초가에 실제로 체결되는 자리), near=종가 아래 지지, deep=유지선까지
    "up_pct": 2.0,         # open 모드: 1차 상단 = 전일 종가 + 몇 %
    "near_pct": 3.0,       # 1차 매수가: 전일 종가 대비 최대 몇 % 아래
    "max_loss": 7.0,       # 1차 매수가 대비 최대 손절 폭 %
}

STATUS = {
    "fire": ("🔥", "상방 재점화"),
    "hold": ("🟢", "유지·수렴"),
    "watch": ("🟡", "관찰"),
    "broken": ("🔴", "이탈 — 해석 폐기"),
}


def _base_index(df: pd.DataFrame, r: dict, upto: int):
    """upto(포함)까지 데이터에서 lookback 안의 가장 큰 거래대금 폭발일 위치. 없으면 None."""
    v = df["value"].values
    avg20 = pd.Series(v).shift(1).rolling(20, min_periods=10).mean().values
    lo = max(0, upto - r["lookback"])
    best, best_v = None, 0
    for i in range(lo, upto + 1):
        if np.isnan(avg20[i]) or avg20[i] <= 0:
            continue
        if v[i] >= avg20[i] * r["burst_mult"] and v[i] >= r["burst_min_eok"] * 1e8 and v[i] > best_v:
            best, best_v = i, v[i]
    return best


def evaluate(df: pd.DataFrame, rules: dict | None = None, upto: int | None = None) -> dict | None:
    """df의 upto번째 날(기본: 마지막 날) 기준 상태. 폭발 이력이 없으면 None."""
    r = {**RULES, **(rules or {})}
    n = len(df)
    if n < 30:
        return None
    upto = n - 1 if upto is None else upto
    b = _base_index(df, r, upto)
    if b is None:
        return None
    o, h, l, c, vol = (df[k].values for k in ("open", "high", "low", "close", "volume"))
    base = {"date": df.index[b], "open": o[b], "high": h[b], "low": l[b], "close": c[b],
            "mid": (o[b] + c[b]) / 2, "vol": vol[b], "value": df["value"].values[b],
            "up": c[b] >= o[b]}
    hold_px = base["mid"] if r["hold_line"] == "mid" else base["low"]
    after = slice(b + 1, upto + 1)
    days = upto - b
    res = {"base": base, "days": days, "hold_px": hold_px, "flags": [], "close": c[upto]}

    # 기준 캔들이 음봉이면 자료상 '물량 교환'으로 보기 어려움 → 관찰로 둠
    if days == 0:
        res.update(status="watch", flags=["오늘 거래대금 폭발 — 기준 캔들 생성(관찰 시작)"])
        return res

    ca, oa, ha, la, va = c[after], o[after], h[after], l[after], vol[after]
    prev = c[b:upto]  # 각 날의 전일 종가
    down_days = (ca < prev) & (va >= base["vol"] * r["down_ratio"])
    res["down_vol_days"] = int(down_days.sum())
    min_close = ca.min()
    res["held"] = bool(min_close >= hold_px)
    res["broke_low"] = bool(ca.min() < base["low"])
    q = va[-3:].mean()
    res["quiet"] = bool(q <= base["vol"] * r["quiet_ratio"])
    rng = (ha - la) / np.where(ca > 0, ca, np.nan)
    res["squeeze"] = bool(len(rng) >= 4 and np.nanmean(rng[-3:]) < np.nanmean(rng[:3]) * 0.8)
    body = np.abs(ca - oa)
    lower = np.minimum(ca, oa) - la
    upper = ha - np.maximum(ca, oa)
    res["lower_wicks"] = int(((lower >= body * 1.5) & (lower / ca >= 0.015)).sum())
    up_warn = len(ca) >= 3 and ((upper[-3:] >= body[-3:] * 1.5).sum() >= 2) and va[-1] > va[-3]
    # 오늘 상방 재점화: 양봉 + 전일 대비 상승 + 직전 5일 평균 대비 거래량 급증
    v5 = vol[max(b + 1, upto - 5):upto].mean() if upto - (b + 1) >= 1 else vol[b] * 0.3
    fire = (c[upto] > o[upto]) and (c[upto] > c[upto - 1]) and vol[upto] >= v5 * r["reignite_mult"]

    if res["down_vol_days"] > 0 or res["broke_low"] or c[upto] < hold_px * 0.97:
        res["status"] = "broken"
        if res["down_vol_days"]:
            res["flags"].append(f"하락하며 거래량 재폭발 {res['down_vol_days']}회 — 매도 확인")
        if res["broke_low"]:
            res["flags"].append("기준 캔들 저가 이탈")
        elif c[upto] < hold_px * 0.97:
            res["flags"].append("유지선 아래로 내려옴")
    elif fire and res["held"]:
        res["status"] = "fire"
        res["flags"].append(f"가격 유지 후 양봉 + 거래량 {vol[upto] / max(v5, 1):.1f}배 — 상방 거래량")
    elif res["held"] and (res["quiet"] or res["squeeze"]):
        res["status"] = "hold"
        res["flags"].append("하방 거래량 없이 유지선 위에서 정리 중")
    else:
        res["status"] = "watch"
        res["flags"].append("유지는 하나 거래량이 아직 안 줄었음" if res["held"] else "유지선 근처 등락")
    if res["quiet"]:
        res["flags"].append("거래량 잠잠(매도 물량 소진 해석)")
    if res["squeeze"]:
        res["flags"].append("캔들 몸통·변동폭 축소(에너지 응축)")
    if res["lower_wicks"]:
        res["flags"].append(f"아랫꼬리 지지 {res['lower_wicks']}회")
    if up_warn:
        res["flags"].append("⚠ 윗꼬리 반복 + 거래량 증가 — 위에서 매도 물량")
        res["upper_warn"] = True
    return res


def tick(px: float) -> float:
    """국내 호가단위 (2023년 이후 코스피·코스닥 공통)."""
    for lim, t in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if px < lim:
            return t
    return 1000


def fit(px: float, up=False) -> float:
    t = tick(px)
    return float(np.ceil(px / t) * t) if up else float(np.floor(px / t) * t)


def merge_rules(user: dict | None) -> dict:
    """기본 기준 + 사용자 기준. 예전 기본값(near, up_pct 없음)은 새 기본(open)으로 옮김."""
    u = dict(user or {})
    if u.get("entry_mode") == "near" and "up_pct" not in u:
        u["entry_mode"] = "open"
    return {**RULES, **u}


def buy_timing(df: pd.DataFrame, ev: dict | None, rules: dict | None = None) -> dict:
    """바이 타이밍: 지금 살 자리인지, 얼마에 사면 되는지.
    1차(근접) = 현재가 바로 아래 지지(5일선·전일 저가·-3% 중 가장 높은 값)
    2차(눌림) = 기준 캔들 유지선 (자료의 '가격 유지' 자리)"""
    r = {**RULES, **(rules or {})}
    c = df["close"].iloc[-1]
    ma5 = df["close"].iloc[-5:].mean()
    ma20 = df["close"].rolling(20).mean().iloc[-1]
    hi5 = df["high"].iloc[-6:-1].max()
    low1 = df["low"].iloc[-1]
    if ev is not None and ev["status"] != "broken":
        base = ev["base"]
        support = ev["hold_px"]
        breakout = max(base["high"], hi5)
        src = f"기준 캔들({base['date']:%m/%d})"
    else:
        support = ma20 if not np.isnan(ma20) else c * 0.95
        breakout = hi5
        src = "20일선"
    pct = r.get("near_pct", 3.0) / 100
    near = min(max([x for x in (ma5, low1, c * (1 - pct)) if x <= c] or [c * (1 - pct)]), c)
    near = max(near, support)  # 유지선보다 아래로 내려가지 않게
    if r.get("entry_mode", "open") == "open":
        # 상승 중인 종목은 전일 종가 아래로 잘 안 내려옴 → 종가 -near_pct% ~ +up_pct% (시초가 부근에서 실제 체결되는 범위)
        lo = max(support, c * (1 - pct))
        zone = (fit(lo), fit(c * (1 + r.get("up_pct", 2.0) / 100)))
    else:
        zone = (fit(near), fit(min(c, near * 1.015)))  # 1차(근접)
    zone2 = (fit(support), fit(support * 1.02))  # 2차(눌림·유지선)
    if r.get("entry_mode", "open") == "deep" or zone2[0] >= zone[0]:
        zone = zone2 if r.get("entry_mode", "open") == "deep" else zone
        zone2 = zone  # 유지선이 현재가 근처면 1·2차가 같은 자리
    stop = fit(max(support * (1 - r["stop_pad"] / 100), zone[0] * (1 - r.get("max_loss", 7.0) / 100)))
    breakout = fit(max(breakout, zone[1] * 1.01), up=True)
    entry = (zone[0] + zone[1]) / 2
    risk = max(entry - stop, entry * 0.01)
    targets = (fit(max(breakout, entry + risk * 1.5)), fit(entry + risk * 3))
    status = ev["status"] if ev else None
    if status == "broken":
        verdict, color, why = "매수 금지", "회피", "자료 원칙: 유지가 깨지면 앞선 해석 폐기"
    elif status == "fire":
        if c <= breakout * 1.03 or r.get("entry_mode", "open") == "open":
            verdict, color, why = "지금 매수 구간", "매수", "유지 후 상방 재점화 당일·초입 — 1차 가격대에서 진입"
        else:
            verdict, color, why = "추격 금지 · 눌림 대기", "관망", f"재점화 후 이미 {c / breakout - 1:+.1%} 위 — 1차 가격까지 기다림"
    elif status == "hold":
        if c <= zone2[1] * 1.01:
            verdict, color, why = "분할 매수 구간", "분할매수", "하방 거래량 없이 유지선 근처 — 1·2차가 겹치는 자리"
        else:
            verdict, color, why = "1차 분할 매수", "분할매수", (f"1차 {zone[0]:,.0f}~{zone[1]:,.0f}원 소량, "
                                                          f"유지선 {zone2[1]:,.0f}원 눌림 시 추가")
    else:
        verdict, color, why = "관찰", "관망", "조건이 아직 덜 갖춰짐"
    return {"verdict": verdict, "color": color, "why": why, "src": src, "zone": zone, "zone2": zone2,
            "breakout": breakout, "stop": stop, "t1": targets[0], "t2": targets[1], "close": c,
            "rr": (targets[0] - entry) / max(entry - stop, 1e-9)}


def timing_backtest(df: pd.DataFrame, rules: dict | None = None, horizon=10, cost=0.003):
    """이 종목에서 과거에 '유지·수렴(🟢) 상태 + 유지선 근처' 또는 '재점화(🔥)'일 다음날 시가 매수 →
    horizon일 뒤 종가 수익률. 비교: 아무 날이나 매수."""
    r = {**RULES, **(rules or {})}
    o, c = df["open"].values, df["close"].values
    n = len(df)
    sig, base = [], []
    last = -99
    for t in range(30, n - 1):
        if t + horizon < n:
            base.append(c[t + horizon] / o[t + 1] - 1 - cost)
        if t - last < 5:
            continue
        ev = evaluate(df, r, t)
        if not ev or ev["status"] not in ("hold", "fire"):
            continue
        if ev["status"] == "hold" and c[t] > ev["hold_px"] * 1.03:
            continue
        last = t
        ret = c[t + horizon] / o[t + 1] - 1 - cost if t + horizon < n else np.nan
        sig.append({"date": df.index[t].date(), "type": STATUS[ev["status"]][1], "ret": ret})
    s = pd.DataFrame(sig)
    done = s["ret"].dropna() if len(s) else pd.Series(dtype=float)
    return {"n": len(done), "avg": done.mean() if len(done) else np.nan,
            "win": (done > 0).mean() if len(done) else np.nan,
            "base_avg": np.mean(base) if base else np.nan, "trades": s}


def rotation_board(hist: dict, themes: pd.DataFrame, names: dict, top=30):
    """전전날·전날·당일 거래대금 상위 종목을 테마로 묶어 자금 흐름 표시."""
    vals = pd.DataFrame({c: d["value"] for c, d in hist.items() if len(d)}).sort_index()
    if len(vals) < 3:
        return pd.DataFrame(), []
    days = vals.index[-3:]
    tops = [set(vals.loc[d].dropna().nlargest(top).index) for d in days]
    rows = []
    for t, g in themes.groupby("theme"):
        mem = set(g["code"])
        cnt = [len(mem & s) for s in tops]
        if sum(cnt) == 0:
            continue
        if all(cnt):
            flow = "3일 연속 체류"
        elif cnt[1] and cnt[2]:
            flow = "2일 연속"
        elif cnt[2] and not cnt[1]:
            flow = "신규 유입"
        elif not cnt[2] and (cnt[0] or cnt[1]):
            flow = "이탈(쉬는 중)"
        else:
            flow = "간헐"
        today_codes = sorted(mem & tops[2], key=lambda c: -vals.loc[days[2], c])
        rows.append({"테마": t, "D-2": cnt[0], "D-1": cnt[1], "D-0": cnt[2], "흐름": flow,
                     "점수": cnt[0] + cnt[1] * 1.5 + cnt[2] * 2,
                     "당일 종목": ", ".join(names.get(c, c) for c in today_codes[:4])})
    df = pd.DataFrame(rows).sort_values("점수", ascending=False) if rows else pd.DataFrame()
    return df, [d.date() for d in days]


def market_trend(hist: dict) -> dict:
    """시장 추세(자료 13장): 유니버스 중 20일선 위 종목 비율."""
    above, tot = 0, 0
    for d in hist.values():
        if len(d) < 21:
            continue
        tot += 1
        above += d["close"].iloc[-1] > d["close"].iloc[-20:].mean()
    pct = above / tot if tot else np.nan
    label = "상승 추세" if pct >= 0.55 else "하락 추세" if pct <= 0.4 else "중립"
    return {"pct": pct, "label": label}


def force_backtest(hist: dict, names: dict, rules=None, lookback_days=250, cost=0.003, horizons=(1, 5, 10, 20)):
    """세력 흔적 신호 백테스트.
    🟢 유지선 매수: 유지·수렴 상태 + 종가가 유지선 +3% 이내 → 다음날 시가 매수
    🔥 재점화 매수: 상방 재점화 당일 → 다음날 시가 매수
    비교: 같은 종목들을 아무 날에나 샀을 때."""
    r = {**RULES, **(rules or {})}
    trades, base = [], {h: [] for h in horizons}
    for code, df in hist.items():
        if len(df) < 40:
            continue
        df = df.tail(lookback_days + 40)
        o, c = df["open"].values, df["close"].values
        n = len(df)
        last = -99
        for t in range(max(30, n - lookback_days), n - 1):
            for h in horizons:
                if t + h < n:
                    base[h].append(c[t + h] / o[t + 1] - 1 - cost)
            if t - last < 5:
                continue
            ev = evaluate(df, r, t)
            if not ev or ev["status"] not in ("hold", "fire"):
                continue
            if ev["status"] == "hold" and c[t] > ev["hold_px"] * 1.03:
                continue
            last = t
            tr = {"신호일": df.index[t].date(), "코드": code, "종목": names.get(code, code),
                  "신호": "🔥 재점화" if ev["status"] == "fire" else "🟢 유지선", "진입가(익일시가)": o[t + 1]}
            for h in horizons:
                tr[f"{h}일"] = c[t + h] / o[t + 1] - 1 - cost if t + h < n else np.nan
            trades.append(tr)
    tdf = pd.DataFrame(trades)
    rows = []
    for sig in ("🟢 유지선", "🔥 재점화"):
        sub = tdf[tdf["신호"] == sig] if len(tdf) else tdf
        for h in horizons:
            s = sub[f"{h}일"].dropna() if len(sub) else pd.Series(dtype=float)
            b = pd.Series(base[h])
            rows.append({"신호": sig, "보유": f"{h}일", "신호 수": len(s),
                         "승률": (s > 0).mean() if len(s) else np.nan, "평균": s.mean() if len(s) else np.nan,
                         "최악 10%": s.quantile(.1) if len(s) else np.nan,
                         "아무 날 매수 평균": b.mean() if len(b) else np.nan})
    return pd.DataFrame(rows), tdf
