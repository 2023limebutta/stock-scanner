"""검색 조건/지표 계산. 스캐너와 백테스트가 같은 함수를 써서 결과가 일치합니다."""
from __future__ import annotations

import numpy as np
import pandas as pd


def signal_frame(df: pd.DataFrame) -> pd.DataFrame:
    """일별로 5일 누적 수익률, 거래량 배수, 5일 중 상승일 수 계산."""
    c, v = df["close"], df["volume"]
    out = pd.DataFrame(index=df.index)
    out["ret1"] = c.pct_change()
    out["ret5"] = c / c.shift(5) - 1
    # 최근 5일 평균 거래량 ÷ 그 직전 20일 평균 거래량
    out["volx"] = v.rolling(5).mean() / v.shift(5).rolling(20).mean().replace(0, np.nan)
    out["updays"] = (c.diff() > 0).astype(int).rolling(5).sum()
    val = df["value"] if "value" in df and df["value"].sum() > 0 else c * v
    out["value5"] = val.rolling(5).sum()  # 5일 거래대금(원)
    out["hi_all"] = df["high"].cummax()
    return out


def passes(row, min_ret5, min_volx, min_updays) -> bool:
    return (row["ret5"] >= min_ret5 and row["volx"] >= min_volx and row["updays"] >= min_updays)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for n in (5, 20, 60, 120):
        d[f"ma{n}"] = d["close"].rolling(n).mean()
    delta = d["close"].diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d["rsi"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    d["vol20"] = d["volume"].rolling(20).mean()
    return d
