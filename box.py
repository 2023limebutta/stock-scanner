"""📦 박스권 돌파 스캔 (일봉).

박스 = 최근 W일 동안 종가가 넘지 못한 상단선(종가 최고치)을 2번 이상 두드린 구간.
돌파 = 그 상단을 종가로 처음 넘은 날. 최근 N일 안에 돌파했고 지금도 상단 위(또는 바로 위)에 있으면 잡는다.
박스 길이 W는 120일부터 15일까지 하루씩 줄여가며 시도해 조건이 맞는 '가장 긴 박스'를 고른다
(오래된 급등 꼭지가 섞인 긴 기간은 자동으로 탈락).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BOX_RULES = {
    "max_w": 120,          # 박스 최대 길이(거래일)
    "min_w": 15,           # 박스 최소 길이
    "min_touch": 2,        # 상단 터치 횟수(떨어진 구간 기준)
    "touch_tol": 3.0,      # 상단 몇 % 안에 고가가 오면 터치로 셈
    "max_height": 80.0,    # 박스 높이 상한 (상단/하단 -1, %). 하단 = 종가 하위 20%
    "recent": 5,           # 최근 며칠 안의 돌파까지
    "break_pct": 0.5,      # 상단보다 몇 % 위 종가여야 돌파로 인정
    "max_chase": 15.0,     # 지금 상단보다 몇 % 넘게 올라가 있으면 제외(추격 방지)
    "min_value_eok": 10,   # 돌파일 거래대금 하한(억)
    "stop_pct": 3.0,       # 손절 = 상단 아래 몇 %
}

STATUS = {
    "today": ("🔥", "오늘 돌파"),
    "hold": ("🟢", "돌파 후 유지"),
    "retest": ("🟡", "상단 재테스트(눌림)"),
}


def _touches(high: np.ndarray, top: float, tol: float) -> int:
    hit = high >= top * (1 - tol / 100)
    # 붙어 있는 날은 1번으로 (2일 이상 떨어져야 별도 터치)
    n, last = 0, -10
    for i in np.flatnonzero(hit):
        if i - last > 2:
            n += 1
        last = i
    return n


def find_box(df: pd.DataFrame, rules: dict | None = None) -> dict | None:
    R = {**BOX_RULES, **(rules or {})}
    if df is None or len(df) < 25:
        return None
    c, h = df["close"].to_numpy(float), df["high"].to_numpy(float)
    v = df["value"].to_numpy(float) if "value" in df else df["volume"].to_numpy(float) * c
    n = len(df)
    last = n - 1
    tol, bp = R["touch_tol"], R["break_pct"] / 100

    for b in range(last, max(last - int(R["recent"]), 20) - 1, -1):  # 돌파일 후보: 최근부터
        mw = int(R["min_w"])
        if b - mw < 0 or c[b] <= c[b - mw:b].max() * (1 + bp):
            continue  # 짧은 박스 상단도 못 넘으면 긴 박스도 불가
        for W in range(min(int(R["max_w"]), b), mw - 1, -1):
            seg_c, seg_h = c[b - W:b], h[b - W:b]
            top = seg_c.max()
            if not (c[b] > top * (1 + bp) and c[b - 1] <= top * (1 + bp)):
                continue
            bottom = np.percentile(seg_c, 20)
            height = (top / bottom - 1) * 100
            if height > R["max_height"]:
                continue
            t = _touches(seg_h, top, tol)
            if t < R["min_touch"]:
                continue
            after = c[b:]
            if after.min() < top * (1 - tol / 100):  # 돌파 후 박스 안으로 깊게 되돌아오면 실패
                continue
            if v[b] / 1e8 < R["min_value_eok"]:
                continue
            chase = (c[last] / top - 1) * 100
            if chase > R["max_chase"]:
                continue
            days = last - b
            status = "today" if days == 0 else ("retest" if chase <= tol else "hold")
            vol_x = v[b] / max(np.mean(v[b - W:b]), 1)
            stop = top * (1 - R["stop_pct"] / 100)
            target = top * (1 + height / 100 / 2)  # 박스 높이의 절반만큼 위 (보수적)
            return {
                "status": status, "W": W, "top": top, "bottom": bottom, "height": height,
                "touch": t, "days": days, "date": df.index[b], "chase": chase, "vol_x": vol_x,
                "value": v[b], "close": c[last], "entry": top, "stop": stop, "target": target,
                "rr": (target - top) / max(top - stop, 1e-9),
                "start": df.index[b - W],
            }
    return None


def scan(hist: dict, rules: dict | None = None) -> list[tuple[str, dict]]:
    out = []
    for code, df in hist.items():
        try:
            r = find_box(df, rules)
        except Exception:
            r = None
        if r:
            out.append((code, r))
    order = {"today": 0, "retest": 1, "hold": 2}
    out.sort(key=lambda x: (order[x[1]["status"]], -x[1]["vol_x"] * np.log(x[1]["W"])))
    return out


def levels(r: dict) -> list:
    return [(r["top"], f"박스 상단 {r['top']:,.0f}", "#ff6d00", "solid"),
            (r["bottom"], f"박스 하단 {r['bottom']:,.0f}", "#1565c0", "solid"),
            (r["stop"], f"손절 {r['stop']:,.0f}", "#1565c0", "dot"),
            (r["target"], f"목표 {r['target']:,.0f}", "#d32f2f", "dash")]
