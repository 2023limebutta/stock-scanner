"""📰 장마감 시황 리포트 (15:40 이후, 텔레그램).

· 코스피/코스닥 전일·금일 지수
· 상승률 TOP30 (관리종목·우선주·스팩·ETF 제외, 정규장 기준)
  종목마다: 등락률 · 시장 · 시총 · 거래대금 · 업종 · 대표 테마
            📑 오늘 DART 공시(키 있으면) · 📰 오늘 뉴스 제목(네이버 금융, 가능할 때)
· TOP30 안에서 같은 한투 세부 테마로 3종목 이상 묶이면 '⇨ ○○ 부각', 아니면 '개별 등락'
· 맨 위에 오늘의 주도 테마 요약 → 내일 07:30 단타 후보와 이어짐
자동 수집이라 '왜 올랐는지' 문장은 뉴스·공시 제목 그대로이고, 사람이 쓴 해설은 아님.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date

import pandas as pd
import requests

from themes_map import is_business

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


def top_gainers(client, stocks: pd.DataFrame, n: int = 30, demo: bool = False) -> pd.DataFrame:
    if demo:
        from demo import demo_live_rank
        parts = [demo_live_rank(client, m, "fluct") for m in ("0001", "1001")]
        for p in parts:
            p["chg"] = p["chg"] * 2.5
    else:
        from kis_client import fluct_rank
        parts = [fluct_rank(client, m) for m in ("0001", "1001")]
    d = pd.concat(parts, ignore_index=True).drop_duplicates("code")
    d = d[d["code"].isin(stocks.index)]  # 마스터에 있는 보통주만 (우선주·스팩·ETF 제외)
    if "관리종목" in stocks.columns:
        bad = stocks["관리종목"].astype(str).str.upper().isin(["Y", "1"])
        d = d[~d["code"].isin(stocks.index[bad])]
    d = d[d["chg"] > 0].sort_values("chg", ascending=False).head(n).reset_index(drop=True)
    d["market"] = d["code"].map(stocks["market"]) if "market" in stocks.columns else ""
    d["mcap"] = d["code"].map(stocks["시가총액"]) if "시가총액" in stocks.columns else 0
    return d


def naver_news(code: str, day: str, k: int = 2) -> list[str]:
    """네이버 금융 종목 뉴스 중 오늘 제목 k개 (실패하면 빈 목록)."""
    try:
        r = requests.get(f"https://m.stock.naver.com/api/news/stock/{code}",
                         params={"pageSize": 10, "page": 1}, headers=UA, timeout=6)
        j = r.json()
    except Exception:
        return []
    found = []

    def walk(o):
        if isinstance(o, dict):
            t, dt = o.get("title") or o.get("tit"), str(o.get("datetime") or o.get("dt") or "")
            if t and dt.replace("-", "").startswith(day):
                found.append(t)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(j)
    out = []
    for t in found:
        t = html.unescape(re.sub(r"<[^>]+>", "", str(t))).strip()
        if t and t not in out:
            out.append(t)
    return out[:k]


def dart_today(dart, code: str, day: str, k: int = 2) -> list[str]:
    if not dart or not dart.enabled:
        return []
    try:
        df = dart.recent(code, days=1)
    except Exception:
        return []
    if df.empty:
        return []
    df = df[df["일자"] == day]
    return [re.sub(r"\s+", " ", t).strip() for t in df["공시"].tolist()[:k]]


def group_themes(codes: list[str], raw: pd.DataFrame, min_n: int = 3) -> dict:
    """TOP 종목을 한투 세부 테마로 묶음(많이 겹치는 테마부터, 한 종목은 한 테마). {code: theme}"""
    r = raw[raw["code"].isin(codes) & raw["theme"].map(is_business)]
    left = set(codes)
    out = {}
    while True:
        g = r[r["code"].isin(left)].groupby("theme")["code"].apply(set)
        if g.empty:
            break
        t = max(g.index, key=lambda x: (len(g[x]), -len(x)))
        if len(g[t]) < min_n:
            break
        for c in g[t]:
            out[c] = t
        left -= g[t]
    return out


def build(client, stocks, themes, raw_themes, idx: dict, dart=None, day: str | None = None,
          demo: bool = False, n: int = 30, sector: bool = True) -> str:
    day = day or date.today().strftime("%Y%m%d")
    top = top_gainers(client, stocks, n, demo)
    prim = themes.drop_duplicates("code").set_index("code")["theme"]
    grp = group_themes(top["code"].tolist(), raw_themes)
    d = pd.Timestamp(day)
    wd = "월화수목금토일"[d.weekday()]
    L = [f"📰 {d:%m월 %d일} {wd}요일 장마감 시황", ""]
    for nm, (pv, cg) in idx.items():
        prev = pv / (1 + cg / 100) if cg > -100 else 0
        L.append(f"{nm} {pv:,.2f} ({cg:+.2f}%) · 전일 {prev:,.2f}")
    if grp:
        cnt = pd.Series(grp).value_counts()
        L += ["", "🔥 오늘의 주도 테마 (TOP30 안 같은 테마 3종목 이상)"]
        for t, c in cnt.items():
            names = [top.loc[top["code"] == x, "name"].iloc[0] for x, tt in grp.items() if tt == t]
            L.append(f"• {t} {c}종목: {', '.join(names[:6])}")
    L += ["", f"📈 상승률 TOP{len(top)} (관리종목·우선주·스팩 제외, KRX 정규장 기준 — 시간외·넥스트레이드 제외)", ""]
    for i, r in top.iterrows():
        code = r["code"]
        biz = ""
        if sector:
            try:
                biz = (client.price(code) or {}).get("bstp_kor_isnm", "") or ""
            except Exception:
                biz = ""
        mk = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}.get(str(r["market"]), str(r["market"]))
        mc = f"시총 {r['mcap']:,.0f}억" if r["mcap"] else ""
        head = f"{i + 1}. {r['name']} ({r['chg']:+.2f}%) : " + ", ".join(
            x for x in (mk, mc, f"대금 {r['value'] / 1e8:,.0f}억", biz and f"업종 {biz}",
                        prim.get(code) and f"대표테마 {prim.get(code)}") if x)
        L.append(head)
        for t in dart_today(dart, code, day):
            L.append(f"   📑 {t}")
        for t in ([] if demo else naver_news(code, day)):
            L.append(f"   📰 {t}")
        L.append(f"   ⇨ {grp[code]} 부각" if code in grp else "   ⇨ 개별 등락")
        L.append("")
    L.append("※ 자동 수집: 사유는 오늘 공시·뉴스 제목 그대로 (해설 아님). 투자 권유 아님")
    return "\n".join(L)
