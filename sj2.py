"""SJ2 v21 (TradingView 지표) 파이썬 이식 — 지지/저항선.

[SJ]      한 봉의 고가와 다른 봉의 저가가 맞닿으면(국장 ±1%) 그 가격이 SJ선
[신뢰도]  선에 닿은 봉의 몸통 위치로 판정: 몸통이 선 위 = 지지 존중, 아래 = 저항 존중, 관통 = 돌파(감점)
          + 최근 터치 가중(반감기) + 거래량 가중(0.3~3배) + 지지↔저항 역할 전환 가점, 연속 터치는 1회
[기준선1] 주봉, 현재가 ±20% 안 주봉 고가·저가 중 점수 최고 (저항·지지 각 1회 이상)
[기준선2] 기준선1에서 BOX 15~80% 떨어진 주봉 SJ선 중 점수 최고
[채널]    두 기준선 + 중앙선(기하평균) + 같은 % 폭으로 위·아래 3칸 반복(로그 채널)
[S/R]     해당 봉 주기(일봉·1분봉)의 SJ선 중 점수 상위 N개 (서로 3% 이상 떨어진 것)
Pine 원본의 기본값을 그대로 씀. 매물대·검증표·CHoCH 는 생략.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

P = {
    "lookback": 100, "min_gap": 1, "sj_pct": 1.0,       # SJ 매칭 (국장 ±1%)
    "sj_abs": 0.0,                                      # 해외: 틱 오차(예: 3틱 × $0.01 = 0.03). 0이 아니면 sj_pct 대신 사용
    "touch_pct": 2.0,                                   # 기준선 터치 오차(국장)
    "half_pct": 50.0, "use_rec": True, "use_vol": True,
    "brk_pen": 0.7, "flip_b": 1.0, "min_each": 1,
    "main_range": 200, "cand_range": 100, "near_pct": 20.0,
    "min_box": 15.0, "max_box": 80.0, "ext_n": 3, "log_ch": False,
    "sr_range": 250, "sr_k": 4, "sr_sep": 3.0,
}


def _arr(df):
    return (df["open"].to_numpy(float), df["high"].to_numpy(float), df["low"].to_numpy(float),
            df["close"].to_numpy(float), df["volume"].to_numpy(float) if "volume" in df else np.ones(len(df)))


def find_sj(df: pd.DataFrame, p: dict | None = None) -> list[tuple[float, int]]:
    """SJ선 목록 [(가격, 생긴 봉 번호)]. Pine f_find: 가장 먼 봉부터 찾아 첫 일치."""
    p = {**P, **(p or {})}
    _, H, L, _, _ = _arr(df)
    out = []
    tol = p["sj_pct"] / 100
    ab = float(p.get("sj_abs") or 0)
    for i in range(len(df)):
        mk = min(p["lookback"], i)
        if mk < p["min_gap"]:
            continue
        lo, hi = i - mk, i - p["min_gap"] + 1
        for px, other in ((H[i], L[lo:hi]), (L[i], H[lo:hi])):
            hit = np.flatnonzero(np.abs(other - px) <= (ab if ab else px * tol))
            if len(hit):
                out.append((float(other[hit[0]]), i))
    return out


def _sj_window(full: pd.DataFrame, n_win: int, p: dict):
    """최근 n_win 봉 안에서 생긴 SJ선 — 단, 짝이 되는 봉은 그 앞 lookback 봉까지 찾음 (Pine 은 전체 이력에서 찾음)."""
    ext = full.tail(n_win + int(p["lookback"]))
    start = len(ext) - n_win
    return [(lv, i - start) for lv, i in find_sj(ext, p) if i >= start]


def score(df_arr, Lv: float, i0: int, i1: int, avg_v: float, p: dict, touch_pct: float):
    """[저항 존중, 지지 존중, 관통, 역할 전환, 점수]"""
    O, H, L, C, V = df_arr
    tl = Lv * touch_pct / 100
    nR = nS = nX = nF = 0
    sc = 0.0
    last_t = prev = 0
    hl = max(1.0, (i1 - i0 + 1) * p["half_pct"] / 100)
    for i in range(i0, i1 + 1):
        if H[i] >= Lv - tl and L[i] <= Lv + tl:
            b_lo, b_hi = min(O[i], C[i]), max(O[i], C[i])
            typ = 2 if b_lo >= Lv - tl else 1 if b_hi <= Lv + tl else 3
            if typ != prev:
                w = 0.5 ** ((i1 - i) / hl) if p["use_rec"] else 1.0
                vf = max(0.3, min(V[i] / avg_v, 3.0)) if p["use_vol"] and avg_v > 0 else 1.0
                if typ == 3:
                    nX += 1
                    sc -= p["brk_pen"] * w
                else:
                    if typ == 1:
                        nR += 1
                    else:
                        nS += 1
                    sc += w * vf
                    if last_t and typ != last_t:
                        nF += 1
                        sc += p["flip_b"] * w
                    last_t = typ
            prev = typ
        else:
            prev = 0
    return nR, nS, nX, nF, sc


def baselines(wk: pd.DataFrame, ref: float, p: dict | None = None) -> dict:
    """주봉 기준선1·2 + 채널(기본: 같은 금액 간격, log_ch=True면 같은 비율)."""
    p = {**P, **(p or {})}
    wk_full = wk
    wk = wk.tail(p["main_range"])
    n = len(wk)
    out = {"b1": None, "b2": None, "mid": None, "channel": []}
    if n < 10:
        return out
    a = _arr(wk)
    _, H, L, _, V = a
    avg_v = float(V.mean())
    tp = p["touch_pct"]
    cr = min(p["cand_range"], n)
    b1 = b1c = None
    for pss in (0, 1):
        if b1 is not None:
            break
        seen = set()
        for jb in range(n - cr, n):
            for Lv in (H[jb], L[jb]):
                if Lv in seen or Lv <= 0:
                    continue
                seen.add(Lv)
                if pss == 0 and abs(Lv - ref) / ref * 100 > p["near_pct"]:
                    continue
                nR, nS, nX, nF, sc = score(a, Lv, 0, n - 1, avg_v, p, tp)
                if nR >= p["min_each"] and nS >= p["min_each"] and nR + nS >= 2:
                    if b1 is None or sc > b1c + 1e-9 or (abs(sc - b1c) <= 1e-9 and abs(Lv - ref) < abs(b1 - ref)):
                        b1, b1c = Lv, sc
    if b1 is None:
        return out
    out["b1"] = (float(b1), b1c)
    sj = [lv for lv, _ in _sj_window(wk_full, len(wk), p)]
    b2 = b2c = None
    for pss in (0, 1):
        if b2 is not None:
            break
        cands = sj if pss == 0 else list(H) + list(L)
        seen = set()
        for Lv in cands:
            if Lv <= 0 or Lv in seen:
                continue
            seen.add(Lv)
            dist = abs(Lv - b1) / min(Lv, b1) * 100
            if not (p["min_box"] <= dist <= p["max_box"]):
                continue
            nR, nS, nX, nF, sc = score(a, Lv, 0, n - 1, avg_v, p, tp)
            if nR >= p["min_each"] and nS >= p["min_each"] and nR + nS >= 2:
                if b2 is None or sc > b2c + 1e-9 or (abs(sc - b2c) <= 1e-9 and abs(Lv - b1) > abs(b2 - b1)):
                    b2, b2c = Lv, sc
    if b2 is None:
        return out
    out["b2"] = (float(b2), b2c)
    top, bot = max(b1, b2), min(b1, b2)
    if p.get("log_ch"):                 # (옛 방식) 같은 비율로 복제
        r = top / bot
        mid = math.sqrt(top * bot)
        ch = [("기준선", top), ("중앙", mid), ("기준선", bot)]
        for k in range(1, p["ext_n"] + 1):
            up, dn = top * r ** k, bot / r ** k
            ch += [(f"+{k}", up), (f"+{k} 중앙", up / math.sqrt(r)), (f"-{k}", dn), (f"-{k} 중앙", dn * math.sqrt(r))]
    else:                               # TradingView SJ2 화면과 같게: 같은 '금액' 간격 (2026-12-16 CPRT 25.84·13.01·0.18 대조)
        w = top - bot
        mid = (top + bot) / 2
        ch = [("기준선", top), ("중앙", mid), ("기준선", bot)]
        for k in range(1, p["ext_n"] + 1):
            up, dn = top + k * w, bot - k * w
            ch += [(f"+{k}", up), (f"+{k} 중앙", up - w / 2)]
            if dn > 0:
                ch.append((f"-{k}", dn))
            if dn + w / 2 > 0:
                ch.append((f"-{k} 중앙", dn + w / 2))
    out["mid"] = mid
    out["channel"] = sorted(ch, key=lambda x: x[1])
    return out


def sr_levels(df: pd.DataFrame, p: dict | None = None, exclude: list[float] | None = None,
              touch_pct: float | None = None) -> list[tuple[float, float, int, int]]:
    """해당 봉 주기 S/R 상위 N개 [(가격, 점수, 저항 횟수, 지지 횟수)]."""
    p = {**P, **(p or {})}
    d_full = df
    d = df.tail(p["sr_range"])
    n = len(d)
    if n < 10:
        return []
    a = _arr(d)
    avg_v = float(a[4].mean())
    tp = p["touch_pct"] if touch_pct is None else touch_pct
    cands = {}
    for lv, _ in _sj_window(d_full, len(d), p):
        if lv in cands or lv <= 0:
            continue
        nR, nS, nX, nF, sc = score(a, lv, 0, n - 1, avg_v, p, tp)
        if nR + nS >= 2 and sc > 0:
            cands[lv] = (sc, nR, nS)
    picked = []
    ex = list(exclude or [])
    for lv, (sc, nR, nS) in sorted(cands.items(), key=lambda x: -x[1][0]):
        if len(picked) >= p["sr_k"]:
            break
        if any(abs(lv - x) / lv * 100 < p["sr_sep"] for x in ex + [q[0] for q in picked]):
            continue
        picked.append((lv, sc, nR, nS))
    return picked


def to_weekly(daily: pd.DataFrame) -> pd.DataFrame:
    return daily.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                         "volume": "sum"}).dropna()


def levels_for(daily: pd.DataFrame, weekly: pd.DataFrame | None = None, p: dict | None = None) -> dict:
    """한 종목의 지지/저항 묶음: 주봉 기준선·채널 + 일봉 S/R → 현재가 바로 아래 지지 / 바로 위 저항."""
    c = float(daily["close"].iloc[-1])
    wk = weekly if weekly is not None and len(weekly) >= 20 else to_weekly(daily)
    bl = baselines(wk, c, p)
    ch = [v for _, v in bl["channel"]] or [x[0] for x in (bl["b1"], bl["b2"]) if x]
    sr = sr_levels(daily, p, exclude=ch)
    lines = [(v, "주봉 " + nm) for nm, v in bl["channel"]]
    if not bl["channel"]:
        lines += [(x[0], "주봉 기준선") for x in (bl["b1"], bl["b2"]) if x]
    lines += [(v, f"일봉 S/R(점수 {s:.1f})") for v, s, _, _ in sr]
    sup = max([x for x in lines if x[0] < c * 0.998], default=None, key=lambda x: x[0])
    res = min([x for x in lines if x[0] > c * 1.002], default=None, key=lambda x: x[0])
    return {"close": c, "base": bl, "sr": sr, "lines": sorted(lines), "sup": sup, "res": res}
