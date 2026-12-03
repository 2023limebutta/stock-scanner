"""테마 순위 (알파스퀘어 '급상승 테마' 방식 벤치마크).

- 테마 등락률 = 소속 종목 당일 등락률의 단순 평균
- 상승/보합/하락 종목 수
- 순위 변동 = 전일 기준 순위와 비교
- 기간 수익률(1주·1개월·3개월·6개월·12개월) = 소속 종목 동일가중 지수
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PERIODS = {"1주": 5, "1개월": 21, "3개월": 63, "6개월": 126, "12개월": 250}


def wide(hist: dict[str, pd.DataFrame], col: str) -> pd.DataFrame:
    return pd.DataFrame({c: df[col] for c, df in hist.items() if len(df)}).sort_index()


def rank_themes(hist, themes: pd.DataFrame, min_members=3):
    closes = wide(hist, "close")
    if closes.empty or len(closes) < 3:
        return pd.DataFrame(), {}
    rets = closes.pct_change(fill_method=None)
    t0, t1 = rets.index[-1], rets.index[-2]
    rows, index_series = [], {}
    for (tcode, tname), g in themes.groupby(["theme_code", "theme"]):
        mem = [c for c in dict.fromkeys(g["code"]) if c in closes.columns]
        if len(mem) < min_members:
            continue
        today = rets.loc[t0, mem].dropna()
        if today.empty:
            continue
        prev = rets.loc[t1, mem].dropna()
        daily = rets[mem].mean(axis=1, skipna=True).fillna(0)
        idx = (1 + daily).cumprod()
        index_series[tname] = idx
        r = {"theme_code": tcode, "theme": tname,
             "category": g["category"].iloc[0] if "category" in g else "",
             "chg": today.mean(), "prev_chg": prev.mean() if len(prev) else np.nan,
             "up": int((today > 0).sum()), "flat": int((today == 0).sum()), "down": int((today < 0).sum()),
             "n": len(mem)}
        for lab, n in PERIODS.items():
            valid = closes[mem].iloc[-(n + 1):].notna().all().mean() if len(closes) > n else 0
            r[lab] = idx.iloc[-1] / idx.iloc[-1 - n] - 1 if len(idx) > n and valid >= 0.5 else np.nan
        rows.append(r)
    df = pd.DataFrame(rows)
    if df.empty:
        return df, {}
    df["rank"] = df["chg"].rank(ascending=False, method="first").astype(int)
    df["prev_rank"] = df["prev_chg"].rank(ascending=False, method="first")
    df["move"] = (df["prev_rank"] - df["rank"]).fillna(0).astype(int)
    df = df.sort_values("rank").reset_index(drop=True)
    df.attrs["date"] = str(t0.date())
    return df, index_series


def theme_stocks(hist, themes, theme: str) -> pd.DataFrame:
    """테마 상세 화면용 종목 표: 현재가(종가), 당일 등락률, 당일 거래대금, 5일 수익률, 역할."""
    mem = [c for c in dict.fromkeys(themes.loc[themes["theme"] == theme, "code"]) if c in hist]
    rows = []
    for c in mem:
        df = hist[c]
        if len(df) < 6:
            continue
        rows.append({"code": c, "close": df["close"].iloc[-1], "chg": df["close"].iloc[-1] / df["close"].iloc[-2] - 1,
                     "value": df["value"].iloc[-1], "ret5": df["close"].iloc[-1] / df["close"].iloc[-6] - 1,
                     "value5": df["value"].iloc[-5:].sum(), "date": df.index[-1]})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out = out[out["date"] == out["date"].max()].copy()
    score = out["ret5"].rank(pct=True) + out["value5"].rank(pct=True)
    out["role"] = ""
    out.loc[score.idxmax(), "role"] = "대장"
    out.loc[(out["role"] == "") & (out["ret5"] > 0), "role"] = "수혜"
    return out.set_index("code")


def bar_blocks(up, flat, down, width=10) -> str:
    tot = max(up + flat + down, 1)
    u = round(up / tot * width)
    d = round(down / tot * width)
    f = max(width - u - d, 0)
    return "🟥" * u + "⬜" * f + "🟦" * d
