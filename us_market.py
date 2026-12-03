"""전날 미국장 → 국장 연관 테마.

us_watch.csv (ticker, exch, name, theme) 의 미국 종목 전일 등락률을 받아
국장 대표 테마(themes_map 의 이름)별로 묶는다. 목록은 엑셀로 고쳐서 늘리거나 줄이면 된다.
exch: NAS(나스닥) NYS(뉴욕) AMS(아멕스). 틀려도 나머지 거래소로 자동 재시도.
"""
from __future__ import annotations

import zlib
from pathlib import Path

import pandas as pd

APP_DIR = Path(__file__).parent
WATCH = APP_DIR / "us_watch.csv"
EXCH = ("NAS", "NYS", "AMS")


def load_watch() -> pd.DataFrame:
    df = pd.read_csv(WATCH, dtype=str, encoding="utf-8-sig").fillna("")
    df["ticker"] = df["ticker"].str.strip().str.upper()
    return df[df["ticker"] != ""].drop_duplicates("ticker")


def us_quote(client, ticker: str, exch: str) -> dict | None:
    """한투 해외주식 현재가(HHDFS00000300). 미국장 마감 후엔 마지막 거래일 종가·등락률."""
    order = [exch] + [e for e in EXCH if e != exch]
    for ex in order:
        try:
            j = client.get("/uapi/overseas-price/v1/quotations/price", "HHDFS00000300",
                           {"AUTH": "", "EXCD": ex, "SYMB": ticker})
        except Exception:
            continue
        o = j.get("output") or {}
        last = float(o.get("last") or 0)
        base = float(o.get("base") or 0)
        if last > 0 and base > 0:
            return {"last": last, "rate": (last / base - 1) * 100, "exch": ex}
    return None


def demo_quote(client, ticker: str, exch: str) -> dict:
    r = zlib.crc32(ticker.encode()) % 2000 / 100 - 8  # -8 ~ +12%
    return {"last": 10 + zlib.crc32(ticker.encode()[::-1]) % 500, "rate": r, "exch": exch}


def fetch_us(client, demo: bool = False) -> tuple[pd.DataFrame, list[str]]:
    w = load_watch()
    rows, fails = [], []
    fn = demo_quote if demo else us_quote
    for _, r in w.iterrows():
        q = fn(client, r["ticker"], r["exch"] or "NAS")
        if q is None:
            fails.append(r["ticker"])
            continue
        rows.append({**r.to_dict(), **q})
    return pd.DataFrame(rows), fails


def theme_board(us: pd.DataFrame, themes: pd.DataFrame, stocks: pd.DataFrame, kr_n: int = 6) -> pd.DataFrame:
    """미국 종목을 국장 대표 테마별로 묶어 평균 등락률 순으로."""
    if us.empty:
        return pd.DataFrame()
    out = []
    for th, g in us.groupby("theme"):
        g = g.sort_values("rate", ascending=False)
        mem = themes[themes["theme"] == th]["code"]
        mem = [c for c in mem if c in stocks.index]
        sort_col = "전일거래대금" if "전일거래대금" in stocks.columns else "시가총액"
        kr = stocks.loc[mem].sort_values(sort_col, ascending=False).head(kr_n) if mem else stocks.iloc[0:0]
        out.append({
            "theme": th, "avg": g["rate"].mean(), "max": g["rate"].max(), "n": len(g),
            "up": int((g["rate"] > 0).sum()),
            "us": list(zip(g["name"], g["ticker"], g["rate"])),
            "kr": list(zip(kr.index, kr["name"])),
        })
    b = pd.DataFrame(out).sort_values("avg", ascending=False).reset_index(drop=True)
    b["hot"] = (b["avg"] >= 2) | (b["max"] >= 5)
    return b


def telegram_lines(client, themes: pd.DataFrame, stocks: pd.DataFrame, top: int = 3, demo: bool = False) -> str:
    """07:30 텔레그램 맨 위에 붙일 '어제 미국장 🔥 테마' 몇 줄."""
    us, fails = fetch_us(client, demo=demo)
    if us.empty:
        return "🇺🇸 어제 미국장: 시세 조회 실패"
    b = theme_board(us, themes, stocks, kr_n=4)
    hot = b[b["hot"]].head(top)
    if hot.empty:
        return "🇺🇸 어제 미국장: 뚜렷하게 오른 테마 없음"
    lines = ["🇺🇸 어제 미국장 🔥 테마"]
    for _, r in hot.iterrows():
        us_s = ", ".join(f"{nm} {rt:+.1f}%" for nm, tk, rt in r["us"][:2])
        kr_s = ", ".join(nm for cd, nm in r["kr"][:4])
        lines.append(f"• {r['theme']} {r['avg']:+.1f}% ({us_s})" + (f"\n   → 국장: {kr_s}" if kr_s else ""))
    return "\n".join(lines)


def summary(client, themes, stocks, top: int = 3, demo: bool = False) -> tuple[set, str]:
    """(오른 국장 테마 이름 집합, 텔레그램용 몇 줄) — 한 번만 조회."""
    us, _ = fetch_us(client, demo=demo)
    if us.empty:
        return set(), "🇺🇸 어제 미국장: 시세 조회 실패"
    b = theme_board(us, themes, stocks, kr_n=4)
    hot = b[b["hot"]]
    if hot.empty:
        return set(), "🇺🇸 어제 미국장: 뚜렷하게 오른 테마 없음"
    lines = ["🇺🇸 어제 미국장 🔥 테마"]
    for _, r in hot.head(top).iterrows():
        us_s = ", ".join(f"{nm} {rt:+.1f}%" for nm, tk, rt in r["us"][:2])
        kr_s = ", ".join(nm for cd, nm in r["kr"][:4])
        lines.append(f"• {r['theme']} {r['avg']:+.1f}% ({us_s})" + (f"\n   → 국장: {kr_s}" if kr_s else ""))
    return set(hot["theme"]), "\n".join(lines)
