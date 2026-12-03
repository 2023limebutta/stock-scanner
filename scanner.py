"""STEP 1 · 수급 테마 검색: 급등 후보 → 테마로 묶기 → 대장주/수혜주 분류."""
from __future__ import annotations

import pandas as pd

from signals import signal_frame


def pick_universe(stocks: pd.DataFrame, n: int, min_mcap_eok: float) -> list[str]:
    """시총 하한을 넘는 종목 중 전일 거래대금 상위 n개."""
    u = stocks[stocks["시가총액"] >= min_mcap_eok]
    return u.sort_values("전일거래대금(억)", ascending=False).head(n).index.tolist()


def latest_metrics(hist: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = {}
    for code, df in hist.items():
        if len(df) < 26:
            continue
        sf = signal_frame(df)
        last = sf.iloc[-1]
        rows[code] = {
            "date": df.index[-1].date(),
            "close": df["close"].iloc[-1],
            "ret1": last["ret1"], "ret5": last["ret5"], "volx": last["volx"],
            "updays": last["updays"], "value5": last["value5"],
            "newhigh": df["close"].iloc[-1] >= df["high"].iloc[:-1].max(),
            "days": len(df),
        }
    cols = ["date", "close", "ret1", "ret5", "volx", "updays", "value5", "newhigh", "days"]
    if not rows:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame.from_dict(rows, orient="index")


def scan(stocks, themes, metrics, min_ret5, min_volx, min_updays, top_themes=5, n_benef=3):
    # 거래정지 등으로 최신 날짜가 아닌 종목은 제외
    metrics = metrics[metrics["date"] == metrics["date"].max()]
    m = metrics.join(stocks[["name", "market", "시가총액", "시장경고", "단기과열", "관리종목"]], how="left")
    cand = m[(m["ret5"] >= min_ret5) & (m["volx"] >= min_volx) & (m["updays"] >= min_updays)]
    cand = cand.sort_values("ret5", ascending=False)

    # 랭크 기반 대장주 점수: 5일 상승률 + 5일 거래대금
    m["lead_score"] = m["ret5"].rank(pct=True) + m["value5"].rank(pct=True)

    th = themes[themes["code"].isin(m.index)]
    groups = []
    for (tcode, tname), g in th.groupby(["theme_code", "theme"]):
        members = list(dict.fromkeys(g["code"]))
        hits = [c for c in members if c in cand.index]
        if not hits:
            continue
        mm = m.loc[members]
        avg5 = mm["ret5"].median()  # 평균은 한두 종목 폭등에 끌려가므로 중앙값
        day1 = mm["ret1"].median()
        breadth = (mm["ret5"] > 0).mean()
        score = len(hits) * 2 + avg5 * 10 + breadth
        leader = mm["lead_score"].idxmax()
        others = (mm.drop(index=[c for c in hits if c in mm.index], errors="ignore")
                    .query("ret5 > 0").sort_values("lead_score", ascending=False))
        benef = [c for c in others.index if c != leader][:n_benef]
        groups.append({
            "theme": tname, "theme_code": tcode, "score": score, "hits": hits,
            "leader": leader, "benef": benef, "avg5": avg5, "day1": day1, "breadth": breadth,
            "n_members": len(members),
        })
    groups.sort(key=lambda x: -x["score"])

    # 같은 급등주 묶음의 중복 테마 정리
    seen, uniq = set(), []
    for g in groups:
        key = frozenset(g["hits"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(g)
    uniq = uniq[:top_themes]

    in_theme = {c for g in uniq for c in g["hits"]}
    no_theme = [c for c in cand.index if c not in set(th["code"])]
    return cand, uniq, no_theme, m, in_theme


def theme_table(g, m: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    def row(c, role):
        r = m.loc[c]
        flags = []
        if r.get("newhigh"):
            flags.append("신고가")
        for col, lab in (("시장경고", "경고"), ("단기과열", "과열"), ("관리종목", "관리")):
            v = str(r.get(col, "") or "")
            if v not in ("", "0", "00", "N", "nan"):
                flags.append(lab)
        return {
            "역할": role, "종목": r["name"], "코드": c, "시장": r["market"],
            "5일 누적": f"{r['ret5']*100:+.1f}%", "당일": f"{r['ret1']*100:+.1f}%",
            "거래량배수": f"x{r['volx']:.1f}", "5일 거래대금(억)": round(r["value5"] / 1e8),
            "시총(억)": int(r["시가총액"]) if pd.notna(r["시가총액"]) else None,
            "비고": " ".join(flags),
        }
    hits = pd.DataFrame([row(c, "대장주" if c == g["leader"] else "급등") for c in g["hits"]])
    rel = []
    if g["leader"] not in g["hits"]:
        rel.append(row(g["leader"], "대장주"))
    rel += [row(c, "수혜주") for c in g["benef"]]
    return hits, pd.DataFrame(rel)


def theme_members(g) -> list[tuple[str, str]]:
    """테마 카드에 보여줄 순서: 대장 → 급등 → 수혜."""
    out = [(g["leader"], "대장")]
    out += [(c, "급등") for c in g["hits"] if c != g["leader"]]
    out += [(c, "수혜") for c in g["benef"]]
    return out
