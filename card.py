"""국장·미장 공통 종목 카드 — 텔레그램에서 모든 추천이 같은 모양으로 보이게 (2026-12-16).

1. 종목 가격 (등락)
🟢 매수  언제·얼마에
🛑 손절  가격 (−%)
🎯 목표  가격 (+%)
💰 수량 · 손절 시 손실 · 손익비
📌 근거
"""
from __future__ import annotations


def px(v, usd: bool) -> str:
    if v is None:
        return "-"
    return f"${v:,.2f}" if usd else f"{v:,.0f}"


def pct(a, b) -> str:
    return f"{(a / b - 1) * 100:+.1f}%"


def card(head: str, buy: str, stop: float | None, target: float | None, base: float | None, usd: bool,
         money: str = "", why: str = "", stop_note: str = "", tgt_note: str = "") -> list[str]:
    """base = 손절·목표 %를 계산할 기준가(진입가)."""
    L = [head, f"🟢 매수  {buy}"]
    if stop:
        L.append(f"🛑 손절  {px(stop, usd)}" + (f" ({pct(stop, base)})" if base else "") + (f" · {stop_note}" if stop_note else ""))
    elif stop_note:
        L.append(f"🛑 손절  {stop_note}")
    if target:
        L.append(f"🎯 목표  {px(target, usd)}" + (f" ({pct(target, base)})" if base else "") + (f" · {tgt_note}" if tgt_note else ""))
    elif tgt_note:
        L.append(f"🎯 목표  {tgt_note}")
    if money:
        L.append(f"💰 {money}")
    if why:
        L.append(f"📌 {why}")
    return L
