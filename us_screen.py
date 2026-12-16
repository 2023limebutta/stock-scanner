"""🇺🇸 미장 매물대·눌림 스캐너 (미장 개장 전 밤 10시경 실행).

실행:  python us_screen.py                (기본: S&P500 + 나스닥 전체 + 러셀1000)
       python us_screen.py --r2000        (러셀2000 추가)
       python us_screen.py --sector "Information Technology,Industrials"   (섹터 필터, 기본 끔)
       python us_screen.py --sj pivot     (매물대 점: 기본 sj2 = 기존 SJ2 선 / pivot = 종가 고저점)
       python us_screen.py --check AAPL   (한투 해외 일봉 엔드포인트만 확인)
       python us_screen.py --demo         (키 없이 가짜 데이터로 화면만)
키: 환경변수 KIS_APP_KEY / KIS_APP_SECRET / TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
    없으면 같은 폴더 config.json(앱에서 저장한 app_key·app_secret·tg_token·tg_chat)

조건 (사용자 지정 2026-12-11)
 1 대상: S&P500 + nasdaqlisted.txt + 러셀1000(IWB) [+러셀2000(IWM)], 중복 제거, 주 1회 갱신
   공통: 주가 ≥ $5, 20일 평균 거래대금 ≥ $2,000만, ETF·우선주·워런트·유닛·권리 제외
 2 데이터: 한투 해외주식 기간별시세 HHDFS76240000 (/uapi/overseas-price/v1/quotations/dailyprice) 일봉 1년
 3 매물대: 1년치 점(SJ2 선 또는 종가 고저점 앞뒤 5일)이 현재가 ±2.5% 안에 3개 이상,
   그리고 그 개수가 '가장 많이 몰린 가격대(±2.5%)' 개수의 50% 이상
 4 추세: SMA50 > SMA200 이고 종가 > SMA200×0.97 → 상승추세: 1년 고점과 그 이전 저점의 0.5~0.786 되돌림 구간이어야 통과
   (상승추세는 매물대 + 피보 둘 다, 그 외는 매물대만)
 5 거래대금: 최근 3일 각각 ≥ 5일 평균 대금 × 0.7
 6 제외: 최근 20일 중 음봉 13개 이상
 7 제외: 최근 10일 안 큰 양봉(몸통 ≥ 평소×1.5, 평소 = 40~11일 전 평균 몸통) 다음 날 그보다 큰 음봉
        / 최근 5일 안 양봉 다음 날 그보다 큰 음봉
 8 통과: 최근 5일 안 (큰 양봉 → 더 작은 음봉) 또는 (큰 양봉 → 몸통이 줄어드는 양봉)
 9 정렬: 5일 평균 거래대금
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

APP_DIR = Path(__file__).parent
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
BAD_NAME = re.compile(r"Warrant|\bRights?\b|\bUnits?\b|Preferred|Pfd|Depositary Shares.*Series|"
                      r"\bNotes?\b|Debenture|Subordinated|Acquisition Corp|\bSPAC\b|Trust Preferred", re.I)

PLAN_CFG: dict = {}
C = {"min_price": 5.0, "min_value": 20_000_000.0, "band": 2.5, "min_pts": 3, "peak_ratio": 0.5,
     "piv": 5, "fib_lo": 0.5, "fib_hi": 0.786, "vol3": 0.7, "hold": 0.5, "max_pull": 3, "vol_big": 1.2, "bear20": 13, "big_x": 1.5,
     "top": 30}


def log(*a):
    print(datetime.now().strftime("[%H:%M:%S]"), *a, flush=True)


# ---------------------------------------------------------------- 1. 대상 종목 목록
def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=40, **kw)
    r.raise_for_status()
    return r


def sp500() -> pd.DataFrame:
    try:
        d = pd.read_csv(io.StringIO(_get(
            "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv").text))
        return pd.DataFrame({"symbol": d["Symbol"].str.replace(".", "/", regex=False), "name": d["Security"],
                             "sector": d.get("GICS Sector", ""), "src": "S&P500"})
    except Exception as e:
        log("S&P500 목록 실패", e)
        return pd.DataFrame(columns=["symbol", "name", "sector", "src"])


def nasdaq_listed() -> pd.DataFrame:
    try:
        t = _get("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt").text
        d = pd.read_csv(io.StringIO(t), sep="|", dtype=str)
        d = d[d["Symbol"].notna() & ~d["Symbol"].str.startswith("File Creation")]
        d = d[(d["ETF"] == "N") & (d["Test Issue"] == "N")]
        return pd.DataFrame({"symbol": d["Symbol"], "name": d["Security Name"], "sector": "", "src": "NASDAQ",
                             "exch": "NAS"})
    except Exception as e:
        log("나스닥 목록 실패", e)
        return pd.DataFrame(columns=["symbol", "name", "sector", "src", "exch"])


def other_listed() -> pd.DataFrame:
    """NYSE·아멕스·Arca 종목 거래소 코드와 ETF 여부 (거래소 매핑·ETF 제외용)."""
    try:
        t = _get("https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt").text
        d = pd.read_csv(io.StringIO(t), sep="|", dtype=str)
        d = d[d["ACT Symbol"].notna() & ~d["ACT Symbol"].str.startswith("File Creation")]
        ex = d["Exchange"].map({"N": "NYS", "A": "AMS", "P": "AMS", "Z": "AMS", "V": "AMS"}).fillna("NYS")
        return pd.DataFrame({"symbol": d["ACT Symbol"], "name": d["Security Name"], "etf": d["ETF"] == "Y",
                             "exch": ex})
    except Exception as e:
        log("NYSE 목록 실패", e)
        return pd.DataFrame(columns=["symbol", "name", "etf", "exch"])


def ishares(product: str, src: str) -> pd.DataFrame:
    url = (f"https://www.ishares.com/us/products/{product}/x/1467271812596.ajax"
           f"?fileType=csv&fileName={src}_holdings&dataType=fund")
    try:
        t = _get(url).text
        lines = t.splitlines()
        i = next(k for k, l in enumerate(lines) if l.startswith("Ticker"))
        d = pd.read_csv(io.StringIO("\n".join(lines[i:])), dtype=str, on_bad_lines="skip")
        d = d[d.get("Asset Class", "Equity") == "Equity"]
        return pd.DataFrame({"symbol": d["Ticker"].str.replace(".", "/", regex=False), "name": d["Name"],
                             "sector": d.get("Sector", ""), "src": src})
    except Exception as e:
        log(f"{src} 보유종목 실패", e)
        return pd.DataFrame(columns=["symbol", "name", "sector", "src"])


def universe(data_dir: Path, r2000=False, force=False) -> pd.DataFrame:
    """주 1회 갱신해서 data/us_universe.csv 에 캐시."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"us_universe{'_r2k' if r2000 else ''}.csv"
    if path.exists() and not force and (time.time() - path.stat().st_mtime) < 7 * 86400:
        return pd.read_csv(path, dtype=str).fillna("")
    parts = [sp500(), nasdaq_listed(), ishares("239707", "IWB")]
    if r2000:
        parts.append(ishares("239710", "IWM"))
    u = pd.concat(parts, ignore_index=True).fillna("")
    u = u[u["symbol"].str.fullmatch(r"[A-Z]{1,5}(/[A-Z])?")]
    u = u[~u["name"].str.contains(BAD_NAME)]
    ol = other_listed()
    etf = set(ol.loc[ol["etf"], "symbol"])
    u = u[~u["symbol"].isin(etf)]
    exmap = dict(zip(ol["symbol"], ol["exch"]))
    agg = u.groupby("symbol").agg(name=("name", "first"), sector=("sector", lambda s: next((x for x in s if x), "")),
                                  src=("src", lambda s: "+".join(sorted(set(s)))),
                                  exch=("exch", lambda s: next((x for x in s if x), ""))).reset_index()
    agg["exch"] = [e or exmap.get(s, "NYS") for s, e in zip(agg["symbol"], agg["exch"])]
    if len(agg) > 100:
        agg.to_csv(path, index=False)
    elif path.exists():
        log("목록을 거의 못 받아서 지난 목록 사용")
        return pd.read_csv(path, dtype=str).fillna("")
    return agg


# ---------------------------------------------------------------- 2. 데이터
def bars(client, sym, exch, n=260, demo=False) -> pd.DataFrame:
    from us_data import demo_bars, us_bars
    s = sym.replace("/", ".")
    return demo_bars(s, "0", n) if demo else us_bars(client, s, exch, "0", n)


def complete_only(d: pd.DataFrame) -> pd.DataFrame:
    """아직 안 끝난 오늘(뉴욕 날짜) 봉은 뺌. 장 시작 전·장중에 한투가 거래량 거의 0인 오늘 봉을 주면
    '최근 3일 대금 감소'로 전부 탈락함 (2026-12-11 23시 실행에서 1,079/1,113 탈락 원인)."""
    if d is None or not len(d):
        return d
    from zoneinfo import ZoneInfo
    ny = datetime.now(ZoneInfo("America/New_York"))
    last = d.index[-1]
    if last.date() >= ny.date() and (ny.hour, ny.minute) < (16, 10):
        d = d.iloc[:-1]
    return d[d["volume"] > 0]


def kst_now():
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Asia/Seoul"))


def value_of(d: pd.DataFrame) -> pd.Series:
    """거래대금($) = 종가 × 거래량. (한투 tamt 는 단위가 확실치 않아 쓰지 않음)"""
    return d["close"] * d["volume"]


# ---------------------------------------------------------------- 3~8. 조건
def zone_points(d: pd.DataFrame, how: str) -> list[float]:
    if how == "pivot":
        c = d["close"].to_numpy(float)
        k = C["piv"]
        pts = []
        for i in range(k, len(c) - k):
            w = c[i - k:i + k + 1]
            if c[i] == w.max() or c[i] == w.min():
                pts.append(float(c[i]))
        return pts
    import sj2
    return [lv for lv, _ in sj2.find_sj(d, {"sj_abs": 0.03})]


def zone_check(pts: list[float], price: float) -> dict:
    b = C["band"] / 100
    if not pts:
        return {"ok": False, "n": 0, "peak": 0, "lo": None, "hi": None}
    a = np.array(pts)
    n = int(((a >= price * (1 - b)) & (a <= price * (1 + b))).sum())
    peak = max(int(((a >= p * (1 - b)) & (a <= p * (1 + b))).sum()) for p in a)
    near = a[(a >= price * (1 - b)) & (a <= price * (1 + b))]
    return {"ok": n >= C["min_pts"] and n >= C["peak_ratio"] * peak, "n": n, "peak": peak,
            "lo": float(near.min()) if n else None, "hi": float(near.max()) if n else None}


def trend_fib(d: pd.DataFrame) -> dict:
    c = d["close"]
    s50, s200 = c.rolling(50).mean().iloc[-1], c.rolling(200).mean().iloc[-1]
    up = bool(s50 > s200 and c.iloc[-1] > s200 * 0.97) if not np.isnan(s200) else False
    hi_i = int(d["high"].values.argmax())
    hi = float(d["high"].iloc[hi_i])
    if hi_i < 5:  # 1년 고점이 맨 앞(1년 전) → 그 이전 저점이 없어 피보를 못 그림
        return {"up": up, "s50": s50, "s200": s200, "hi": hi, "lo": None, "hi_date": d.index[hi_i], "levels": {},
                "retr": float("nan"), "fib_ok": False}
    lo = float(d["low"].iloc[: hi_i + 1].min())
    rng = hi - lo
    lv = {r: hi - r * rng for r in (0.236, 0.382, 0.5, 0.618, 0.786)}
    p = float(c.iloc[-1])
    retr = (hi - p) / rng if rng > 0 else 0
    return {"up": up, "s50": s50, "s200": s200, "hi": hi, "lo": lo, "hi_date": d.index[hi_i], "levels": lv,
            "retr": retr, "fib_ok": C["fib_lo"] <= retr <= C["fib_hi"]}


def candles(d: pd.DataFrame) -> dict:
    o, c = d["open"].to_numpy(float), d["close"].to_numpy(float)
    body = np.abs(c - o)
    bull, bear = c > o, c < o
    n = len(d)
    normal = body[max(0, n - 40):n - 10].mean() if n >= 41 else body[:-10].mean()
    big = bull & (body >= C["big_x"] * normal)
    why_out, why_in = [], []
    if bear[-20:].sum() >= C["bear20"]:
        why_out.append(f"20일 중 음봉 {int(bear[-20:].sum())}개")
    for i in range(n - 10, n - 1):              # 최근 10일 큰 양봉 → 다음 날 더 큰 음봉
        if big[i] and bear[i + 1] and body[i + 1] > body[i]:
            why_out.append(f"{d.index[i]:%m/%d} 큰 양봉 뒤 더 큰 음봉")
            break
    for i in range(n - 5, n - 1):               # 최근 5일 양봉 → 다음 날 더 큰 음봉
        if bull[i] and bear[i + 1] and body[i + 1] > body[i]:
            why_out.append(f"{d.index[i]:%m/%d} 양봉 뒤 더 큰 음봉")
            break
    # 통과 패턴 (2026-12-15 보강): 큰 양봉 → 작은 음봉 / 몸통 줄어드는 양봉
    #  + 버팀: 이후 종가가 모두 큰 양봉 몸통의 hold(50%) 위
    #  + 기간: 이후 음봉 max_pull(3)개 이하
    #  + 거래량: 이후 음봉 날 거래량 < 큰 양봉 날 거래량
    #  + 돈: 큰 양봉 날 대금 ≥ 20일 평균 대금 × vol_big(1.2)  (← 기존 '최근 3일 대금' 대신)
    vol = d["volume"].to_numpy(float)
    val = c * vol
    fail = []
    for i in range(n - 5, n - 1):
        if not big[i]:
            continue
        tag = ""
        if bear[i + 1] and body[i + 1] < body[i]:
            tag = "큰 양봉 → 작은 음봉"
        else:
            j, prev, ok = i + 1, body[i], False
            while j < n and bull[j] and body[j] < prev:
                ok, prev, j = True, body[j], j + 1
            if ok:
                tag = f"큰 양봉 → 몸통 줄어드는 양봉 {j - i - 1}개"
        if not tag:
            continue
        after = slice(i + 1, n)
        mid = o[i] + body[i] * C["hold"]
        nb = int(bear[after].sum())
        avg20 = val[max(0, i - 20):i].mean() if i >= 5 else val[:i + 1].mean()
        if (c[after] < mid).any():
            fail.append(f"{d.index[i]:%m/%d} 큰 양봉 절반 이탈")
        elif nb > C["max_pull"]:
            fail.append(f"{d.index[i]:%m/%d} 큰 양봉 뒤 음봉 {nb}개")
        elif (vol[after][bear[after]] >= vol[i]).any():
            fail.append(f"{d.index[i]:%m/%d} 눌림 거래량 ≥ 큰 양봉")
        elif val[i] < avg20 * C["vol_big"]:
            fail.append(f"{d.index[i]:%m/%d} 큰 양봉 날 대금 약함")
        else:
            why_in.append(f"{d.index[i]:%m/%d} {tag}" + (f" · 이후 음봉 {nb}개" if nb else ""))
            break
    if not why_in and fail:
        why_out.append(fail[-1])
    return {"out": why_out, "in": why_in, "normal": normal}


def screen_one(d: pd.DataFrame, how: str) -> dict | None:
    if d is None or len(d) < 210:
        return {"reason": "데이터 1년 미만"}
    c = d["close"]
    val = value_of(d)
    p = float(c.iloc[-1])
    if p < C["min_price"]:
        return {"reason": "주가 < $5"}
    if val.tail(20).mean() < C["min_value"]:
        return {"reason": "20일 대금 < $2,000만"}
    v5 = val.tail(5).mean()
    cd = candles(d)
    if cd["out"]:
        return {"reason": cd["out"][0]}
    if not cd["in"]:
        return {"reason": "통과 캔들 패턴 없음"}
    z = zone_check(zone_points(d.tail(252), how), p)
    if not z["ok"]:
        return {"reason": f"매물대 점 {z['n']}개 (최다 {z['peak']})"}
    tf = trend_fib(d.tail(252))
    if tf["up"] and not tf["fib_ok"]:
        return {"reason": f"상승추세인데 되돌림 {tf['retr']:.2f} (0.5~0.786 밖)"}
    import sj2
    try:
        lv = sj2.levels_for(d, None, {"sj_abs": 0.03, "touch_pct": 0.5, "min_box": 10.0})
        sup, res = (lv["sup"] or (None,))[0], (lv["res"] or (None,))[0]
    except Exception:
        sup = res = None
    return {"ok": True, "close": p, "chg": (p / c.iloc[-2] - 1) * 100, "v5": v5, "zone": z, "tf": tf,
            "pattern": cd["in"][0], "sup": sup, "res": res}


# ---------------------------------------------------------------- 매매 계획
PLAN = {"max_loss_usd": 40.0, "unit_usd": 2200.0, "fee_pct": 0.25, "max_stop_pct": 8.0,
        "gap_chase": 3.0, "hold_days": 10}


def plan(r: dict, cfg: dict | None = None) -> dict:
    """진입 = 전일 종가(매물대 안), 추가 = 매물대 하단 / 손절 = 매물대 하단(또는 바로 아래 SJ2 지지) −1%
    목표 = 손절폭(1R) 이상 위의 가장 가까운 저항(SJ2 저항·피보 0.382/0.236·1년 고점), 없으면 2R."""
    c = {**PLAN, **(cfg or {})}
    e = r["close"]
    z_lo = r["zone"]["lo"] or e
    base = z_lo
    if r["sup"] and z_lo * 0.97 <= r["sup"] < z_lo:
        base = r["sup"]
    stop = min(base, e) * 0.99
    stop = max(stop, e * (1 - c["max_stop_pct"] / 100))
    risk = e - stop
    tf = r["tf"]
    cands = [x for x in ([r["res"]] + [tf["levels"].get(k) for k in (0.5, 0.382, 0.236)] + [tf["hi"]]) if x]
    far = sorted(x for x in cands if x >= e + risk)
    tgt = far[0] if far else e + 2 * risk
    fee = c["fee_pct"] / 100
    loss_ps = risk + (e + stop) * fee
    gain_ps = (tgt - e) - (e + tgt) * fee
    qty = int(max(0, min(c["max_loss_usd"] / loss_ps, c["unit_usd"] / (e * (1 + fee))))) if loss_ps > 0 else 0
    return {"entry": e, "add": z_lo if z_lo < e * 0.995 else None, "stop": stop, "target": tgt,
            "half": e + (tgt - e) / 2, "rr": (tgt - e) / risk if risk > 0 else 0,
            "rr_net": gain_ps / loss_ps if loss_ps > 0 else 0, "qty": qty, "amount": qty * e,
            "max_loss": qty * loss_ps, "zone_hi": r["zone"]["hi"] or e, "cfg": c}


def plan_text(pl: dict) -> list[str]:
    c = pl["cfg"]
    e = pl["entry"]
    pct = lambda x: (x / e - 1) * 100
    L = [f"   🎯 진입 ${e:,.2f}" + (f" · 추가 ${pl['add']:,.2f}(매물대 하단)" if pl["add"] else "")
         + f" · 손절 ${pl['stop']:,.2f}({pct(pl['stop']):+.1f}%) · 목표 ${pl['target']:,.2f}({pct(pl['target']):+.1f}%)",
         f"   💰 손익비 {pl['rr']:.1f} → 비용 뺀 {pl['rr_net']:.1f} · {pl['qty']}주(${pl['amount']:,.0f}) · 손절 시 −${pl['max_loss']:,.0f}"
         + (" · ⚠ 손익비 1 미만" if pl["rr_net"] < 1 else ""),
         f"   ⏱ 들어갈 때: 오늘 밤 시가가 ${pl['zone_hi'] * (1 + c['gap_chase'] / 100):,.2f}(매물대 상단 +{c['gap_chase']:.0f}%) 이하일 때만, "
         f"시가 아래로 눌리면 추가가까지 나눠 매수 · 시가가 손절가 아래면 패스",
         f"   ⏱ 나올 때: ${pl['half']:,.2f}에서 절반 익절 → 나머지 손절을 진입가로 올림 · 목표 도달 시 전량 · "
         f"종가가 손절가 아래면 다음 시가 매도 · {c['hold_days']}거래일 지나면 정리"]
    return L


# ---------------------------------------------------------------- 출력
def text(rows, n_univ, n_data, how, session) -> str:
    """종목당 5줄로 압축 (2026-12-15). 매수·매도 규칙은 종목마다 같아서 맨 아래 한 번만."""
    L = [f"🇺🇸 미장 스캔 · {session:%m/%d} 마감", f"{n_univ:,}종목 중 통과 {len(rows)} · 대금 순", ""]
    if not rows:
        return "\n".join(L + ["통과 종목 없음"])
    pc = {**PLAN, **PLAN_CFG}
    import card as K
    for i, (sym, name, sec, r) in enumerate(rows[:C["top"]], 1):
        tf, z = r["tf"], r["zone"]
        pl = r["plan"] = plan(r, PLAN_CFG)
        e = pl["entry"]
        chase = pl["zone_hi"] * (1 + pc["gap_chase"] / 100)
        lo = pl["add"] or e
        buy = f"오늘 밤 ${lo:,.2f}~{chase:,.2f} 사이 (나눠서) · 시가가 {chase:,.2f} 넘으면 패스"
        money = f"{pl['qty']}주 · 손절 시 −${pl['max_loss']:,.0f} · 손익비 {pl['rr_net']:.1f}" + (" ⚠1 미만" if pl["rr_net"] < 1 else "")
        fib = ""
        if tf["levels"] and tf["retr"] <= 1:
            k = min(tf["levels"], key=lambda x: abs(tf["levels"][x] - e))
            fib = f" · 피보 {k}"
        L += K.card(f"{i}. {sym} ${e:,.2f} ({r['chg']:+.1f}%)" + (" 📈" if tf["up"] else ""), buy, pl["stop"], pl["target"], e, True,
                    money=money, tgt_note=f"${pl['half']:,.2f}에서 절반", why=f"{r['pattern']} · 매물대 {z['lo']:,.2f}~{z['hi']:,.2f}{fib}")
        L.append("")
    L += ["📋 공통 규칙",
          "· 절반 익절 후 남은 물량 손절 = 진입가",
          "· 손절은 종가 기준 → 다음 시가 매도",
          f"· {pc['hold_days']}거래일 지나면 정리 · 📈 = 상승추세",
          "※ 규칙 기반 · 투자 권유 아님"]
    return "\n".join(L)


def load_keys():
    cfg = {}
    p = APP_DIR / "config.json"
    if p.exists():
        try:
            cfg = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return (os.environ.get("KIS_APP_KEY") or cfg.get("app_key", ""), os.environ.get("KIS_APP_SECRET") or cfg.get("app_secret", ""),
            os.environ.get("TELEGRAM_BOT_TOKEN") or cfg.get("tg_token", ""), os.environ.get("TELEGRAM_CHAT_ID") or cfg.get("tg_chat", ""))


def run(r2000=False, sectors=None, how="sj2", demo=False, send=True, refresh=False, client=None):
    ak, sk, tok, chat = load_keys()
    data_dir = APP_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    if client is None and not demo:
        from kis_client import KISClient
        client = KISClient(ak, sk, "real", data_dir)
    if demo:
        u = pd.read_csv(APP_DIR / "us_sectors.csv", dtype=str).fillna("")
        syms = sorted({h for hs in u["holdings"].str.split() for h in hs})
        u = pd.DataFrame({"symbol": syms, "name": syms, "sector": "", "src": "demo", "exch": "NAS"})
    else:
        u = universe(data_dir, r2000, refresh)
    if sectors:
        keep = [s.strip().lower() for s in sectors.split(",") if s.strip()]
        u = u[u["sector"].str.lower().isin(keep)]
    log(f"대상 {len(u):,}종목")
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()

    def one(r):
        try:
            d0 = bars(client, r.symbol, r.exch, 100, demo)       # 먼저 100일로 주가·대금 1차 거름
            d0 = complete_only(d0)
            if d0 is None or len(d0) < 25 or d0["close"].iloc[-1] < C["min_price"] \
                    or value_of(d0).tail(20).mean() < C["min_value"]:
                return r, None
            return r, complete_only(bars(client, r.symbol, r.exch, 260, demo))
        except Exception:
            return r, None

    rows, n_data, session, reasons = [], 0, None, {}
    with ThreadPoolExecutor(6) as ex:
        for k, (r, d) in enumerate(ex.map(one, u.itertuples()), 1):
            if k % 500 == 0:
                log(f"시세 {k:,}/{len(u):,} · {time.time() - t0:.0f}초")
            if d is None or not len(d):
                continue
            n_data += 1
            session = max(session, d.index[-1]) if session is not None else d.index[-1]
            res = screen_one(d, how)
            if res and res.get("ok"):
                rows.append((r.symbol, r.name, r.sector, res))
            elif res:
                key = re.sub(r"^\d\d/\d\d ", "", re.sub(r"[\d.]+", "N", res["reason"]))
                reasons[key] = reasons.get(key, 0) + 1
    rows.sort(key=lambda x: -x[3]["v5"])
    log(f"통과 {len(rows)} · 탈락 사유 상위 {sorted(reasons.items(), key=lambda x: -x[1])[:6]}")
    txt = text(rows, len(u), n_data, how, session or pd.Timestamp.today())
    top_r = sorted(reasons.items(), key=lambda x: -x[1])[:7]
    if top_r:
        txt += "\n\n🔍 탈락 사유 (종목 수): " + " · ".join(f"{k} {v}" for k, v in top_r)
    if n_data == 0:
        txt += "\n⚠ 시세를 한 종목도 못 받음 — 한투 해외주식 시세 권한/키 확인 필요"
    out = data_dir / f"us_screen_{date.today():%Y%m%d}.csv"
    pd.DataFrame([{"symbol": s, "name": n, "sector": sec, "close": r["close"], "chg": r["chg"], "v5_usd": r["v5"],
                   "trend_up": r["tf"]["up"], "retr": r["tf"]["retr"], "zone_lo": r["zone"]["lo"], "zone_hi": r["zone"]["hi"],
                   "zone_n": r["zone"]["n"], "sj2_sup": r["sup"], "sj2_res": r["res"], "pattern": r["pattern"],
                   **({f"plan_{k}": r["plan"][k] for k in ("entry", "add", "stop", "target", "half", "rr", "rr_net", "qty")}
                      if r.get("plan") else {}),
                   **{f"fib_{k}": v for k, v in r["tf"]["levels"].items()}} for s, n, sec, r in rows]).to_csv(out, index=False, encoding="utf-8-sig")
    # 장중 1시간 점검(us_live)이 읽을 오늘 스캔 종목
    picks = [{"symbol": sym, "name": str(nm), "exch": next((x.exch for x in u.itertuples() if x.symbol == sym), "NAS"),
              "close": r["close"], "zone_lo": r["zone"]["lo"], "zone_hi": r["zone"]["hi"],
              "sup": r["sup"], "res": r["res"], "fib": {str(k): v for k, v in r["tf"]["levels"].items()},
              **({k: r["plan"][k] for k in ("entry", "stop", "target", "half")} if r.get("plan") else {})}
             for sym, nm, sec, r in rows[:C["top"]]]
    (data_dir / "us_screen_picks.json").write_text(json.dumps(
        {"day": f"{(session or pd.Timestamp.today()):%Y-%m-%d}", "picks": picks}, ensure_ascii=False), encoding="utf-8")
    print(txt)
    log(f"CSV 저장: {out}")
    if send and tok and chat:
        import telegram
        telegram.send(tok, chat, txt)
        try:
            telegram.send_file(tok, chat, out.name, out.read_bytes(), f"미장 스캔 {len(rows)}종목")
        except Exception:
            pass
    return rows, txt


def check(sym):
    ak, sk, _, _ = load_keys()
    from kis_client import KISClient
    from us_data import us_bars
    c = KISClient(ak, sk, "real", APP_DIR / "data")
    d = us_bars(c, sym, "NAS", "0", 260)
    print(f"[한투 HHDFS76240000 dailyprice] {sym}: {len(d)}일", "OK" if len(d) >= 200 else "부족/실패")
    print(d.tail(5))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--r2000", action="store_true")
    ap.add_argument("--sector", default="")
    ap.add_argument("--sj", default="sj2", choices=["sj2", "pivot"])
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="종목 목록 지금 다시 받기")
    ap.add_argument("--check", default="")
    a = ap.parse_args()
    if a.check:
        check(a.check)
        sys.exit()
    run(a.r2000, a.sector, a.sj, a.demo, not a.no_send, a.refresh)
