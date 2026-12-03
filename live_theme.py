"""⚡ 실시간 주도 테마.

한투 순위 API(거래대금 상위·상승률 상위, 코스피/코스닥 각각 → 최대 120종목)를 받아
대표 테마별로 묶는다. 4번 호출이라 1분마다 갱신해도 부담 없음.
"""
from __future__ import annotations

import math

import pandas as pd


def fetch_ranks(client, demo: bool = False) -> tuple[pd.DataFrame, list[str]]:
    if demo:
        from demo import demo_live_rank
        calls = [("거래대금", lambda m: demo_live_rank(client, m, "value")),
                 ("상승률", lambda m: demo_live_rank(client, m, "fluct"))]
    else:
        from kis_client import fluct_rank, volume_rank
        calls = [("거래대금", lambda m: volume_rank(client, m, "3")), ("상승률", lambda m: fluct_rank(client, m))]
    parts, errs = [], []
    for lab, fn in calls:
        for mk in ("0001", "1001"):
            try:
                d = fn(mk)
                d["src"] = lab
                parts.append(d)
            except Exception as e:
                errs.append(f"{lab}/{'코스피' if mk == '0001' else '코스닥'}: {e}")
    if not parts:
        return pd.DataFrame(columns=["code", "name", "price", "chg", "value", "src"]), errs
    df = pd.concat(parts, ignore_index=True)
    df = df[df["code"].str.len() == 6]
    df = df.sort_values("value", ascending=False).drop_duplicates("code")
    return df.reset_index(drop=True), errs


def board(rank: pd.DataFrame, themes: pd.DataFrame, top: int = 8) -> list[dict]:
    """순위 종목을 대표 테마로 묶어 점수순. 점수 = 상승 종목수×2 + 평균 등락률×0.3 + log(거래대금 합, 억)."""
    if rank.empty:
        return []
    th = themes.drop_duplicates("code").set_index("code")["theme"]
    r = rank.assign(theme=rank["code"].map(th)).dropna(subset=["theme"])
    out = []
    for t, g in r.groupby("theme"):
        up = g[g["chg"] > 0]
        if up.empty:
            continue
        val = g["value"].sum() / 1e8
        score = len(up) * 2 + up["chg"].mean() * 0.3 + math.log1p(val)
        g = g.sort_values("value", ascending=False)
        out.append({"theme": t, "score": score, "n": len(g), "n_up": len(up), "avg": g["chg"].median(),
                    "value": val, "leader": g.iloc[0]["code"], "rows": g.to_dict("records")})
    out.sort(key=lambda x: -x["score"])
    return out[:top]


def peers(theme: str, themes: pd.DataFrame, stocks: pd.DataFrame, exclude: set, n: int = 5) -> list[str]:
    """같은 테마인데 순위에 아직 안 든 종목(전일 거래대금 상위 n) — '덜 오른 동료주' 후보."""
    mem = [c for c in themes.loc[themes["theme"] == theme, "code"] if c in stocks.index and c not in exclude]
    col = "전일거래대금(억)" if "전일거래대금(억)" in stocks.columns else "시가총액"
    return stocks.loc[mem].sort_values(col, ascending=False).head(n).index.tolist()
