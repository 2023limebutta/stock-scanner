"""한투 서버가 안 될 때 쓰는 예비 시세 (일봉·주봉·월봉만) — 2026-12-18

국장: FinanceDataReader (네이버·KRX 무료) / 미장: yfinance (야후 무료)
※ 장중 1분봉은 대신할 수 없음 (무료 소스는 지연·제한) → 단타 1분봉 감시는 한투만 씀.
※ 무료 소스는 막히거나 형식이 바뀔 수 있음 → 예비용으로만.
"""
from __future__ import annotations

import pandas as pd

USED: dict = {"kr": 0, "us": 0}     # 오늘 예비 소스를 몇 번 썼는지 (메시지에 표시용)


def _resample(df: pd.DataFrame, period: str) -> pd.DataFrame:
    if period == "D" or df.empty:
        return df
    rule = {"W": "W-FRI", "M": "ME"}[period]
    g = df.resample(rule)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum(), "value": g["value"].sum()})
    return out.dropna(subset=["close"])


def kr_chart(code: str, start: str, end: str, period: str = "D") -> pd.DataFrame:
    import FinanceDataReader as fdr
    d = fdr.DataReader(code, pd.Timestamp(start), pd.Timestamp(end))
    if d is None or d.empty:
        return pd.DataFrame()
    df = pd.DataFrame({"open": d["Open"], "high": d["High"], "low": d["Low"], "close": d["Close"],
                       "volume": d["Volume"]}).astype(float)
    df["value"] = df["close"] * df["volume"]          # 대금은 근사치(종가×거래량)
    df.index = pd.to_datetime(df.index)
    df = df[df["close"] > 0]
    USED["kr"] += 1
    return _resample(df, period).tail(100)


def us_chart(symb: str, gubn: str = "0", n: int = 300) -> pd.DataFrame:
    import yfinance as yf
    iv = {"0": "1d", "1": "1wk", "2": "1mo"}[str(gubn)]
    per = {"0": "2y" if n <= 500 else "10y", "1": "10y", "2": "max"}[str(gubn)]
    d = yf.Ticker(symb.replace("/", "-")).history(period=per, interval=iv, auto_adjust=False)
    if d is None or d.empty:
        return pd.DataFrame()
    df = pd.DataFrame({"open": d["Open"], "high": d["High"], "low": d["Low"], "close": d["Close"],
                       "volume": d["Volume"]}).astype(float)
    df["value"] = df["close"] * df["volume"]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    USED["us"] += 1
    return df[df["close"] > 0].tail(n)


def note() -> str:
    parts = [f"국장 {USED['kr']}건" if USED["kr"] else "", f"미장 {USED['us']}건" if USED["us"] else ""]
    parts = [p for p in parts if p]
    return f"ℹ 한투 응답이 없어 무료 시세(예비)로 대신한 조회: {' · '.join(parts)}" if parts else ""
