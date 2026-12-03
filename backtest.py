"""백테스트: 'STEP 1 조건에 걸린 날 다음날 시가에 샀다면 N일 뒤 수익률은?'

한계(결과 해석 시 꼭 감안):
- 생존편향: 지금 상장돼 있는 종목만 대상 (그 사이 상폐된 종목 제외 → 결과가 좋게 나옴)
- 시총 필터는 '현재' 시총 기준
- 수급(외국인/기관) 조건은 과거 데이터가 30일치뿐이라 백테스트에서 제외
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from signals import signal_frame

HORIZONS = (1, 5, 20)


def run(hist: dict[str, pd.DataFrame], names: dict, min_ret5, min_volx, min_updays,
        lookback_days=250, cost=0.0025, cooldown=5):
    trades, base = [], {h: [] for h in HORIZONS}
    for code, df in hist.items():
        if len(df) < 40:
            continue
        df = df.tail(lookback_days + 30)
        sf = signal_frame(df)
        o, c = df["open"].values, df["close"].values
        n = len(df)
        sig = ((sf["ret5"] >= min_ret5) & (sf["volx"] >= min_volx) & (sf["updays"] >= min_updays)).values
        start = max(25, n - lookback_days)
        last_sig = -10**9
        for t in range(start, n - 1):
            # 비교 기준: 조건과 무관하게 아무 날에나 샀을 때
            for h in HORIZONS:
                if t + h < n and o[t + 1] > 0:
                    base[h].append(c[t + h] / o[t + 1] - 1 - cost)
            if not sig[t] or t - last_sig < cooldown:
                continue
            last_sig = t
            entry = o[t + 1]
            if entry <= 0:
                continue
            tr = {"신호일": df.index[t].date(), "코드": code, "종목": names.get(code, code),
                  "5일누적": sf["ret5"].iloc[t], "거래량배수": sf["volx"].iloc[t], "진입가(익일시가)": entry}
            for h in HORIZONS:
                exit_i = t + h  # 진입일(t+1)부터 h거래일째 종가
                tr[f"{h}일 수익률"] = (c[exit_i] / entry - 1 - cost) if exit_i < n else np.nan
            trades.append(tr)
    tdf = pd.DataFrame(trades)
    summary = []
    for h in HORIZONS:
        col = f"{h}일 수익률"
        s = tdf[col].dropna() if not tdf.empty else pd.Series(dtype=float)
        b = pd.Series(base[h])
        summary.append({
            "보유기간": f"{h}일",
            "신호 수": len(s),
            "승률": (s > 0).mean() if len(s) else np.nan,
            "평균": s.mean() if len(s) else np.nan,
            "중앙값": s.median() if len(s) else np.nan,
            "최악 10%": s.quantile(0.1) if len(s) else np.nan,
            "최고 10%": s.quantile(0.9) if len(s) else np.nan,
            "비교: 아무 날 매수 평균": b.mean() if len(b) else np.nan,
            "비교: 아무 날 승률": (b > 0).mean() if len(b) else np.nan,
        })
    return pd.DataFrame(summary), tdf


def verdict_text(summary: pd.DataFrame) -> str:
    r5 = summary.set_index("보유기간").loc["5일"]
    if r5["신호 수"] < 30:
        return "신호가 30건 미만이라 통계적으로 의미 있는 결론을 내리기 어렵습니다. 기간을 늘리거나 조건을 완화하세요."
    edge = r5["평균"] - r5["비교: 아무 날 매수 평균"]
    if r5["평균"] <= 0:
        return (f"비용 차감 후 5일 평균 {r5['평균']*100:+.2f}% — 이 조건은 과거에 돈이 되지 않았습니다. "
                "'이미 오른 종목 추격'의 전형적인 결과일 수 있습니다.")
    if edge <= 0:
        return (f"5일 평균 {r5['평균']*100:+.2f}%로 플러스지만, 아무 날 매수({r5['비교: 아무 날 매수 평균']*100:+.2f}%)보다 낫지 않습니다. "
                "조건 자체의 우위는 없고 시장 흐름 덕일 가능성.")
    return (f"5일 평균 {r5['평균']*100:+.2f}%로 아무 날 매수 대비 {edge*100:+.2f}%p 우위. "
            "단, 생존편향·현재 시총 기준이라 실제 성과는 이보다 낮게 보수적으로 보세요. 최악 10% 구간 손실 폭도 확인하세요.")
