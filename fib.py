"""마스식 피보나치 포인트 v10.2 (TradingView) 파이썬 이식.

첫고점 : 왼쪽 N봉(주봉 52 / 월봉 60 / 3달봉 20) 중 최고인 피벗 고점(오른쪽 2봉도 더 낮음), 이후 최소 25% 하락
꼭지   : 첫고점 이후 처음으로 윗꼬리가 첫고점을 넘은 봉의 고가 (돌파 후 2봉 동안 종가가 첫고점 위 유지 = 우상향 확인,
         실패하면 다음 돌파를 다시 찾음, 최대 6회)
변곡   : 꼭지 직전부터 거꾸로 찾되 꼭지점(고가) < 첫고점, 직전 3봉 안에 더 높은 꼭지가 없고,
         이후 3봉 안에 종가가 변곡 고가를 넘으며 그 전에 종가가 변곡 저가를 깨지 않음
대기   : 아직 첫고점을 못 넘은 최근 세트 (변곡만)
세트가 0개면 조건 자동 완화: 하락률 ×0.6 → 판정 봉 수 ½ → ⅓·하락률 ×0.4
채널   : 첫고점·변곡 고가를 잇는 기울기 선이 0, 꼭지까지의 높이(w)가 1칸 → 레벨 k = 기준선 + k·w
         (Pine 은 차트 봉 번호 기준 기울기 → 여기선 거래일 수(평일)로 근사)
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

F = {"anchor": "M", "piv_l": 0, "piv_r": 2, "min_drop": 25.0, "conf_c": 3, "nh_n": 3, "hold_n": 2,
     "auto_relax": True, "show_pend": True, "skip_open": True, "use_log": False,
     "levels": list(range(-2, 10))}


def to_anchor(df: pd.DataFrame, tf: str = "M") -> pd.DataFrame:
    """일봉·주봉 → 기준봉(M 월봉 / W 주봉 / Q 3달봉). 고가·저가가 나온 날짜도 같이."""
    rule = {"M": "ME", "W": "W-FRI", "Q": "QE"}[tf]
    g = df.resample(rule)
    a = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                      "close": g["close"].last()})
    a["hi_date"] = g["high"].idxmax()
    a["lo_date"] = g["low"].idxmin()
    return a.dropna(subset=["high"])


def anchor_from(monthly: pd.DataFrame, weekly: pd.DataFrame | None = None,
                daily: pd.DataFrame | None = None) -> pd.DataFrame:
    """증권사 월봉 OHLC를 그대로 쓰고(주봉을 월로 묶으면 월 경계 주가 섞여 고점이 틀림),
    고점·저점 날짜만 일봉(있는 구간) → 주봉 → 월초 순으로 찾음 (채널 기울기 계산용)."""
    a = monthly[["open", "high", "low", "close"]].copy()
    per = a.index.to_period("M")
    hi_d, lo_d = [], []
    for pm, (ts, row) in zip(per, a.iterrows()):
        hd = ld = None
        for src in (daily, weekly):
            if src is None or not len(src):
                continue
            m = src[src.index.to_period("M") == pm]
            if len(m):
                hd, ld = m["high"].idxmax(), m["low"].idxmin()
                break
        hi_d.append(hd if hd is not None else pd.Timestamp(pm.start_time))
        lo_d.append(ld if ld is not None else pd.Timestamp(pm.start_time))
    a["hi_date"], a["lo_date"] = hi_d, lo_d
    return a


def _find_sets(H, L, C, nE, pL, drop, p):
    pivR, confC, nhN, holdN = p["piv_r"], p["conf_c"], p["nh_n"], p["hold_n"]

    def is_pivot(h):
        if not (h >= 0 and h + pivR <= nE - 1):
            return False
        v = H[h]
        for i in range(max(0, h - pL), h + pivR + 1):
            if i != h and H[i] > v:
                return False
        return True

    def is_infl(i, Hp):
        if not (H[i] < Hp and i + 1 <= nE - 1):
            return False
        for q in range(i + 1, min(i + confC, nE - 1) + 1):
            if C[q] < L[i]:
                return False
            if C[q] > H[i]:
                return True
        return False

    def no_higher_before(i, bR):
        lo = max(bR, i - nhN)
        return all(H[q] <= H[i] for q in range(lo, i))

    sets = []
    for h in range(0, nE - pivR):
        if not is_pivot(h):
            continue
        Hr = H[h]
        bR, mn = -1, 1e100
        for i in range(h + 1, nE):
            if H[i] > Hr:
                break
            if L[i] < mn:
                mn, bR = L[i], i
        if not (bR > h and (Hr - mn) / Hr * 100 >= drop):
            continue
        iR, jW, conf = -1, -1, 0
        wFrom, sFrom = bR, bR + 1
        for _ in range(6):
            if sFrom > nE - 1:
                break
            jC = next((i for i in range(sFrom, nE) if H[i] > Hr), -1)
            if jC < 0:
                if p["show_pend"] and nE - 2 >= wFrom:
                    for pss in (0, 1):
                        if iR < 0:
                            for i in range(nE - 2, wFrom - 1, -1):
                                if (pss == 1 or no_higher_before(i, wFrom)) and is_infl(i, Hr):
                                    iR = i
                                    break
                break
            last_q = min(jC + holdN, nE - 1)
            hold = all(C[q] >= Hr for q in range(jC + 1, last_q + 1))
            if hold:
                if jC - 1 >= wFrom and jC - 1 >= h + 1:
                    for pss in (0, 1):
                        if iR < 0:
                            for i in range(jC - 1, max(wFrom, h + 1) - 1, -1):
                                if (pss == 1 or no_higher_before(i, wFrom)) and is_infl(i, Hr):
                                    iR = i
                                    break
                if iR > 0:
                    jW = jC
                    conf = 1 if jC + holdN > nE - 1 else 0
                break
            k2 = jC + 1
            while k2 <= nE - 1 and H[k2] > Hr:
                k2 += 1
            wFrom = sFrom = k2
        if iR > 0:
            dup = next((s for s in sets if s["i"] == iR and s["j"] == jW), None)
            if dup:
                if Hr > H[dup["h"]]:
                    dup["h"] = h
            else:
                sets.append({"h": h, "i": iR, "j": jW, "conf": conf})
    return sets


def find_sets(df: pd.DataFrame, p: dict | None = None, anchor: pd.DataFrame | None = None) -> dict:
    """df: 일봉 또는 주봉(open/high/low/close). anchor 를 주면(증권사 월봉) 그걸 그대로 씀."""
    p = {**F, **(p or {})}
    a = anchor if anchor is not None else to_anchor(df, p["anchor"])
    nH = len(a)
    nE = nH - 1 if p["skip_open"] else nH
    H, L, C = a["high"].to_numpy(float), a["low"].to_numpy(float), a["close"].to_numpy(float)
    pivL = p["piv_l"] or {"W": 52, "M": 60, "Q": 20}[p["anchor"]]
    used = (pivL, p["min_drop"], 0)
    sets = _find_sets(H, L, C, nE, pivL, p["min_drop"], p)
    if p["auto_relax"] and not sets:
        for st in (1, 2, 3):
            pL2 = pivL if st == 1 else max(4, pivL // 2) if st == 2 else max(4, pivL // 3)
            d2 = p["min_drop"] * (0.6 if st < 3 else 0.4)
            sets = _find_sets(H, L, C, nE, pL2, d2, p)
            if sets:
                used = (pL2, d2, st)
                break
    out = []
    for k, s in enumerate(sets, 1):
        row = {"no": k, "conf": s["conf"], "pending": s["j"] < 0,
               "first_high": (a["hi_date"].iloc[s["h"]], H[s["h"]]),
               "inflection": (a["hi_date"].iloc[s["i"]], H[s["i"]]),
               "top": (a["hi_date"].iloc[s["j"]], H[s["j"]]) if s["j"] >= 0 else None}
        out.append(row)
    return {"anchor": a, "sets": out, "piv_l": used[0], "drop": used[1], "relax": used[2]}


X_UNIT = "W"   # 사용자는 '주봉' 차트에 그림 → 기울기를 주봉 봉 번호로 (2026-12-16 AVGO 확인). "D" = 평일 수


def _x(d) -> int:
    """Pine 의 차트 봉 번호 대신: 주봉이면 그 주(월요일) 번호, 일봉이면 평일 수."""
    t = pd.Timestamp(d).normalize()
    if X_UNIT == "W":
        return int((t - pd.Timedelta(days=t.weekday()) - pd.Timestamp("2000-01-03")).days // 7)
    return int(np.busday_count(np.datetime64("2000-01-03"), np.datetime64(t.date())))


def channel(st: dict, at=None, p: dict | None = None, close: float | None = None) -> dict | None:
    """세트 하나로 채널 레벨 가격 (at 날짜 기준, 기본 오늘). 대기 세트는 None."""
    p = {**F, **(p or {})}
    if st["pending"] or not st["top"]:
        return None
    f = (lambda v: math.log(max(v, 1e-10))) if p["use_log"] else (lambda v: v)
    fi = math.exp if p["use_log"] else (lambda v: v)
    (d0, p0), (d1, p1), (d3, p3) = st["first_high"], st["inflection"], st["top"]
    x0, x1, x3 = _x(d0), _x(d1), _x(d3)
    if x1 <= x0:
        return None
    b0 = f(p0)
    sl = (f(p1) - b0) / (x1 - x0)
    w = f(p3) - (b0 + sl * (x3 - x0))
    if w <= 0:
        return None
    xt = _x(at or pd.Timestamp.today())
    base = b0 + sl * (xt - x0)
    ks = list(p["levels"])
    if close:  # 현재가가 레벨 범위 밖이면 위·아래로 한 칸씩 더 (가장 가까운 지지·저항이 늘 보이게)
        kc = (f(close) - base) / w
        ks = list(range(min(min(ks), math.floor(kc) - 1), max(max(ks), math.ceil(kc) + 1) + 1))
    return {"levels": {k: float(fi(base + k * w)) for k in ks}, "slope": sl, "w": w, "set": st["no"]}


def position(close: float, ch: dict) -> dict:
    """현재가가 몇 번 레벨 사이인지 + 바로 아래 지지·바로 위 저항 레벨."""
    lv = sorted(ch["levels"].items(), key=lambda x: x[1])
    below = [(k, v) for k, v in lv if v <= close]
    above = [(k, v) for k, v in lv if v > close]
    sup = below[-1] if below else None
    res = above[0] if above else None
    return {"sup": sup, "res": res,
            "txt": (f"피보 {sup[0]}({sup[1]:,.2f}) ~ {res[0]}({res[1]:,.2f}) 사이" if sup and res else
                    f"피보 {sup[0]} 위" if sup else f"피보 {res[0]} 아래" if res else "-")}


def analyze(df: pd.DataFrame, p: dict | None = None, anchor: pd.DataFrame | None = None) -> dict:
    """가장 최근 완성 세트로 채널을 만들고 현재 위치까지. 프로그램에서 쓰는 진입점."""
    r = find_sets(df, p, anchor)
    done = [s for s in r["sets"] if not s["pending"]]
    pend = [s for s in r["sets"] if s["pending"]]
    ch = channel(done[-1], df.index[-1], p, float(df["close"].iloc[-1])) if done else None
    pos = position(float(df["close"].iloc[-1]), ch) if ch else None
    return {**r, "last": done[-1] if done else None, "pending_set": pend[-1] if pend else None,
            "channel": ch, "pos": pos}
