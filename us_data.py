"""미장 데이터: 한투 해외주식 일봉·주봉, 미국 ETF 목록.

· 일봉/주봉/월봉: HHDFS76240000 (GUBN 0/1/2), 한 번에 100개 → BYMD로 거슬러 여러 번
· 거래소 코드: NAS(나스닥) NYS(뉴욕) AMS(아멕스·NYSE Arca) — 틀리면 나머지로 자동 재시도
· ETF 목록: 한투 해외 종목 마스터(nasmst/nysmst/amsmst)에서 '증권 종류 = ETP'만, 실패하면 us_etfs.csv
"""
from __future__ import annotations

import io
import re
import zipfile
import zlib
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

APP_DIR = Path(__file__).parent
EXCH = ("NAS", "NYS", "AMS")
_ex_cache: dict = {}


def _num(x):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _excd(e):
    return {"BAT": "AMS", "ARCA": "AMS", "NYSE": "NYS", "NASDAQ": "NAS"}.get((e or "NAS").upper(), (e or "NAS").upper())


def us_bars(client, symb: str, exch: str = "NAS", gubn: str = "0", n: int = 300) -> pd.DataFrame:
    """일봉(0)·주봉(1)·월봉(2) 최근 n개."""
    order = [_ex_cache.get(symb) or _excd(exch)] + [e for e in EXCH if e != (_ex_cache.get(symb) or _excd(exch))]
    for ex in order:
        rows, bymd = [], ""
        for _ in range(int(np.ceil(n / 100))):
            try:
                j = client.get("/uapi/overseas-price/v1/quotations/dailyprice", "HHDFS76240000",
                               {"AUTH": "", "EXCD": ex, "SYMB": symb, "GUBN": gubn, "BYMD": bymd, "MODP": "1"})
            except Exception:
                break
            part = [r for r in (j.get("output2") or []) if r.get("xymd") and _num(r.get("clos")) > 0]
            if not part:
                break
            rows += part
            oldest = min(r["xymd"] for r in part)
            bymd = (pd.Timestamp(oldest) - pd.Timedelta(days=1)).strftime("%Y%m%d")
            if len(part) < 100:
                break
        if rows:
            _ex_cache[symb] = ex
            df = pd.DataFrame({
                "date": pd.to_datetime([r["xymd"] for r in rows], format="%Y%m%d"),
                "open": [_num(r.get("open")) for r in rows], "high": [_num(r.get("high")) for r in rows],
                "low": [_num(r.get("low")) for r in rows], "close": [_num(r.get("clos")) for r in rows],
                "volume": [_num(r.get("tvol")) for r in rows], "value": [_num(r.get("tamt")) for r in rows],
            }).drop_duplicates("date").set_index("date").sort_index()
            return df.tail(n)
    # 한투에서 못 받으면 yfinance 예비 시세 (2026-12-18)
    try:
        import os
        if not os.environ.get("NO_FALLBACK"):
            import fallback
            return fallback.us_chart(symb, gubn, n)
    except Exception:
        pass
    return pd.DataFrame()


# ---------------------------------------------------------------- 데모 (키 없이 화면 확인용)
def demo_bars(symb: str, gubn: str = "0", n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(zlib.crc32(symb.encode()))
    idx = pd.bdate_range(end=pd.Timestamp(date.today()) - pd.Timedelta(days=1), periods=2600)
    m = len(idx)
    knots = np.sort(rng.uniform(0, 1, 5))
    lv = np.cumprod(1 + rng.normal(0.25, 0.45, 7)) * 30
    base = np.interp(np.linspace(0, 1, m), np.r_[0, knots, 1], lv)
    c = base * np.exp(np.cumsum(rng.normal(0, 0.012, m)) - np.linspace(0, 0, m))
    c[-3:] *= 1 + rng.normal(0.01, 0.02)
    h = c * (1 + np.abs(rng.normal(0, 0.012, m)))
    lo = c * (1 - np.abs(rng.normal(0, 0.012, m)))
    o = np.r_[c[0], c[:-1]]
    v = rng.uniform(1e6, 2e7, m)
    d = pd.DataFrame({"open": o, "high": np.maximum(h, o), "low": np.minimum(lo, o), "close": c,
                      "volume": v, "value": v * c}, index=idx)
    if gubn in ("1", "2"):
        g = d.resample("W-FRI" if gubn == "1" else "MS")
        d = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                          "close": g["close"].last(), "volume": g["volume"].sum(), "value": g["value"].sum()}).dropna()
    return d.tail(n)


def get_bars(client, symb, exch="NAS", gubn="0", n=300, demo=False):
    return demo_bars(symb, gubn, n) if demo else us_bars(client, symb, exch, gubn, n)


# ---------------------------------------------------------------- ETF 목록
EXCLUDE = re.compile(
    r"(?:\b[1-9](?:\.\d+)?[Xx]\b|\bUltra|Leverag|Inverse|\bShort\b(?![- ](?:Term|Duration|Maturity))|\bBear\b|\bBull\b|Daily Target|"
    r"Covered Call|BuyWrite|Buy-Write|Option Income|Premium Income|Income Strategy|YieldMax|Yield Max|"
    r"Enhanced Income|Option Strategy|0DTE|Weekly Pay|"
    r"Buffer|Defined Outcome|Defined Protection|\bFloor\b|Structured|Accelerated|"
    r"Bitcoin|\bEther\b|Ethereum|Crypto|Blockchain|Solana|\bXRP\b|Digital Asset|\bBTC\b|\bETH\b)", re.I)


def etf_master(data_dir: Path) -> pd.DataFrame:
    """한투 미국 종목 마스터에서 ETF만 (symbol, exch, name). 하루 한 번 받아 캐시."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"us_etf_{date.today():%Y%m%d}.pkl"
    if path.exists():
        return pd.read_pickle(path)
    rows = []
    for ex in ("nas", "nys", "ams"):
        try:
            r = requests.get(f"https://new.real.download.dws.co.kr/common/master/{ex}mst.cod.zip", timeout=30)
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                txt = z.read(z.namelist()[0]).decode("cp949", errors="ignore")
        except Exception:
            continue
        for line in txt.splitlines():
            c = line.split("\t")
            if len(c) > 8 and c[8].strip() == "3":  # 증권 종류 3 = ETP(ETF)
                rows.append({"symbol": c[4].strip(), "exch": ex.upper()[:3].replace("NYS", "NYS"),
                             "name": c[7].strip() or c[6].strip()})
    if rows:
        df = pd.DataFrame(rows).drop_duplicates("symbol")
        df["exch"] = df["exch"].map({"NAS": "NAS", "NYS": "NYS", "AMS": "AMS"}).fillna("AMS")
    else:
        df = pd.read_csv(APP_DIR / "us_etfs.csv", dtype=str)
    df = df[~df["name"].fillna("").str.contains(EXCLUDE) & ~df["symbol"].str.contains(EXCLUDE)]
    df.to_pickle(path)
    return df.reset_index(drop=True)
