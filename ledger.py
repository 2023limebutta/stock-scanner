"""📒 신호 결과 장부 — 리딩방 엑셀처럼 신호마다 기록하고, 손절 % 별로 누적 손익을 비교합니다.

리딩방 표와 다른 점
  · 최저가가 '익절 전'인지 '익절 후'인지 1분봉 순서로 판정합니다 (같은 1분봉에서 둘 다 닿으면 손절로 봄).
  · 수수료·세금(왕복 0.23%)을 뺀 순손익으로 계산합니다.
  · 한 건당 300만원 매수 기준 (rules.json "ledger": {"unit": 3000000} 으로 변경).
"""
from __future__ import annotations

import csv
import io
import math

import pandas as pd

LG = {
    "unit": 3_000_000,          # 한 건당 매수 금액(원)
    "fee": 0.23,                # 왕복 수수료+세금 %
    "target": 2.0,              # 익절 %
    "stops": [1.5, 2.0, 3.0, 5.0],  # 비교할 손절 %
}


def _first_touch(after: pd.DataFrame, price: float, up: bool):
    hit = after["high"] >= price if up else after["low"] <= price
    if not hit.any():
        return None
    return hit.idxmax()


def clean_bars(m: pd.DataFrame, wick: float = 5.0) -> tuple[pd.DataFrame, int]:
    """1분봉 고가·저가가 그 봉 시가·종가에서 ±wick% 넘게 튀면 데이터 오류로 보고 잘라냄.
    (12/11~16 장부: 진입 봉 저가가 −10~−20%로 찍혀 전부 손절 처리된 문제)"""
    if m is None or m.empty:
        return m, 0
    m = m.copy()
    hi_ok = m[["open", "close"]].max(axis=1) * (1 + wick / 100)
    lo_ok = m[["open", "close"]].min(axis=1) * (1 - wick / 100)
    bad = int(((m["high"] > hi_ok) | (m["low"] < lo_ok)).sum())
    m["high"] = m["high"].clip(upper=hi_ok)
    m["low"] = m["low"].clip(lower=lo_ok)
    return m, bad


def evaluate(m: pd.DataFrame, entry_time: str, entry: float, target_pct: float | None = None,
             stops=None, fee=None, end_hm: str = "1510", include_entry_bar: bool = False) -> dict:
    """진입(HH:MM 봉 종가) 이후 1분봉으로 결과를 판정.

    반환: 최고가·최저가와 그 시각, 익절가 첫 도달 시각, 손절 시나리오별 결과·순수익률(%).
    """
    tp = LG["target"] if target_pct is None else target_pct
    stops = stops or LG["stops"]
    fee = LG["fee"] if fee is None else fee
    m, bad = clean_bars(m)
    hm = m.index.strftime("%H:%M")
    # include_entry_bar=True: 장중 알림과 똑같이 진입한 1분봉부터 판정 (프로그램 신호)
    after = m[((hm >= entry_time) if include_entry_bar else (hm > entry_time)) & (m.index.strftime("%H%M") <= end_hm)]
    out = {"entry": entry, "entry_time": entry_time, "bad_bars": bad}
    if after.empty:
        out.update(high=entry, high_t="", low=entry, low_t="", tp_t="", last=entry, scen={})
        for s in stops:
            out["scen"][s] = {"result": "미체결", "ret": 0.0}
        return out
    out["high"], out["high_t"] = float(after["high"].max()), after["high"].idxmax().strftime("%H:%M")
    out["low"], out["low_t"] = float(after["low"].min()), after["low"].idxmin().strftime("%H:%M")
    out["last"] = float(after["close"].iloc[-1])
    tgt = entry * (1 + tp / 100)
    t_tp = _first_touch(after, tgt, up=True)
    out["tp_t"] = t_tp.strftime("%H:%M") if t_tp is not None else ""
    out["scen"] = {}
    for s in stops:
        t_sl = _first_touch(after, entry * (1 - s / 100), up=False)
        if t_sl is not None and (t_tp is None or t_sl <= t_tp):
            res, gross = "손절", -s
        elif t_tp is not None:
            res, gross = "익절", tp
        else:
            res, gross = "청산", (out["last"] / entry - 1) * 100
        out["scen"][s] = {"result": res, "ret": round(gross - fee, 3)}
    return out


def row(day: str, code: str, name: str, src: str, kind: str, ev: dict, extra: dict | None = None) -> dict:
    r = {"day": day, "code": code, "name": name, "src": src, "kind": kind,
         "entry_time": ev["entry_time"], "entry": round(ev["entry"], 2),
         "high": round(ev["high"], 2), "high_t": ev["high_t"], "low": round(ev["low"], 2), "low_t": ev["low_t"],
         "mae": round((ev["low"] / ev["entry"] - 1) * 100, 2), "tp_t": ev["tp_t"], "last": round(ev["last"], 2),
         "bad_bars": ev.get("bad_bars", 0)}
    for s, v in ev["scen"].items():
        r[f"sl{s:g}"] = v["result"]
        r[f"ret{s:g}"] = v["ret"]
    r.update(extra or {})
    return r


def summary(rows: list[dict], unit=None, stops=None, title="") -> list[str]:
    """손절 %별 건수·승률·누적 손익(원). 리딩방 '누적5%/4%/3%' 표와 같은 비교."""
    unit = unit or LG["unit"]
    stops = stops or LG["stops"]
    if not rows:
        return [f"{title} 기록 없음"] if title else ["기록 없음"]
    L = [f"{title} {len(rows)}건 · 건당 {unit / 1e4:,.0f}만원 · 수수료 {LG['fee']}% 차감"] if title else []
    best = None
    own = [r["own_ret"] for r in rows if isinstance(r.get("own_ret"), (int, float))]
    if own:
        win = sum(1 for x in own if x > 0)
        L.append(f"  실제 규칙(오더 컷·프로그램 손절): {len(own)}건 승률 {win / len(own) * 100:.0f}% · "
                 f"건당 {sum(own) / len(own):+.2f}% · 누적 {sum(unit * x / 100 for x in own):+,.0f}원")
    for s in stops:
        rets = [r.get(f"ret{s:g}") for r in rows if r.get(f"ret{s:g}") is not None]
        if not rets:
            continue
        win = sum(1 for x in rets if x > 0)
        pnl = sum(unit * x / 100 for x in rets)
        avg = sum(rets) / len(rets)
        L.append(f"  손절 -{s:g}%: 승률 {win / len(rets) * 100:.0f}% · 건당 {avg:+.2f}% · 누적 {pnl:+,.0f}원")
        if best is None or pnl > best[1]:
            best = (s, pnl)
    if best:
        L.append(f"  → 지금까지는 손절 -{best[0]:g}%가 가장 나음" if best[1] > 0
                 else "  → 어떤 손절 기준으로도 누적 손실 — 따라 하지 말 것")
    return L


def to_csv(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keys)
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if isinstance(r.get(k), float) and math.isnan(r[k]) else r.get(k, "")) for k in keys})
    return buf.getvalue().encode("utf-8-sig")  # 엑셀에서 한글 안 깨지게
