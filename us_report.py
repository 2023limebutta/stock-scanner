"""🇺🇸 미장 리포트 — 지수 → 섹터 ETF → 종목 (스윙용, 미국장 마감 후 아침).

종목마다: 일봉 상승추세 · SJ2 지지/저항(해외 설정) · 마스 피보나치 채널 위치 · 박스권 돌파
⭐ = 일봉 상승추세 + (박스 돌파/재테스트 또는 피보 레벨을 막 넘음)
ETF TOP20: 레버리지·인버스·커버드콜·버퍼·크립토 제외, 1일(매일)·1주(금요일 장 후)·1개월(월말 장 후)
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

import box as BX
import fib
import sj2
from daytrade import trend_daily
from us_data import etf_master, get_bars

APP_DIR = Path(__file__).parent
US_SJ = {"sj_abs": 0.03, "touch_pct": 0.5, "min_box": 10.0}   # SJ2 해외 모드: SJ 3틱($0.03)·터치 0.5%·BOX 10% (Pine 기본값)


def sectors() -> pd.DataFrame:
    d = pd.read_csv(APP_DIR / "us_sectors.csv", dtype=str).fillna("")
    d["holdings"] = d["holdings"].str.split()
    return d


def ret(df: pd.DataFrame, n: int) -> float:
    if df is None or len(df) <= n:
        return float("nan")
    return (df["close"].iloc[-1] / df["close"].iloc[-1 - n] - 1) * 100


def analyze(daily: pd.DataFrame, weekly: pd.DataFrame | None, monthly: pd.DataFrame | None = None) -> dict:
    tr_txt, tr_ok = trend_daily(daily)
    c = float(daily["close"].iloc[-1])
    out = {"close": c, "d1": ret(daily, 1), "w1": ret(daily, 5), "m1": ret(daily, 21),
           "trend": tr_ok, "trend_txt": tr_txt, "sup": None, "res": None, "fib": None, "fib_txt": "", "box": None,
           "lines": []}
    try:
        lv = sj2.levels_for(daily, weekly, US_SJ)
        out["sup"] = lv["sup"][0] if lv["sup"] else None
        out["res"] = lv["res"][0] if lv["res"] else None
        out["lines"] = [(v, n) for v, n in lv["lines"] if 0.8 * c < v < 1.25 * c]
        out["b1"] = lv["base"]["b1"][0] if lv["base"]["b1"] else None
        out["b2"] = lv["base"]["b2"][0] if lv["base"]["b2"] else None
    except Exception:
        pass
    try:
        if monthly is not None and len(monthly) >= 24:
            fa = fib.analyze(daily, anchor=fib.anchor_from(monthly, weekly, daily))
        elif weekly is not None and len(weekly) >= 60:
            fa = fib.analyze(weekly)
        else:
            fa = None
        if fa:
            if fa["pos"]:
                out["fib"] = fa
                out["fib_txt"] = fa["pos"]["txt"]
                prev = float(daily["close"].iloc[-6]) if len(daily) > 6 else c
                sup = fa["pos"]["sup"]
                out["fib_break"] = bool(sup and prev < sup[1] <= c)  # 최근 5일 안에 피보 레벨 돌파
            elif fa["pending_set"]:
                out["fib_txt"] = "피보 세트 대기(첫고점 돌파 전)"
    except Exception:
        pass
    try:
        out["box"] = BX.find_box(daily, {"min_value_eok": 0})
    except Exception:
        pass
    b = out["box"]
    out["star"] = tr_ok and ((b and b["status"] in ("today", "retest")) or out.get("fib_break", False))
    return out


def fetch(client, sym, exch, demo, n_daily=400, n_weekly=520, n_monthly=200):
    from us_screen import complete_only
    d = complete_only(get_bars(client, sym, exch, "0", n_daily, demo))   # 안 끝난 오늘(뉴욕) 봉 제외
    w = get_bars(client, sym, exch, "1", n_weekly, demo)
    m = get_bars(client, sym, exch, "2", n_monthly, demo)
    return sym, d, (w, m)


def build(client, demo=False, workers=4) -> dict:
    sec = sectors()
    syms = {}
    for _, r in sec.iterrows():
        syms[r["etf"]] = r["exch"]
        for h in r["holdings"]:
            syms.setdefault(h, "NAS")
    data = {}
    with ThreadPoolExecutor(workers) as ex:
        for sym, d, w in ex.map(lambda kv: fetch(client, kv[0], kv[1], demo), syms.items()):
            if d is not None and len(d) >= 30:
                data[sym] = (d, w)
    rows = []
    for _, r in sec.iterrows():
        if r["etf"] not in data:
            continue
        d = data[r["etf"]][0]
        rows.append({"etf": r["etf"], "sector": r["sector"], "d1": ret(d, 1), "w1": ret(d, 5), "m1": ret(d, 21),
                     "holdings": [h for h in r["holdings"] if h in data], "index": not r["holdings"]})
    sb = pd.DataFrame(rows)
    stocks = {}
    for sym, (d, wm) in data.items():
        if sym in set(sec["etf"]) and sym not in {h for hs in sec["holdings"] for h in hs}:
            continue
        stocks[sym] = analyze(d, wm[0], wm[1])
    data = {k: (d, wm[0]) for k, (d, wm) in data.items()}
    session = max(d.index[-1] for d, _ in data.values()) if data else None
    return {"sectors": sb, "stocks": stocks, "data": data, "session": session}


def _fmt_stock(sym, a):
    parts = [f"{'⭐ ' if a['star'] else ''}{sym} ${a['close']:,.2f} {a['d1']:+.1f}%",
             "추세✔" if a["trend"] else "추세✘"]
    sr = "/".join(x for x in (a["sup"] and f"지지 {a['sup']:,.2f}", a["res"] and f"저항 {a['res']:,.2f}") if x)
    if sr:
        parts.append("SJ2 " + sr)
    if a["fib_txt"]:
        parts.append(a["fib_txt"] + (" (돌파↑)" if a.get("fib_break") else ""))
    b = a["box"]
    if b:
        parts.append({"today": "📦 박스 돌파", "retest": "📦 상단 재테스트", "hold": "📦 돌파 유지"}[b["status"]]
                     + f" {b['top']:,.2f}")
    return " · ".join(parts)


def star_card(sym: str, a: dict, sz: dict | None) -> list[str]:
    """⭐ 종목을 국장과 같은 카드 모양으로."""
    import card as K
    pl = us_plan(a, sz)
    why = " · ".join(x for x in (
        "추세✔" if a["trend"] else "",
        {"today": "박스 돌파", "retest": "박스 상단 재테스트", "hold": "박스 돌파 유지"}.get((a["box"] or {}).get("status"), ""),
        a["fib_txt"] or "") if x)
    head = f"⭐ {sym} ${a['close']:,.2f} ({a['d1']:+.1f}%)"
    if not pl:
        return K.card(head, "보류 — 바로 아래 지지가 없어 손절 기준 없음", None, None, None, True, why=why)
    e = pl["entry"]
    money = f"{pl['qty']}주 · 손절 시 −${pl['max_loss']:,.0f} · 손익비 {pl['rr_net']:.1f}" + (" ⚠" + ", ".join(pl["warn"]) if pl["warn"] else "")
    return K.card(head, f"오늘 밤 ${e:,.2f} 근처 · 시가 ${e * 1.03:,.2f}(+3%) 넘으면 패스",
                  pl["stop"], pl["target"], e, True, money=money, why=why)


def telegram_text(res: dict, now_kst) -> str:
    sb = res["sectors"]
    ss = res["session"]
    L = [f"🇺🇸 미국장 리포트 ({ss:%m/%d} 마감 · 한국 {now_kst:%m/%d %H:%M})", ""]
    idx = sb[sb["index"]]
    if len(idx):
        L.append("📊 지수: " + " · ".join(f"{r.sector} {r.d1:+.2f}%" for r in idx.itertuples()))
    sec = sb[~sb["index"]].sort_values("d1", ascending=False)
    if len(sec):
        L += ["", "🔼 강한 섹터 (1일 · 1주)"]
        L += [f"  {r.sector}({r.etf}) {r.d1:+.2f}% · {r.w1:+.1f}%" for r in sec.head(3).itertuples()]
        L += ["🔽 약한 섹터"]
        L += [f"  {r.sector}({r.etf}) {r.d1:+.2f}% · {r.w1:+.1f}%" for r in sec.tail(3).iloc[::-1].itertuples()]
        L.append("")
        for r in sec.head(3).itertuples():
            L.append(f"▶ {r.sector}({r.etf}) 종목")
            for h in sorted(r.holdings, key=lambda x: -res["stocks"][x]["d1"] if x in res["stocks"] else 0):
                if h in res["stocks"]:
                    a = res["stocks"][h]
                    L.append(f"  {h} ${a['close']:,.2f} ({a['d1']:+.1f}%)" + (" ⭐" if a["star"] else ""))
            L.append("")
    stars = [(s, a) for s, a in res["stocks"].items() if a["star"]]
    stars.sort(key=lambda x: -x[1]["d1"])
    L.append("⭐ 매수 후보 (상승추세 + 박스 돌파·재테스트 또는 피보 돌파)")
    L.append("")
    for s_, a in stars[:8]:
        L += star_card(s_, a, res.get("sz"))
        L.append("")
    if not stars:
        L.append("  없음")
    L += ["", "※ 스윙 참고용 · 규칙 기반 자동 분석 · 투자 권유 아님"]
    return "\n".join(L)


# ---------------------------------------------------------------- ETF TOP20
def etf_top(client, data_dir, demo=False, max_n: int = 4000, min_value: float = 2e6, workers=6) -> dict:
    master = pd.read_csv(APP_DIR / "us_etfs.csv", dtype=str) if demo else etf_master(data_dir)
    master = master.head(max_n)

    def one(r):
        from us_screen import complete_only
        d = complete_only(get_bars(client, r.symbol, r.exch, "0", 30, demo))
        return r.symbol, r.name, d

    rows = []
    with ThreadPoolExecutor(workers) as ex:
        for sym, name, d in ex.map(one, master.itertuples()):
            if d is None or len(d) < 23:
                continue
            v = d["value"].tail(20).mean()
            if v and v < min_value:
                continue
            rows.append({"symbol": sym, "name": name, "close": d["close"].iloc[-1],
                         "d1": ret(d, 1), "w1": ret(d, 5), "m1": ret(d, 21), "value": v})
    return {"table": pd.DataFrame(rows), "n_master": len(master)}


def etf_text(top: dict, periods: list[str], session) -> str:
    t = top["table"]
    name = {"d1": "1일", "w1": "1주", "m1": "1개월"}
    L = [f"📈 미국 ETF 상승·하락 TOP20 ({session:%m/%d} 마감 · {len(t)}개 중, 레버리지·인버스·커버드콜·버퍼·크립토 제외)"]
    for p in periods:
        s = t.dropna(subset=[p]).sort_values(p, ascending=False)
        L += ["", f"🔼 {name[p]} 상승 TOP20"]
        L += [f"{i}. {r.symbol} {r[p]:+.2f}% · {str(r['name'])[:28]}" for i, (_, r) in enumerate(s.head(20).iterrows(), 1)]
        L += ["", f"🔽 {name[p]} 하락 TOP20"]
        L += [f"{i}. {r.symbol} {r[p]:+.2f}% · {str(r['name'])[:28]}"
              for i, (_, r) in enumerate(s.tail(20).iloc[::-1].iterrows(), 1)]
    return "\n".join(L)


def periods_for(session) -> list[str]:
    """매일 1일, 금요일 장 후엔 1주, 그 달 마지막 거래일 장 후엔 1개월도."""
    p = ["d1"]
    s = pd.Timestamp(session)
    if s.weekday() == 4:
        p.append("w1")
    if (s + pd.offsets.BDay(1)).month != s.month:
        p.append("m1")
    return p


# ---------------------------------------------------------------- 💰 수량 계산 (달러, 미장 스윙)
US_SZ = {"max_loss_usd": 40.0,   # 한 거래 최대 손실($, 수수료 포함)
         "unit_usd": 2200.0,     # 한 종목 최대 매수 금액($)
         "fee_pct": 0.25,        # 한쪽 수수료 % (한투 기본 0.25%, 이벤트 계좌면 낮춰 넣기)
         "max_stop_pct": 12.0,   # 손절이 이보다 멀면 손절가를 여기로 당김
         "min_rr_net": 1.0}


def us_plan(a: dict, cfg: dict | None = None) -> dict | None:
    """진입 = 종가, 손절 = 바로 아래 지지(SJ2·피보·박스 상단 중 가장 가까운 것) 0.5% 아래,
    목표 = 손절폭(1R) 이상 위에 있는 저항(SJ2·피보) 중 가장 가까운 것, 없으면 2R."""
    c = {**US_SZ, **(cfg or {})}
    e = a["close"]
    sups = [x for x in (a["sup"], a["fib"] and a["fib"]["pos"]["sup"] and a["fib"]["pos"]["sup"][1],
                        a["box"] and a["box"]["top"]) if x and x < e * 0.997]
    ress = [x for x in (a["res"], a["fib"] and a["fib"]["pos"]["res"] and a["fib"]["pos"]["res"][1]) if x and x > e * 1.003]
    if not sups:
        return None
    stop = max(sups) * 0.995
    stop = max(stop, e * (1 - c["max_stop_pct"] / 100))
    far = [x for x in ress if x >= e + (e - stop)]  # 손절폭(1R) 이상 떨어진 저항 중 가장 가까운 것
    tgt = min(far) if far else e + (e - stop) * 2
    fee = c["fee_pct"] / 100
    loss_ps = (e - stop) + (e + stop) * fee
    gain_ps = (tgt - e) - (e + tgt) * fee
    qty = int(min(c["max_loss_usd"] / loss_ps, c["unit_usd"] / (e * (1 + fee))))
    rr = (tgt - e) / (e - stop)
    rr_net = gain_ps / loss_ps
    warn = []
    if qty < 1:
        warn.append("1주도 못 삼(손절 너무 멂)")
    if rr_net < c["min_rr_net"]:
        warn.append(f"비용 뺀 손익비 {rr_net:.2f} < {c['min_rr_net']:.1f}")
    return {"entry": e, "stop": stop, "target": tgt, "qty": max(qty, 0), "rr": rr, "rr_net": rr_net,
            "amount": max(qty, 0) * e, "max_loss": max(qty, 0) * loss_ps, "warn": warn}


def plan_line(pl: dict | None) -> str:
    if not pl:
        return "💰 바로 아래 지지가 없어 손절 기준 없음"
    s = (f"💰 손절 ${pl['stop']:,.2f}({(pl['stop'] / pl['entry'] - 1) * 100:+.1f}%) · 목표 ${pl['target']:,.2f}"
         f"({(pl['target'] / pl['entry'] - 1) * 100:+.1f}%) · 손익비 {pl['rr']:.1f}→비용 뺀 {pl['rr_net']:.1f}"
         f" · {pl['qty']}주(${pl['amount']:,.0f}) 손절 시 -${pl['max_loss']:,.0f}")
    return s + (f"\n     ⚠ {', '.join(pl['warn'])}" if pl["warn"] else "")


# ---------------------------------------------------------------- 📒 미장 ⭐ 결과 장부 (일봉 기준)
UL = {"unit_usd": 2200.0, "fee_pct": 0.25, "max_days": 20}


def ledger_update(book: list, res: dict, cfg: dict | None = None) -> tuple[list, list]:
    """열린 기록을 오늘까지 일봉으로 판정(같은 날 손절·목표 둘 다 닿으면 손절), 오늘 ⭐는 새로 추가.
    20거래일 지나면 그날 종가로 정리. 반환: (장부, 오늘 끝난 기록)."""
    c = {**UL, **(cfg or {})}
    fee2 = c["fee_pct"] * 2
    closed = []
    for r in book:
        if r.get("status") != "open":
            continue
        d = res["data"].get(r["sym"], (None,))[0]
        if d is None:
            continue
        after = d[d.index > pd.Timestamp(r["day"])]
        if after.empty:
            continue
        for ts, bar in after.iterrows():
            if bar["low"] <= r["stop"]:
                r.update(status="손절", exit=r["stop"], exit_day=f"{ts:%Y-%m-%d}")
            elif bar["high"] >= r["target"]:
                r.update(status="익절", exit=r["target"], exit_day=f"{ts:%Y-%m-%d}")
            if r["status"] != "open":
                break
        r["days"] = int(len(after))
        r["mfe"] = round((after["high"].max() / r["entry"] - 1) * 100, 2)
        r["mae"] = round((after["low"].min() / r["entry"] - 1) * 100, 2)
        if r["status"] == "open" and r["days"] >= c["max_days"]:
            r.update(status="기간만료", exit=float(after["close"].iloc[-1]), exit_day=f"{after.index[-1]:%Y-%m-%d}")
        if r["status"] != "open":
            r["ret"] = round((r["exit"] / r["entry"] - 1) * 100 - fee2, 2)
            closed.append(r)
    day = f"{res['session']:%Y-%m-%d}"
    have = {(r["day"], r["sym"]) for r in book}
    for sym, a in res["stocks"].items():
        if not a["star"] or (day, sym) in have:
            continue
        pl = us_plan(a)
        if not pl:
            continue
        book.append({"day": day, "sym": sym, "entry": round(a["close"], 4), "stop": round(pl["stop"], 4),
                     "target": round(pl["target"], 4), "why": " · ".join(x for x in (
                         a["box"] and "박스", a.get("fib_break") and "피보돌파") if x),
                     "status": "open", "days": 0})
    return book[-2000:], closed


def ledger_summary(book: list, month: str, cfg: dict | None = None) -> list[str]:
    c = {**UL, **(cfg or {})}
    done = [r for r in book if r.get("status") not in (None, "open") and str(r.get("exit_day", "")).startswith(month)]
    opn = [r for r in book if r.get("status") == "open"]
    L = [f"📒 미장 ⭐ 장부 ({month[:4]}-{month[4:]} · 진입 = 신호일 종가, 일봉 판정, 왕복 수수료 {c['fee_pct'] * 2:.1f}% 차감)"]
    if done:
        rets = [r["ret"] for r in done]
        win = sum(1 for x in rets if x > 0)
        L.append(f"  끝난 {len(done)}건 · 승률 {win / len(done) * 100:.0f}% · 건당 {sum(rets) / len(rets):+.2f}% · "
                 f"누적 ${sum(c['unit_usd'] * x / 100 for x in rets):+,.0f} (건당 ${c['unit_usd']:,.0f})")
    else:
        L.append("  이번 달 끝난 기록 없음")
    L.append(f"  진행 중 {len(opn)}건")
    return L


# ---------------------------------------------------------------- ⏰ 장중 1시간 요약
def ny_now():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/New_York"))


def us_open(t=None) -> bool:
    """뉴욕 평일 09:30~16:00 (미국 공휴일은 시세가 안 움직이는 것으로 따로 판단)."""
    t = t or ny_now()
    return t.weekday() < 5 and (9, 30) <= (t.hour, t.minute) <= (16, 5)


def scan_lines(scan: dict | None, quotes: dict) -> list[str]:
    """22:00 미장 스캔 종목: 지금 가격이 매물대 구간 안/위/아래, 가장 가까운 피보 레벨·SJ2 까지 거리."""
    if not scan or not scan.get("picks"):
        return []
    L = ["", f"🔎 미장 스캔 종목 ({scan['day'][5:]} 기준 {len(scan['picks'])}개 · 채널선 기준)"]
    rows = []
    for pk in scan["picks"]:
        x = quotes.get(pk["symbol"])
        if not x:
            continue
        p = x["last"]
        lo, hi = pk.get("zone_lo"), pk.get("zone_hi")
        if lo and hi:
            where = "매물대 안 ✔" if lo <= p <= hi else (f"매물대 위 {(p / hi - 1) * 100:+.1f}%" if p > hi
                                                         else f"⚠ 매물대 아래 {(p / lo - 1) * 100:+.1f}%")
        else:
            where = ""
        fib = {float(k): v for k, v in (pk.get("fib") or {}).items()}
        near = min(fib.items(), key=lambda kv: abs(kv[1] - p)) if fib else None
        fib_s = f"피보 {near[0]:g}(${near[1]:,.2f})까지 {(near[1] / p - 1) * 100:+.1f}%" if near else ""
        sr = " / ".join(s_ for s_ in (pk.get("sup") and f"지지 {(pk['sup'] / p - 1) * 100:+.1f}%",
                                      pk.get("res") and f"저항 {(pk['res'] / p - 1) * 100:+.1f}%") if s_)
        if pk.get("kind") == "wait" and pk.get("entry") and p <= pk["stop"]:
            where = "✖ 대기 취소(손절가 아래로 내려감) "
        elif pk.get("kind") == "wait" and pk.get("entry"):
            where = ("🎯 대기가 도달(지정가 구간) " if p <= pk["entry"] * 1.005 else f"⏳ 대기가 ${pk['entry']:,.2f}까지 {(pk['entry'] / p - 1) * 100:+.1f}% · ")
        elif pk.get("stop") and pk.get("target"):
            if p <= pk["stop"]:
                where = "🛑 손절가 아래 " + where
            elif p >= pk["target"]:
                where = "✅ 목표 도달 " + where
            elif pk.get("half") and p >= pk["half"]:
                where = "½ 절반 익절가 도달 " + where
            sr = f"손절까지 {(pk['stop'] / p - 1) * 100:+.1f}% · 목표까지 {(pk['target'] / p - 1) * 100:+.1f}%"
        bad = where.startswith(("⚠", "🛑", "✅", "½", "🎯"))
        rows.append((bad, -x["rate"], f"{'· ' if not bad else ''}{pk['symbol']} ${p:,.2f} 오늘 {x['rate']:+.1f}% · "
                     + " · ".join(t for t in (where, fib_s, sr) if t)))
    rows.sort(key=lambda z: (not z[0], z[1]))
    return L + [z[2] for z in rows[:15]]


def live_summary(client, book: list, demo: bool = False, kst=None, scan: dict | None = None) -> str:
    from us_market import demo_quote, us_quote
    q = (lambda s, e: demo_quote(client, s, e)) if demo else (lambda s, e: us_quote(client, s, e))
    sec = sectors()
    quotes = {}
    for _, r in sec.iterrows():
        quotes[r["etf"]] = q(r["etf"], r["exch"])
    opn = [r for r in book if r.get("status") == "open"]
    for r in opn:
        if r["sym"] not in quotes:
            quotes[r["sym"]] = q(r["sym"], "NAS")
    for pk in (scan or {}).get("picks", [])[:15]:
        if pk["symbol"] not in quotes:
            quotes[pk["symbol"]] = q(pk["symbol"].replace("/", "."), pk.get("exch", "NAS"))
    t = ny_now()
    L = [f"⏰ 미국장 중간 점검 (뉴욕 {t:%H:%M} · 한국 {(kst or t):%H:%M})", ""]
    idx = [(r["sector"], quotes.get(r["etf"])) for _, r in sec.iterrows() if not r["holdings"]]
    L.append("📊 " + " · ".join(f"{n} {x['rate']:+.2f}%" for n, x in idx if x))
    rows = [(r["sector"], r["etf"], quotes.get(r["etf"])) for _, r in sec.iterrows() if r["holdings"]]
    rows = sorted([x for x in rows if x[2]], key=lambda x: -x[2]["rate"])
    if rows:
        L += ["", "🔼 " + " · ".join(f"{s}({e}) {x['rate']:+.1f}%" for s, e, x in rows[:4]),
              "🔽 " + " · ".join(f"{s}({e}) {x['rate']:+.1f}%" for s, e, x in rows[-4:][::-1])]
    if opn:
        L += ["", f"⭐ 진행 중 {len(opn)}건 (진입 = 신호일 종가)"]
        lines = []
        for r in opn:
            x = quotes.get(r["sym"])
            if not x:
                continue
            p = x["last"]
            pnl = (p / r["entry"] - 1) * 100
            flag = "🛑 손절가 아래" if p <= r["stop"] else "✅ 목표 도달" if p >= r["target"] else ""
            dist = "" if flag else (f" · 손절까지 {(r['stop'] / p - 1) * 100:+.1f}% · "
                                    f"목표까지 {(r['target'] / p - 1) * 100:+.1f}%")
            lines.append((flag != "", pnl, f"{flag + ' ' if flag else '· '}{r['sym']} ${p:,.2f} "
                          f"오늘 {x['rate']:+.1f}% · 진입 ${r['entry']:,.2f} 대비 {pnl:+.1f}%{dist}"))
        lines.sort(key=lambda z: (not z[0], -z[1]))
        L += [z[2] for z in lines[:15]]
    else:
        L += ["", "⭐ 진행 중인 종목 없음"]
    L += scan_lines(scan, quotes)
    L += ["", "※ 한투 해외 시세가 지연 시세면 15분가량 늦을 수 있음"]
    return "\n".join(L)
