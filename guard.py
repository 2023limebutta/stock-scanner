"""『시장의 마법사들: 더 넥스트 제너레이션』 원칙 반영 (2026-12-17)

1. 시장 필터   : 지수(나스닥 QQQ / 코스닥150) 10일선 < 20일선이면 '하락장 모드' → 지금 매수 멈춤, 대기만
2. 200일선     : 스윙은 200일선 위 종목만 (프뢸리히)
3. 주도주      : 1·3·6개월 상승률 상위 2% → 🏆주도 표시·정렬 우선 (쿨라메기)
4. 청산        : 절반 익절 뒤 남은 물량은 10일선 아래 종가면 정리 (고정 목표 대신)
5. 연속 손실   : 최근 10건 중 손절 7건 이상이면 수량 절반 (베리·슈웨거)
"""
from __future__ import annotations

import pandas as pd

G = {"top_pct": 2.0, "streak_n": 10, "streak_k": 7, "streak_mult": 0.5}


def market_mode(df: pd.DataFrame | None, name: str) -> dict:
    """지수(또는 지수 ETF) 일봉 → 10일선·20일선 비교."""
    if df is None or len(df) < 21:
        return {"bear": False, "txt": ""}
    c = df["close"].astype(float)
    m10, m20 = c.rolling(10).mean().iloc[-1], c.rolling(20).mean().iloc[-1]
    bear = bool(m10 < m20)
    txt = (f"⚠ 하락장 모드 — {name} 10일선 {m10:,.2f} < 20일선 {m20:,.2f} · 지금 매수 멈춤, 대기만"
           if bear else f"✅ {name} 10일선 > 20일선 (매수 가능)")
    return {"bear": bear, "txt": txt, "m10": m10, "m20": m20}


def returns(df: pd.DataFrame) -> tuple:
    c = df["close"].astype(float)
    f = lambda n: (c.iloc[-1] / c.iloc[-1 - n] - 1) * 100 if len(c) > n else None
    return f(21), f(63), f(126)


def leaders(rets: dict, top_pct: float | None = None) -> set:
    """rets: 종목 → (1개월, 3개월, 6개월 수익률). 어느 하나라도 상위 top_pct% 이면 주도주."""
    p = 1 - (top_pct or G["top_pct"]) / 100
    df = pd.DataFrame(rets, index=["m1", "m3", "m6"]).T
    out = set()
    for col in df.columns:
        s = df[col].dropna()
        if len(s) >= 20:
            out |= set(s[s >= s.quantile(p)].index)
    return out


def above_ma200(df: pd.DataFrame, price: float | None = None) -> bool | None:
    c = df["close"].astype(float)
    if len(c) < 200:
        return None
    return (price if price is not None else c.iloc[-1]) > c.rolling(200).mean().iloc[-1]


def streak(results: list) -> dict:
    """results: 최근 순서대로의 결과 문자열 목록(마감된 거래만). '손절'이 들어가면 손절로 셈."""
    last = [r for r in results if r][-G["streak_n"]:]
    n_stop = sum(1 for r in last if "손절" in str(r))
    cut = len(last) >= G["streak_n"] and n_stop >= G["streak_k"]
    return {"mult": G["streak_mult"] if cut else 1.0, "n": len(last), "stops": n_stop,
            "txt": f"⚠ 최근 {len(last)}건 중 손절 {n_stop}건 → 수량 절반" if cut else ""}


EXIT_RULE = "절반 익절 뒤 남은 물량은 10일선 아래 종가면 정리 (고정 목표 대신)"
