"""⚡ 실시간 주도 테마.

한투 순위 API(거래대금 상위·거래증가율 상위·상승률 상위, 코스피/코스닥 각각 → 최대 180종목)를 받아
대표 테마별로 묶는다.

2026-12-15 변경: 거래대금 '절대액'으로 순위를 매기면 대형주가 늘 이겨서 소형 순환 테마(보안·로봇 등)를 놓침.
→ 테마 순위 = 평소 대비 오늘 대금 배수(상대 대금) + 동반 상승 종목 수 + 상승률.
→ 대장 = 상승률 × 상대 대금이 가장 센 종목 (추격 상한 넘은 종목·상한가는 대장 후보에서 뺌).
"""
from __future__ import annotations

import math

import pandas as pd


def fetch_ranks(client, demo: bool = False) -> tuple[pd.DataFrame, list[str]]:
    if demo:
        from demo import demo_live_rank
        calls = [("거래대금", lambda m: demo_live_rank(client, m, "value")),
                 ("상승률", lambda m: demo_live_rank(client, m, "fluct"))]
    else:
        from kis_client import fluct_rank, volume_rank
        calls = [("거래대금", lambda m: volume_rank(client, m, "3")), ("대금증가", lambda m: volume_rank(client, m, "1")),
                 ("상승률", lambda m: fluct_rank(client, m))]
    parts, errs = [], []
    for lab, fn in calls:
        for mk in ("0001", "1001"):
            try:
                d = fn(mk)
                d["src"] = lab
                parts.append(d)
            except Exception as e:
                errs.append(f"{lab}/{'코스피' if mk == '0001' else '코스닥'}: {e}")
    if not parts:
        return pd.DataFrame(columns=["code", "name", "price", "chg", "value", "src"]), errs
    df = pd.concat(parts, ignore_index=True)
    df = df[df["code"].str.len() == 6]
    if "avg_value" not in df.columns:
        df["avg_value"] = float("nan")
    avg = df.groupby("code")["avg_value"].max()          # 상승률 순위엔 평균 대금이 없어서 다른 순위 값으로 채움
    df = df.sort_values("value", ascending=False).drop_duplicates("code")
    df["avg_value"] = df["code"].map(avg)
    return df.reset_index(drop=True), errs


def session_frac(hm: str | None = None) -> float:
    """정규장(09:00~15:30, 390분) 중 지난 비율. 오늘 대금을 '평소 이 시각까지'와 비교하려고 씀."""
    if not hm:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        hm = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%H%M")
    mins = (int(hm[:2]) - 9) * 60 + int(hm[2:4])
    return min(max(mins, 20) / 390, 1.0)   # 장 초반 20분은 20분으로 쳐서 배수가 과하게 튀지 않게


LB = {"chase_max": 29.0, "min_up": 2.0, "max_mcap_eok": 5000, "overlap_bonus": 0.3}   # 대장 후보: +2% 미만이거나 상한가권(+29%↑)이면 제외 (2026-12-17: 15→29)


def board(rank: pd.DataFrame, themes: pd.DataFrame, top: int = 8, hm: str | None = None,
          prev_value: dict | None = None, rules: dict | None = None, mcap: dict | None = None,
          multi: dict | None = None) -> list[dict]:
    """순위 종목을 대표 테마로 묶어 점수순.
    점수 = +2% 넘게 오르는 종목 수×2 + log2(상대 대금 중앙값)×2 + 상승 종목 평균 등락률×0.2  (절대 대금은 안 씀)
    상대 대금 = 오늘 누적 대금 ÷ (평소 하루 대금 × 장 경과 비율). 평소 대금이 없으면 전일 대금(prev_value, 억)으로."""
    if rank.empty:
        return []
    R = {**LB, **(rules or {})}
    frac = session_frac(hm)
    th = themes.drop_duplicates("code").set_index("code")["theme"]
    r = rank.assign(theme=rank["code"].map(th)).dropna(subset=["theme"]).copy()
    # 기준 대금 = 전일 거래대금(마스터) 우선. 한투 순위 API의 '평균 거래대금'은 오늘 대금과 거의 같게 와서
    # 모든 테마가 '평소 1.1배'로 나옴 (2026-12-17 실제 화면) → 보조로만 씀
    avg = r["avg_value"] if "avg_value" in r.columns else pd.Series(float("nan"), index=r.index)
    if prev_value:
        pvs = r["code"].map(prev_value) * 1e8
        avg = pvs.where(pvs > 0, avg)
    r["rv"] = (r["value"] / (avg * frac)).where(avg > 0)
    rvf = r["rv"].fillna(1.0).clip(0.2, 30)
    r["power"] = r["chg"].clip(lower=0, upper=R["chase_max"]) * (1 + rvf.apply(math.log2).clip(lower=0))
    # 2·3등 후보는 시총 상한 안 소형주만 (대장 1등은 시총 무관 — 2026-12-17)
    r["big"] = r["code"].map(mcap).fillna(0) > R["max_mcap_eok"] if (mcap and R["max_mcap_eok"]) else False
    r["overlap"] = [[] for _ in range(len(r))]
    out = []
    for t, g in r.groupby("theme"):
        up = g[g["chg"] >= R["min_up"]]
        if up.empty:
            continue
        rv_med = float(up["rv"].median()) if up["rv"].notna().any() else 1.0
        score = len(up) * 2 + math.log2(min(max(rv_med, 0.5), 30)) * 2 + up["chg"].clip(upper=20).mean() * 0.2
        recs = g.to_dict("records")
        rows = order_rows(recs, R)
        out.append({"theme": t, "score": score, "n": len(g), "n_up": len(up), "avg": g["chg"].median(),
                    "rv": rv_med, "value": g["value"].sum() / 1e8,
                    "leader": rows[0]["code"] if rows and _ok(rows[0], R) else None, "rows": rows})
    out.sort(key=lambda x: -x["score"])
    if multi:   # 상위 5 테마 중 2개 이상에 걸친 종목 → 대장 점수 가점 (보안+AI 등)
        hot = {b["theme"] for b in out[:5]}
        for b in out:
            for x in b["rows"]:
                x["overlap"] = sorted(multi.get(x["code"], set()) & hot)
                x["power"] = x.get("power", 0) * (1 + R["overlap_bonus"] * max(len(x["overlap"]) - 1, 0))
            b["rows"] = order_rows(b["rows"], R)
            b["leader"] = b["rows"][0]["code"] if b["rows"] and _ok(b["rows"][0], R) else None
    for i, b in enumerate(out, 1):
        b["rank"] = i
    return out[:top]


def _ok(x, R) -> bool:
    return R["min_up"] <= x["chg"] <= R["chase_max"]


def order_rows(recs: list, R: dict) -> list:
    """대장(1등) = 상승률×대금배수 1등 — 시총 커도 대금이 평소 3배↑면 허용 (2026-12-17: 안랩 같은 상징주)
    2·3등 = 시총 상한 안 소형주만 · 나머지는 뒤로."""
    ok = sorted([x for x in recs if _ok(x, R)], key=lambda x: -x.get("power", 0))
    if not ok:
        return sorted(recs, key=lambda x: -x["chg"])
    # 시총 큰 종목은 대금이 평소 3배↑로 터졌을 때만 대장 (삼성전자처럼 늘 대금 많은 대형주 방지)
    lead = next((x for x in ok if not x.get("big") or (x.get("rv") or 0) >= R.get("big_rv", 3.0)), None)
    if lead is None:
        return sorted(recs, key=lambda x: -x["chg"])
    small = [x for x in ok[1:] if not x.get("big")]
    rest = [x for x in recs if x is not lead and x not in small]
    return [lead] + small + sorted(rest, key=lambda x: -x["chg"])


def rv_txt(rv) -> str:
    try:
        if not (rv == rv and rv > 0):
            return ""
        return "평소 30배↑" if rv >= 30 else f"평소 {rv:.1f}배"
    except Exception:
        return ""


def peers(theme: str, themes: pd.DataFrame, stocks: pd.DataFrame, exclude: set, n: int = 5) -> list[str]:
    """같은 테마인데 순위에 아직 안 든 종목(전일 거래대금 상위 n) — '덜 오른 동료주' 후보."""
    mem = [c for c in themes.loc[themes["theme"] == theme, "code"] if c in stocks.index and c not in exclude]
    col = "전일거래대금(억)" if "전일거래대금(억)" in stocks.columns else "시가총액"
    return stocks.loc[mem].sort_values(col, ascending=False).head(n).index.tolist()
