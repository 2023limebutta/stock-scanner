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
MARKET: dict = {}
import guard as G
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


def label(reason: str) -> str:
    """탈락 사유를 사람이 읽는 말로 (N/N 같은 표시 제거)."""
    r = re.sub(r"^\d\d/\d\d ", "", reason)
    if r.startswith("20일 중 음봉"):
        return f"20일 중 음봉 {C['bear20']}개 이상"
    if r.startswith("매물대 점"):
        return "현재가 근처 매물대 부족"
    if r.startswith("큰 양봉 뒤 음봉"):
        return "큰 양봉 뒤 음봉 너무 많음"
    if "데이터" in r:
        return "데이터 1년 미만"
    return re.sub(r" · 이후.*", "", r)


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
    # 캔들·매물대에서 떨어져도 ⏳ 대기(지정가) 후보로는 남김 (2026-12-17)
    pool = {"close": p, "chg": (p / c.iloc[-2] - 1) * 100, "v5": v5, "hi5": float(d["high"].tail(5).max()),
            "ma200": float(c.rolling(200).mean().iloc[-1]), "zone": {"lo": None, "hi": None, "n": 0},
            "sup": None, "res": None}
    cd = candles(d)
    if cd["out"]:
        return {"reason": cd["out"][0], "pool": pool}
    if not cd["in"]:
        return {"reason": "통과 캔들 패턴 없음", "pool": pool}
    z = zone_check(zone_points(d.tail(252), how), p)
    if not z["ok"]:
        return {"reason": f"매물대 점 {z['n']}개 (최다 {z['peak']})", "pool": pool}
    tf = trend_fib(d.tail(252))      # (참고용) 단순 되돌림 — 2026-12-16부터 통과 판정엔 안 씀. 마스 채널·SJ2 채널로 판정
    import sj2
    try:
        lv = sj2.levels_for(d, None, {"sj_abs": 0.03, "touch_pct": 0.5, "min_box": 10.0})
        sup, res = (lv["sup"] or (None,))[0], (lv["res"] or (None,))[0]
    except Exception:
        sup = res = None
    return {"ok": True, "close": p, "chg": (p / c.iloc[-2] - 1) * 100, "v5": v5, "zone": z, "tf": tf,
            "hi5": float(d["high"].tail(5).max()),
            "pattern": cd["in"][0], "sup": sup, "res": res}


# ---------------------------------------------------------------- 채널 판정 (2026-12-16 사용자 규칙)
# · 마스 피보 상승 채널(완성 세트 + 종가가 0선 위) → 마스 채널선만 씀
# · 그 외(횡보·상승 채널 이탈) → SJ2 기준선 채널의 실선(기준선·±k)만 씀. 중앙 점선 닿은 건 제외
LV = {"touch_lo": -1.0, "touch_hi": 3.0, "wait_hi": 10.0, "stop_below": 2.0, "rr_min": 1.5, "tgt_cap": 15.0}
US_SJ = {"sj_abs": 0.03, "touch_pct": 0.5, "min_box": 10.0}


def regime(daily, weekly, monthly, sj_p: dict | None = None) -> dict:
    """국장도 같이 씀 (sj_p = SJ2 설정: 미장 US_SJ / 국장 기본값)."""
    import fib
    import sj2
    c = float(daily["close"].iloc[-1])
    mas = mset = None
    try:
        fa = fib.analyze(daily, anchor=fib.anchor_from(monthly, weekly, daily)) if monthly is not None and len(monthly) >= 24 \
            else fib.analyze(weekly)
        mas = fa.get("channel")
        mset = fa.get("last")
    except Exception:
        mas, mset = None, None
    # 마스 채널선은 정의상(변곡 < 첫고점) 늘 오른쪽 아래로 기울어 있음 → 기울기로 판정하면 안 됨 (2026-12-16 AVGO로 확인)
    # 상승채널 = 완성 세트(꼭지 있음)가 있고 종가가 0선(첫고점선) 위. 0선 아래로 내려가면 '깨짐' → SJ2
    if mas and c >= mas["levels"].get(0, float("inf")):
        solid = [(f"마스 {k}선", v) for k, v in mas["levels"].items()]
        return {"mode": "마스 상승채널", "solid": sorted(solid, key=lambda x: x[1]), "mid": [], "mas": mas, "bl": None,
                "mset": mset}
    bl = sj2.baselines(weekly if weekly is not None and len(weekly) >= 20 else sj2.to_weekly(daily), c,
                       US_SJ if sj_p is None else sj_p)
    if not bl["channel"]:
        return {"mode": "없음", "solid": [], "mid": [], "mas": mas, "bl": bl, "mset": mset}
    nm = lambda n: "SJ2 기준선" if n == "기준선" else f"SJ2 {n}선"
    solid = [(nm(n), v) for n, v in bl["channel"] if "중앙" not in n]
    mid = [(f"SJ2 {n}", v) for n, v in bl["channel"] if "중앙" in n]
    why = "마스 0선 아래(채널 이탈)" if mas else "마스 세트 없음"
    return {"mode": f"SJ2 ({why})", "solid": solid, "mid": mid, "mas": mas, "bl": bl, "mset": mset}


def locate(c: float, rg: dict, hi5: float | None = None) -> dict:
    """지지 실선 대비 위치 → now(실선 −1~+3%) / wait(+3~10%, 지정가) / mid(중앙 점선 붙음) / far.
    hi5 = 최근 5일 고가. 바로 위 선을 찍고 그 아래로 밀려 있으면(저항 맞고 하락 중) 지금 매수 대신 아래 선 대기."""
    sol = rg["solid"]
    above_l = [x for x in sol if x[1] > c]
    rej = None
    if hi5 and above_l:
        r0 = min(above_l, key=lambda x: x[1])
        if hi5 >= r0[1] * 0.995:
            rej = r0           # 최근 5일 안에 바로 위 선을 찍고 그 아래로 밀림 = 저항 맞고 하락 중
    below = [x for x in sol if x[1] <= c * (1 - LV["touch_lo"] / 100) and x != rej]
    if not below:
        return {"st": "far", "why": "아래 지지 실선 없음"}
    line = max(below, key=lambda x: x[1])
    d = (c / line[1] - 1) * 100
    near_mid = [m for m in rg["mid"] if abs(c / m[1] - 1) * 100 <= 1.5]
    if LV["touch_lo"] <= d <= LV["touch_hi"]:
        st = "now"
    elif rej and d <= LV["wait_hi"] * 1.5:
        st = "wait"            # 저항 맞고 하락 중 → 아래 지지선까지 기다림
    elif near_mid:
        return {"st": "mid", "why": f"{near_mid[0][0]} {near_mid[0][1]:,.2f}에 붙음 (중앙 점선 제외)", "line": line}
    elif d <= LV["wait_hi"]:
        st = "wait"
    else:
        return {"st": "far", "why": f"지지 실선에서 +{d:.0f}%", "line": line}
    e = c if st == "now" else line[1]
    ups = sorted([x for x in sol + rg["mid"] if x[1] > e * 1.005], key=lambda x: x[1])
    return {"st": st, "line": line, "dist": d, "entry": e, "res1": ups[0] if ups else None,
            "res2": ups[1] if len(ups) > 1 else None, "rej": rej}


PLAN = {"max_loss_usd": 40.0, "unit_usd": 2200.0, "fee_pct": 0.25, "max_stop_pct": 8.0,
        "gap_chase": 3.0, "hold_days": 10}


def plan(r: dict, cfg: dict | None = None) -> dict:
    """진입 = 지금가(now) 또는 지지 실선 지정가(wait) / 손절 = 지지 실선 −2% (최대 −8%)
    목표 = 바로 위 선(실선·점선), 최대 +15% / 2차 = 그다음 선."""
    c = {**PLAN, **(cfg or {})}
    ps = r["pos"]
    e, line = ps["entry"], ps["line"][1]
    stop = max(line * (1 - LV["stop_below"] / 100), e * (1 - c["max_stop_pct"] / 100))
    risk = e - stop
    cap = e * (1 + LV["tgt_cap"] / 100)
    tgt = min(ps["res1"][1], cap) if ps["res1"] else min(e + 2 * risk, cap)
    t2 = ps["res2"][1] if ps["res2"] and tgt < ps["res2"][1] <= cap else None
    fee = c["fee_pct"] / 100
    loss_ps = risk + (e + stop) * fee
    gain_ps = (tgt - e) - (e + tgt) * fee
    qty = int(max(0, min(c["max_loss_usd"] / loss_ps, c["unit_usd"] / (e * (1 + fee))))) if loss_ps > 0 else 0
    return {"entry": e, "add": line if ps["st"] == "now" and line < e * 0.995 else None, "stop": stop, "target": tgt,
            "target2": t2, "half": e + (tgt - e) / 2, "rr": (tgt - e) / risk if risk > 0 else 0,
            "rr_net": gain_ps / loss_ps if loss_ps > 0 else 0, "qty": qty, "amount": qty * e,
            "max_loss": qty * loss_ps, "zone_hi": r["zone"]["hi"] or e, "cfg": c}


def text(rows, n_univ, n_data, how, session) -> str:
    """🟢 지금 매수(지지 실선 −1~+3%) / ⏳ 대기(실선까지 눌리면 지정가). 종목당 같은 카드 모양."""
    import card as K
    pc = {**PLAN, **PLAN_CFG}
    now_ = [x for x in rows if x[3]["pos"]["st"] == "now"]
    wait = [x for x in rows if x[3]["pos"]["st"] == "wait"]
    L = [f"🇺🇸 미장 스캔 · {session:%m/%d} 마감",
         f"{n_univ:,}종목 → 🟢 지금 {len(now_)} · ⏳ 대기 {len(wait)}"]
    L += [x for x in (MARKET.get("txt"), MARKET.get("streak")) if x] + [""]
    if not now_ and not wait:
        return "\n".join(L + ["오늘은 채널선에 닿은 종목 없음"])

    def one(i, sym, r, kind):
        pl, ps, tf = r["plan"], r["pos"], r["tf"]
        e = pl["entry"]
        ln = ps["line"]
        if kind == "now":
            chase = e * (1 + pc["gap_chase"] / 100)
            buy = f"오늘 밤 ${e:,.2f} 근처 · 시가 ${chase:,.2f} 넘으면 패스"
            head = f"{i}. {sym} ${e:,.2f} ({r['chg']:+.1f}%)"
        else:
            buy = f"${e:,.2f} 지정가 ({ln[0]}) · 지금 ${r['close']:,.2f}, {ps['dist']:.1f}% 위"
            head = f"{i}. {sym} 지금 ${r['close']:,.2f} → ${e:,.2f}까지 대기" + (
                f" (↓ {ps['rej'][0]} {ps['rej'][1]:,.2f} 저항 맞고 하락 중)" if ps.get("rej") else "")
        money = f"{pl['qty']}주 · 손절 시 −${pl['max_loss']:,.0f} · 손익비 {pl['rr_net']:.1f}"
        capped = ps["res1"] is None or pl["target"] < ps["res1"][1] - 1e-9
        tn = (f"+{LV['tgt_cap']:g}% 상한" if capped else ps["res1"][0]) + (f" · 2차 ${pl['target2']:,.2f}" if pl["target2"] else "")
        return K.card(head + (" 🏆주도" if r.get("leader") else "") + (" 📈" if tf["up"] else ""), buy, pl["stop"], pl["target"], e, True, money=money,
                      stop_note=f"{ln[0]} −{LV['stop_below']:g}%", tgt_note=tn,
                      why=f"{r['regime']} · {ln[0]} {ln[1]:,.2f} · {r['pattern']}")

    if now_:
        L += ["🟢 지금 매수 (지지 실선 −1~+3%)", ""]
        for i, (sym, name, sec, r) in enumerate(now_[:C["top"]], 1):
            L += one(i, sym, r, "now") + [""]
    if wait:
        L += [f"⏳ 대기 — 실선까지 눌리면 지정가 (대금 상위 {min(len(wait), C.get('wait_show', 8))}개" +
              (f" · 전체 {len(wait)}개는 CSV" if len(wait) > C.get("wait_show", 8) else "") + ")", ""]
        for i, (sym, name, sec, r) in enumerate(wait[:C.get("wait_show", 8)], 1):
            L += one(i, sym, r, "wait") + [""]
    L += ["📋 공통 규칙",
          "· 손절은 종가 기준 → 다음 시가 매도",
          "· 목표 절반 지점에서 절반 익절 → 남은 물량 손절 = 진입가",
          f"· {G.EXIT_RULE}",
          "· 200일선 아래 종목은 안 삼 · 🏆 = 1·3·6개월 상승률 상위 2% · 📈 = 상승추세",
          "· 마스 상승채널이면 마스 선, 아니면 SJ2 실선만 씀 (중앙 점선 제외)",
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

    rows, n_data, session, reasons, rets, pool = [], 0, None, {}, {}, []
    with ThreadPoolExecutor(6) as ex:
        for k, (r, d) in enumerate(ex.map(one, u.itertuples()), 1):
            if k % 500 == 0:
                log(f"시세 {k:,}/{len(u):,} · {time.time() - t0:.0f}초")
            if d is None or not len(d):
                continue
            n_data += 1
            session = max(session, d.index[-1]) if session is not None else d.index[-1]
            if len(d) >= 22:
                rets[r.symbol] = G.returns(d)
            res = screen_one(d, how)
            if res and res.get("ok"):
                res["ma200"] = float(d["close"].rolling(200).mean().iloc[-1]) if len(d) >= 200 else None
                rows.append((r.symbol, r.name, r.sector, res))
            elif res:
                key = label(res["reason"])
                reasons[key] = reasons.get(key, 0) + 1
                if res.get("pool"):
                    pool.append((r.symbol, r.name, r.sector, res["pool"], d))
    rows.sort(key=lambda x: -x[3]["v5"])
    log(f"캔들·매물대 통과 {len(rows)} → 채널 판정 (주봉·월봉 받는 중)")
    exch_of = {x.symbol: x.exch for x in u.itertuples()}

    def chan(row):
        sym, name, sec, r = row
        try:
            from us_data import get_bars
            s_ = sym.replace("/", ".")
            dl = complete_only(get_bars(client, s_, exch_of.get(sym, "NAS"), "0", 400, demo))
            wk = get_bars(client, s_, exch_of.get(sym, "NAS"), "1", 520, demo)
            mo = get_bars(client, s_, exch_of.get(sym, "NAS"), "2", 200, demo)
            rg = regime(dl if len(dl) >= len(wk) // 5 else bars(client, sym, exch_of.get(sym, "NAS"), 260, demo), wk, mo)
            return row, rg
        except Exception as e:
            log("채널 계산 실패", sym, e)
            return row, None

    # 『시장의 마법사들』 원칙: 시장 필터 · 주도주 · 200일선 · 연속 손실 (guard.py)
    lead = G.leaders(rets)
    try:
        mk = G.market_mode(complete_only(bars(client, "QQQ", "NAS", 60, demo)), "나스닥(QQQ)")
    except Exception as e:
        log("시장 필터 실패", e)
        mk = {"bear": False, "txt": ""}
    book = []
    try:
        import json
        bp = data_dir / "us_ledger.json"
        book = json.loads(bp.read_text(encoding="utf-8")) if bp.exists() else []
    except Exception:
        pass
    sk_ = G.streak([b.get("status") for b in book if b.get("status") not in (None, "open")])
    if sk_["mult"] < 1:
        PLAN_CFG["max_loss_usd"] = PLAN_CFG.get("max_loss_usd", PLAN["max_loss_usd"]) * sk_["mult"]
    MARKET.update(mk, streak=sk_["txt"])
    kept = []
    with ThreadPoolExecutor(4) as ex:
        for (sym, name, sec, r), rg in ex.map(chan, rows):
            if not rg or not rg["solid"]:
                reasons["채널 계산 불가"] = reasons.get("채널 계산 불가", 0) + 1
                continue
            ps = locate(r["close"], rg, r.get("hi5"))
            r.update(pos=ps, regime=rg["mode"].split(" (")[0], regime_full=rg["mode"], leader=sym in lead)
            m2 = r.get("ma200")
            if ps["st"] in ("now", "wait") and m2 and (r["close"] < m2 or ps["entry"] < m2):
                reasons["200일선 아래"] = reasons.get("200일선 아래", 0) + 1
                continue
            if ps["st"] == "now" and mk["bear"]:
                reasons["하락장 모드(지금 매수 보류)"] = reasons.get("하락장 모드(지금 매수 보류)", 0) + 1
                continue
            if ps["st"] not in ("now", "wait"):
                key = "중앙 점선에 붙음" if ps["st"] == "mid" else "지지 실선에서 멂(+10%↑)" if "+" in ps["why"] else ps["why"]
                reasons[key] = reasons.get(key, 0) + 1
                continue
            r["plan"] = plan(r, PLAN_CFG)
            if r["plan"]["rr_net"] < LV["rr_min"]:
                reasons["위 저항까지 공간 부족(손익비<1.5)"] = reasons.get("위 저항까지 공간 부족(손익비<1.5)", 0) + 1
                continue
            kept.append((sym, name, sec, r))
    # ⏳ 대기 후보 (캔들 조건 없이): 대금 상위 pool_n 종목 중 200일선 위 + 지지 실선 +3~10% (또는 실선 근처) 
    pool.sort(key=lambda x: -x[3]["v5"])
    pool = [x for x in pool if x[3]["ma200"] and x[3]["close"] > x[3]["ma200"]][: C.get("pool_n", 150)]
    log(f"⏳ 대기 후보 채널 판정 {len(pool)}종목")
    n_pool = 0
    with ThreadPoolExecutor(4) as ex:
        for (sym, name, sec, r), rg in ex.map(chan, [(a, b, c_, r_) for a, b, c_, r_, _ in pool]):
            if not rg or not rg["solid"]:
                continue
            ps = locate(r["close"], rg, r["hi5"])
            if ps["st"] == "now":                       # 캔들 근거 없으니 '지금'이 아니라 실선 지정가로
                ps = dict(ps, st="wait", entry=ps["line"][1], dist=(r["close"] / ps["line"][1] - 1) * 100)
            if ps["st"] != "wait" or ps["entry"] < r["ma200"]:
                continue
            r.update(pos=ps, regime=rg["mode"].split(" (")[0], regime_full=rg["mode"], leader=sym in lead,
                     tf={"up": False, "levels": {}, "retr": 9, "hi": 0}, pattern="캔들 조건 미충족 → 지정가만", pool=True)
            r["plan"] = plan(r, PLAN_CFG)
            if r["plan"]["rr_net"] < LV["rr_min"]:
                continue
            kept.append((sym, name, sec, r))
            n_pool += 1
    log(f"⏳ 대기 후보 {n_pool}개 추가")
    kept.sort(key=lambda x: (not x[3]["leader"], -x[3]["v5"]))
    rows = kept
    log(f"통과 {len(rows)} · 탈락 사유 상위 {sorted(reasons.items(), key=lambda x: -x[1])[:8]}")
    txt = text(rows, len(u), n_data, how, session or pd.Timestamp.today())
    top_r = sorted(reasons.items(), key=lambda x: -x[1])[:8]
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
                   "kind": r["pos"]["st"], "regime": r["regime_full"], "line": r["pos"]["line"][0], "line_px": r["pos"]["line"][1],
                   "target2": r["plan"]["target2"]} for s, n, sec, r in rows]).to_csv(out, index=False, encoding="utf-8-sig")
    # 장중 1시간 점검(us_live)이 읽을 오늘 스캔 종목
    picks = [{"symbol": sym, "name": str(nm), "exch": next((x.exch for x in u.itertuples() if x.symbol == sym), "NAS"),
              "close": r["close"], "zone_lo": r["zone"]["lo"], "zone_hi": r["zone"]["hi"],
              "sup": r["pos"]["line"][1], "res": r["pos"]["res1"][1] if r["pos"]["res1"] else r["res"], "fib": {},
              "kind": r["pos"]["st"], "line": r["pos"]["line"][0],
              **({k: r["plan"][k] for k in ("entry", "stop", "target", "half")} if r.get("plan") else {})}
             for sym, nm, sec, r in rows[:C["top"]]]
    (data_dir / "us_screen_picks.json").write_text(json.dumps(
        {"day": f"{(session or pd.Timestamp.today()):%Y-%m-%d}", "picks": picks}, ensure_ascii=False), encoding="utf-8")
    print(txt)
    log(f"CSV 저장: {out}")
    if send and tok and chat:
        import telegram
        telegram.send(tok, chat, txt)
        if rows:
            try:
                telegram.send_file(tok, chat, out.name, out.read_bytes(), f"미장 스캔 {len(rows)}종목")
            except Exception:
                pass
    return rows, txt


def check_text(client, sym, exch="NAS", demo=False) -> str:
    """종목 하나의 마스 채널·SJ2 채널 레벨 → TradingView 화면과 대조용."""
    from us_data import get_bars
    d = complete_only(get_bars(client, sym, exch, "0", 400, demo))
    wk = get_bars(client, sym, exch, "1", 520, demo)
    mo = get_bars(client, sym, exch, "2", 200, demo)
    c = float(d["close"].iloc[-1])
    rg = regime(d, wk, mo)
    L = [f"🔎 {sym} 레벨 대조 · 종가 ${c:,.2f} ({d.index[-1]:%m/%d})", f"판정: {rg['mode']}", ""]
    m = rg["mas"]
    if m:
        ms = rg.get("mset")
        if ms:
            f_ = lambda x: f"{pd.Timestamp(x[0]):%Y-%m-%d} {x[1]:,.2f}"
            L.append(f"마스 세트: 첫고점 {f_(ms['first_high'])} · 변곡 {f_(ms['inflection'])} · 꼭지 {f_(ms['top'])}")
        L.append("마스 채널 레벨")
        L += [f"  {k:+d}: {v:,.2f}" for k, v in sorted(m["levels"].items()) if 0.4 * c < v < 2.0 * c]
    else:
        L.append("마스 채널: 세트 없음")
    import sj2
    bl = rg["bl"] or sj2.baselines(wk, c, US_SJ)
    L.append("")
    if bl and bl.get("b1"):
        L.append(f"SJ2 기준선1 {bl['b1'][0]:,.2f} · 기준선2 {bl['b2'][0] if bl.get('b2') else 0:,.2f}")
        L += [f"  {'┄' if '중앙' in n else '━'} {n}: {v:,.2f}" for n, v in reversed(bl["channel"]) if 0.4 * c < v < 2.0 * c]
    else:
        L.append("SJ2 기준선: 못 찾음")
    ps = locate(c, rg, float(d["high"].tail(5).max())) if rg["solid"] else {"st": "-", "why": "선 없음"}
    kor = {"now": "🟢 지금 매수 자리", "wait": "⏳ 대기(지정가)", "mid": "✖ 중앙 점선", "far": "✖ 지지선에서 멂"}.get(ps["st"], ps["st"])
    if ps.get("rej"):
        kor += f" · 위 {ps['rej'][0]} {ps['rej'][1]:,.2f} 저항 맞고 하락 중"
    L += ["", f"위치: {kor} · " + (f"{ps['line'][0]} {ps['line'][1]:,.2f}에서 {(c / ps['line'][1] - 1) * 100:+.1f}%"
                                    if ps.get("line") else ps.get("why", ""))]
    return "\n".join(L)


def check(sym, demo=False, send=False):
    ak, sk, tok, chat = load_keys()
    c = None
    if not demo:
        from kis_client import KISClient
        c = KISClient(ak, sk, "real", APP_DIR / "data")
    txt = check_text(c, sym, demo=demo)
    print(txt)
    if send and tok and chat:
        import telegram
        telegram.send(tok, chat, txt)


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
        check(a.check, a.demo, not a.no_send)
        sys.exit()
    run(a.r2000, a.sector, a.sj, a.demo, not a.no_send, a.refresh)
