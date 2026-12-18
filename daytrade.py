"""🎯 단타(당일 매수·당일 매도) 엔진.

장전 (07:30/08:30)
  1) 전일 대금 유입: 전일 상승 + 거래대금 큰 종목 → 대표 테마로 묶어 '주도 테마' 순위
     (어젯밤 미국장에서 오른 테마면 가점)
  2) 테마마다 대장(전일 거래대금 1등)·2등
  3) 차트 필터: 일봉 상승추세(종가>5일선>20일선, 20일선 상승) + SJ2 지지/저항
     → 바로 위 저항까지 여유가 목표(+2%)보다 작으면 경고, 저항을 막 뚫어 지지로 바뀐 자리면 가점
  4) 08:30 예상체결가로 갭 판단

장중 (1분봉)
  상승추세(가격>VWAP, 1분 5선>20선, 20선 상승) 안에서
  · 눌림 매수: 지지(VWAP·1분 20선·박스 하단·SJ2 선) 0.4% 안까지 내려왔다가 양봉으로 버팀
  · 박스 돌파: 최근 15분 박스(폭 2.5% 이내) 상단을 거래량 2배로 돌파
  → 매수 신호 후 목표 +2% / 손절(지지 -0.5%, 최대 -1.5%) / 15:10 당일 청산을 추적해 알림
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

import sj2
from force import fit

DT = {
    "min_value_eok": 100,   # 전일 거래대금 하한(억)
    "min_vx": 2.0,          # 전일 거래대금이 자기 20일 평균의 몇 배 이상 (평소 대비 '몰린' 돈 — 대형주 상시 대금 제외)
    "min_chg": 3.0,         # 전일 등락률 하한 %
    "min_members": 2,       # 테마로 인정할 최소 유입 종목 수 (한 종목만 오른 건 개별 등락)
    "max_mcap_eok": 5000,   # 시총 상한(억). 0 = 제한 없음 (2026-12-16: 소형 테마주 위주로 0→5000)
    "overlap_bonus": 0.3,   # 상위 테마 2개 이상에 걸친 종목 가점 (겹친 테마 1개당 +30%)
    "stop_max": 3.0,        # 손절 최대폭 % (손절 = 지지선 아래, 단 stop~stop_max 사이)
    "rr_min": 1.5,          # 목표 = max(target%, 손절폭×1.5)
    "jump_chg": 20.0,       # 상따·눌림 후보: 전일 +20% 이상
    "jump_n": 3,
    "top_themes": 3,
    "per_theme": 2,         # 테마당 대장·2등
    "target": 3.0,          # 목표 %
    "stop": 1.5,            # 손절 최소폭 %
    "gap_chase": 12.0,      # 08:30 예상 갭이 이 이상이면 추격 금지
    "start": "0905",        # 장중 신호 시작 (시초 3~5분 흔들림 피함)
    "end": "1500",
    "box_n": 15, "box_pct": 2.5, "near_pct": 0.4, "vol_x": 2.0,
    "lead_r5": 5.0,         # 가점: 5일 수익률 하한 %
    "lead_hi": 15.0,        # 가점: 60일 고점 대비 몇 % 안
    "max_signals": 3,       # 종목당 하루 최대 매수 신호
    "relive_min": 10,
    "chase_max": 15.0,      # 전일 대비 +15% 넘게 오른 종목은 VWAP 눌림 때만 매수
    "lead_max": 29.0,       # 대장 선정은 상한가 직전(+29%)까지 허용
    "vwap_max": 0,          # (끔) 넣으면: 현재가가 VWAP보다 이 % 넘게 위면 매수 안 함
    "open_max": 0,          # (끔) 넣으면: 오늘 시가보다 이 % 넘게 오른 뒤엔 매수 안 함
    "confirm_bars": 3,      # 신호 후 몇 분 안에 신호 봉 고가를 넘어야 매수
    "watch_max": 10,        # 장중 동시에 감시할 최대 종목 수
    "live_end": "1450",     # 장중 감시 끝 (GitHub 작업은 최대 6시간 → 08:57 시작이면 14:50이 한계)
}


# ---------------------------------------------------------------- 장전
def weekly_hist(client, code: str, weeks: int = 200) -> pd.DataFrame:
    """주봉 약 200주(4년) — 100주씩 두 번."""
    if not hasattr(client, "weekly_chart"):
        return pd.DataFrame()
    t = date.today()
    parts = []
    for a, b in ((t - timedelta(weeks=weeks), t - timedelta(weeks=weeks // 2)), (t - timedelta(weeks=weeks // 2 - 1), t)):
        try:
            parts.append(client.weekly_chart(code, a.strftime("%Y%m%d"), b.strftime("%Y%m%d")))
        except Exception:
            pass
    parts = [p for p in parts if p is not None and len(p)]
    if not parts:
        return pd.DataFrame()
    w = pd.concat(parts)
    return w[~w.index.duplicated(keep="last")].sort_index()


def monthly_hist(client, code: str) -> pd.DataFrame:
    """월봉 약 8년(최대 100개) — 마스 피보 채널 기준봉."""
    if not hasattr(client, "daily_chart"):
        return pd.DataFrame()
    t = date.today()
    try:
        return client.daily_chart(code, (t - timedelta(days=365 * 8)).strftime("%Y%m%d"), t.strftime("%Y%m%d"), "M")
    except Exception:
        return pd.DataFrame()


KR_SJ: dict = {}   # 국장 SJ2 설정 = sj2.P 기본값 (SJ ±1%, 터치 ±2%, BOX 최소 15%)


def channel_lines(df_long: pd.DataFrame, wk: pd.DataFrame | None, mo: pd.DataFrame | None) -> dict:
    """미장 스캔과 같은 규칙 (2026-12-16):
    마스 상승채널(완성 세트 + 종가가 0선 위) → 마스 선만 / 아니면 SJ2 기준선 채널 실선만 (중앙 점선은 지지로 안 씀)."""
    import us_screen as US
    rg = US.regime(df_long, wk if wk is not None and len(wk) >= 20 else None, mo if mo is not None and len(mo) else None, KR_SJ)
    c = float(df_long["close"].iloc[-1])
    hi5 = float(df_long["high"].tail(5).max())
    ps = US.locate(c, rg, hi5) if rg["solid"] else {"st": "far", "why": "채널 없음"}
    sup = max([x for x in rg["solid"] if x[1] <= c * 1.002], default=None, key=lambda x: x[1])
    res = min([x for x in rg["solid"] + rg["mid"] if x[1] > c * 1.002], default=None, key=lambda x: x[1])
    return {"rg": rg, "pos": ps, "sup": sup, "res": res, "close": c,
            "lines": [(v, n) for n, v in rg["solid"]]}


def daily_long(client, code: str, df: pd.DataFrame, bars: int = 360) -> pd.DataFrame:
    """SJ2 일봉 S/R 용 긴 일봉 (Pine: 분석 250봉 + SJ 짝 찾기 100봉). 100봉씩 거슬러 받아 df 와 합침."""
    if not hasattr(client, "daily_chart") or len(df) >= bars:
        return df
    parts, end = [df], df.index[0] - pd.Timedelta(days=1)
    for _ in range(4):
        start = end - pd.Timedelta(days=150)
        try:
            d = client.daily_chart(code, start.strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        except Exception:
            break
        if d is None or not len(d):
            break
        parts.append(d)
        end = d.index[0] - pd.Timedelta(days=1)
        if sum(len(x) for x in parts) >= bars:
            break
    out = pd.concat(parts)
    return out[~out.index.duplicated(keep="last")].sort_index()


def trend_daily(df: pd.DataFrame) -> tuple[str, bool]:
    c = df["close"]
    ma5, ma20 = c.rolling(5).mean(), c.rolling(20).mean()
    if len(df) < 25 or np.isnan(ma20.iloc[-1]):
        return "데이터 부족", False
    up = c.iloc[-1] > ma5.iloc[-1] > ma20.iloc[-1] and ma20.iloc[-1] > ma20.iloc[-6]
    if up:
        return "일봉 상승추세 ✔", True
    if c.iloc[-1] > ma20.iloc[-1]:
        return "20일선 위 △", False
    return "20일선 아래 ✘", False


def inflow_themes(hist: dict, stocks: pd.DataFrame, themes: pd.DataFrame, us_hot: set | None = None,
                  rules: dict | None = None) -> list[dict]:
    """주도 테마 = 평소보다 돈이 '몰린' 종목이 여러 개 + 며칠째 강한 테마.
    (예전: 거래대금 300억↑ 상승 → 대형주가 매일 뽑혀 주도 테마를 못 잡음 — 2026-12-11 수정)"""
    R = {**DT, **(rules or {})}
    th = themes.drop_duplicates("code").set_index("code")["theme"]
    mcap = stocks["시가총액"] if "시가총액" in stocks.columns else pd.Series(dtype=float)
    rows, mom = [], {}
    for code, df in hist.items():
        if len(df) < 22 or code not in th.index:
            continue
        t = th[code]
        c = df["close"]
        r5 = (c.iloc[-1] / c.iloc[-6] - 1) * 100
        mom.setdefault(t, []).append(r5)
        if R["max_mcap_eok"] and mcap.get(code, 0) > R["max_mcap_eok"]:
            continue
        v = df["value"].iloc[-1] / 1e8
        chg = (c.iloc[-1] / c.iloc[-2] - 1) * 100
        avg = df["value"].iloc[-21:-1].mean() / 1e8
        vx = v / max(avg, 1e-9)
        if chg >= R["min_chg"] and v >= R["min_value_eok"] and vx >= R["min_vx"]:
            rows.append({"code": code, "theme": t, "value": v, "excess": v - avg, "chg": chg, "vx": vx, "r5": r5})
    if not rows:
        return []
    d = pd.DataFrame(rows)
    out = []
    for t, g in d.groupby("theme"):
        if len(g) < R["min_members"]:
            continue
        g = g.sort_values("value", ascending=False)
        us = bool(us_hot and t in us_hot)
        m5 = pd.Series(mom.get(t, [0]))
        hot5 = int((m5 >= 10).sum())            # 테마 안에서 5일 +10% 넘은 종목 수 = 며칠째 강한지
        sc = (len(g) * 2 + math.log1p(max(g["excess"].sum(), 0)) + g["chg"].median() * 0.3
              + hot5 * 1.0 + m5.median() * 0.2 + (3 if us else 0))
        out.append({"theme": t, "score": sc, "n": len(g), "value": g["value"].sum(), "chg": g["chg"].median(),
                    "hot5": hot5, "us": us, "members": g.to_dict("records")})
    out.sort(key=lambda x: -x["score"])
    return out[: R["top_themes"]]


def chart_check(df: pd.DataFrame, wk: pd.DataFrame | None, rules: dict | None = None,
                df_long: pd.DataFrame | None = None, mo: pd.DataFrame | None = None) -> dict:
    """일봉 추세 + 채널선(마스 상승채널 or SJ2 실선) 지지/저항 + 윗꼬리·상한가 경고 → 점수와 메모."""
    R = {**DT, **(rules or {})}
    tr_txt, tr_ok = trend_daily(df)
    ch = channel_lines(df_long if df_long is not None else df, wk, mo)
    c = ch["close"]
    notes, pts = [tr_txt, ch["rg"]["mode"].split(" (")[0]], (2 if tr_ok else 0)
    sup = (ch["sup"][1], ch["sup"][0]) if ch["sup"] else None
    res = (ch["res"][1], ch["res"][0]) if ch["res"] else None
    lv = {"lines": ch["lines"]}
    if ch["pos"]["st"] == "mid":
        notes.append("중앙 점선 위치 — 지지 약함")
        pts -= 1
    if ch["pos"].get("rej"):
        notes.append(f"{ch['pos']['rej'][0]} 저항 맞고 밀림")
        pts -= 1
    if res:
        room = (res[0] / c - 1) * 100
        if room < R["target"]:
            notes.append(f"바로 위 저항 {res[0]:,.0f}(+{room:.1f}%) — 돌파 확인 후")
            pts -= 1.5
        else:
            notes.append(f"저항 {res[0]:,.0f}까지 +{room:.1f}% 여유")
            pts += 0.5
    if sup:
        gap = (1 - sup[0] / c) * 100
        if gap <= 3:
            notes.append(f"지지 {sup[0]:,.0f}(-{gap:.1f}%) 바로 아래 ✔")
            pts += 1
    # 리딩방 픽 공통점(2026-11 분석): 최근 5일 +5% 이상 강세 + 60일 고점 -15% 이내
    if len(df) >= 62:
        r5 = (c / df["close"].iloc[-6] - 1) * 100
        hi60 = df["high"].iloc[-61:-1].max()
        to_hi = (c / hi60 - 1) * 100 if hi60 else -99
        if r5 >= R.get("lead_r5", 5.0) and to_hi >= -R.get("lead_hi", 15.0):
            notes.append(f"리딩방형 ✔ (5일 {r5:+.0f}%, 60일 고점 {to_hi:+.0f}%)")
            pts += 1
    h, l, o = df["high"].iloc[-1], df["low"].iloc[-1], df["open"].iloc[-1]
    if h > l and (h - max(o, c)) / (h - l) > 0.5:
        notes.append("전일 긴 윗꼬리 — 매도 물량 주의")
        pts -= 1
    if c / df["close"].iloc[-2] - 1 >= 0.29:
        notes.append("전일 상한가 — 시초 변동 큼")
    return {"pts": pts, "trend": tr_ok, "notes": notes, "sup": sup, "res": res, "lines": lv["lines"], "close": c,
            "ch": ch}


def jump_cands(hist, stocks, themes, rules=None) -> list[dict]:
    """상따·눌림 후보: 전일 +20%↑ 소형주(시총 상한 안), 대금 100억↑. 상한가(+29%)는 '상따', 나머지는 '눌림'."""
    R = {**DT, **(rules or {})}
    th = themes.drop_duplicates("code").set_index("code")["theme"]
    mcap = stocks["시가총액"] if "시가총액" in stocks.columns else pd.Series(dtype=float)
    out = []
    for code, df in hist.items():
        if len(df) < 22:
            continue
        c, o = df["close"].iloc[-1], df["open"].iloc[-1]
        chg = (c / df["close"].iloc[-2] - 1) * 100
        v = df["value"].iloc[-1] / 1e8
        if chg < R["jump_chg"] or v < R["min_value_eok"] or (R["max_mcap_eok"] and mcap.get(code, 0) > R["max_mcap_eok"]):
            continue
        out.append({"code": code, "theme": th.get(code, "기타"), "chg": chg, "value": v, "close": c, "open": o,
                    "limit": bool(chg >= 29.0)})
    out.sort(key=lambda x: (-x["limit"], -x["value"]))
    return out[: R["jump_n"]]


def build_picks(client, hist, stocks, themes, us_hot=None, rules=None, weekly=True, multi=None) -> dict:
    R = {**DT, **(rules or {})}
    cap = (rules or {}).get("max_price", 0) or 0
    tops = inflow_themes(hist, stocks, themes, us_hot, R)
    top_names = {t["theme"] for t in tops}
    picks = []
    for ti, t in enumerate(tops):
        k = 0
        if multi:   # 상위 테마 여러 개에 걸친 종목을 앞으로 (보안+AI 등)
            for m in t["members"]:
                m["overlap"] = sorted(multi.get(m["code"], set()) & top_names)
            t["members"].sort(key=lambda m: -m["value"] * (1 + R["overlap_bonus"] * max(len(m["overlap"]) - 1, 0)))
        for m in t["members"]:
            if k >= R["per_theme"]:
                break
            df = hist[m["code"]]
            if cap and df["close"].iloc[-1] > cap:
                continue
            wk = weekly_hist(client, m["code"]) if weekly else None
            cc = chart_check(df, wk, R, daily_long(client, m["code"], df) if weekly else None,
                             monthly_hist(client, m["code"]) if weekly else None)
            role = "대장" if k == 0 else "2등"
            c = cc["close"]
            picks.append({
                "code": m["code"], "name": stocks.loc[m["code"], "name"] if m["code"] in stocks.index else m["code"],
                "theme": t["theme"], "theme_rank": ti + 1, "role": role, "us": t["us"],
                "prev_close": c, "value": m["value"], "chg": m["chg"], "vx": m["vx"],
                "pts": cc["pts"], "trend": cc["trend"], "notes": cc["notes"],
                "sup": cc["sup"][0] if cc["sup"] else None, "res": cc["res"][0] if cc["res"] else None,
                "lines": [(round(v, 2), n) for v, n in cc["lines"] if 0.85 * c < v < 1.2 * c]
                         + [(float(df["high"].iloc[-1]), "전일 고가"), (float(df["low"].iloc[-1]), "전일 저가"), (c, "전일 종가")],
                "target": fit(c * (1 + R["target"] / 100), up=True), "stop": fit(c * (1 - R["stop"] / 100)),
                "overlap": m.get("overlap", []),
            })
            k += 1
    have = {p["code"] for p in picks}
    for j in jump_cands(hist, stocks, themes, R):
        if j["code"] in have:
            continue
        df = hist[j["code"]]
        cc = chart_check(df, None, R, None)
        c = j["close"]
        mid = fit((j["open"] + c) / 2)                       # 큰 양봉 몸통 절반 = 눌림 지정가
        role = "상따" if j["limit"] else "눌림"
        buy = c if j["limit"] else mid
        picks.append({
            "code": j["code"], "name": stocks.loc[j["code"], "name"] if j["code"] in stocks.index else j["code"],
            "theme": j["theme"], "theme_rank": 0, "role": role, "us": False, "jump": True,
            "prev_close": c, "value": j["value"], "chg": j["chg"], "vx": 0,
            "pts": cc["pts"], "trend": cc["trend"], "notes": cc["notes"],
            "sup": cc["sup"][0] if cc["sup"] else None, "res": cc["res"][0] if cc["res"] else None,
            "lines": [(round(v, 2), n) for v, n in cc["lines"] if 0.85 * c < v < 1.2 * c] + [(mid, "몸통 절반")],
            "buy": buy, "target": fit(buy * 1.05, up=True), "target2": fit(buy * 1.10, up=True),
            "stop": fit(buy * 0.97), "overlap": [],
        })
    return {"themes": [{k: v for k, v in t.items() if k != "members"} for t in tops], "picks": picks}


def gap_plan(p: dict, exp_price: float | None, rules=None) -> str:
    R = {**DT, **(rules or {})}
    if not exp_price:
        return "예상체결 없음 — 9:05 이후 1분봉 눌림 신호 대기"
    gap = (exp_price / p["prev_close"] - 1) * 100
    s = f"KRX 예상체결 {exp_price:,.0f}원({gap:+.1f}%) — "
    if gap >= R["gap_chase"]:
        return s + "갭 과다, 추격 금지 (첫 눌림이 VWAP까지 와도 소량만)"
    if gap >= 5:
        return s + "강한 갭 — 시초 고점 위험, 9:05 이후 VWAP 눌림만"
    if gap <= -3:
        return s + "약세 시작 — 전일 종가 회복(돌파) 확인 후"
    tail = f", 저항 {p['res']:,.0f}" if p.get("res") else ""
    return s + f"정상 범위 — 1분봉 눌림 매수 신호 대기{tail}"


def telegram_text(res: dict, now_str: str, us_line: str = "", cfg: dict | None = None) -> str:
    """07:30 단타 후보 — 읽기 쉽게: 종목당 3줄. (2026-12-15 정리)
    ※ 어제 돈 몰린 테마 = '오늘 후보'일 뿐. 실제 매수 신호는 장중 실시간 테마 기준으로 따로 옴."""
    import sizing as SZ
    L = [f"🎯 단타 후보 {now_str}", "어제 돈 몰린 테마 · 가격은 전일 종가", ""]
    if us_line:
        L += [us_line, ""]
    if not res["picks"]:
        return "\n".join(L + ["어제 대금 몰린 테마 없음", "→ 장중 🔁·🔄 알림만 보세요"])
    import card as K
    R = {**DT, **(cfg or {}).get("dt", {})} if isinstance(cfg, dict) else dict(DT)
    for t in res["themes"]:
        L.append(f"🔥 {t['theme']} · {t['n']}종목 · 중앙 {t['chg']:+.1f}%" + (" · 🇺🇸동반" if t["us"] else ""))
        L.append("")
        for p in [x for x in res["picks"] if x["theme"] == t["theme"] and not x.get("jump")]:
            star = "⭐" if p["trend"] and p["pts"] >= 2 else "·"
            ov = f" 🔗{'+'.join(p['overlap'])}" if len(p.get("overlap") or []) >= 2 else ""
            ld = " 🏆주도" if p.get("leader") else ""
            L += K.card(f"{star} {p['role']} {p['name']} {p['prev_close']:,.0f} (전일 {p['chg']:+.1f}%){ov}{ld}",
                        f"장중 🟡 신호 때 (9:05~ · 갭 +{R['gap_chase']:.0f}%↑면 추격 금지)", None, None, None, False,
                        stop_note=f"신호가 −{R['stop']:g}~{R['stop_max']:g}% (지지선 아래)" + (f" · 지지 {p['sup']:,.0f}" if p["sup"] else ""),
                        tgt_note=f"신호가 +{R['target']:g}%↑" + (f" · 저항 {p['res']:,.0f}" if p["res"] else ""),
                        why=" · ".join(p["notes"][:2]))
            L.append("")
    jp = [x for x in res["picks"] if x.get("jump")]
    if jp:
        L += ["🚀 상따·눌림 후보 (전일 급등 소형주)", ""]
        for p in jp:
            if p["role"] == "상따":
                buy = f"시가 갭 0~+10%면 시가 근처 · 갭 하락하면 패스"
            else:
                buy = f"{p['buy']:,.0f}원 지정가 (어제 양봉 몸통 절반)"
            L += K.card(f"🚀 {p['role']} {p['name']} {p['prev_close']:,.0f} (전일 {p['chg']:+.1f}%) · {p['theme']}",
                        buy, p["stop"], p["target"], p["buy"], False, tgt_note=f"2차 {p['target2']:,.0f}",
                        why="상한가 다음 날 갭 노림" if p["role"] == "상따" else "급등 후 첫 눌림")
            L.append("")
    L += ["⏱ 정확한 매수가·손절가·수량은 장중 🟡 알림에", "🔁 순환 · 🔄 대장 알림도 따로 옵니다",
          "※ 규칙 기반 · 투자 권유 아님"]
    return "\n".join(L)


# ---------------------------------------------------------------- 장중 1분봉
def minute_state(m: pd.DataFrame, levels: list[float] | None = None, rules=None) -> dict:
    """1분봉 현재 상태: VWAP·이평·박스·지지 후보·신호."""
    R = {**DT, **(rules or {})}
    if m is None or len(m) < 22:
        return {"ok": False, "why": "1분봉 부족"}
    c, h, l, o, v = (m[k].to_numpy(float) for k in ("close", "high", "low", "open", "volume"))
    tp = (h + l + c) / 3
    vwap = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
    s = pd.Series(c)
    ma5, ma20 = s.rolling(5).mean().to_numpy(), s.rolling(20).mean().to_numpy()
    i = len(m) - 1
    trend = c[i] > vwap[i] and ma5[i] > ma20[i] and ma20[i] > ma20[i - 5]
    above = float((c[-20:] > vwap[-20:]).mean())
    n = R["box_n"]
    bh, bl = h[i - n:i].max(), l[i - n:i].min()
    box = (bh / bl - 1) * 100 <= R["box_pct"]
    vavg = v[max(0, i - 20):i].mean()
    sups = [("VWAP", vwap[i]), ("1분 20선", ma20[i])]
    if box:
        sups.append(("박스 하단", bl))
    for lv in levels or []:
        if lv < c[i] * 1.003:
            sups.append(("SJ2 지지", lv))
    if len(m) >= 40:
        for lv, sc, _, _ in sj2.sr_levels(m, {"sr_k": 3, "sr_sep": 0.8, "lookback": 60, "sj_pct": 0.15},
                                          touch_pct=0.2):
            if lv < c[i] * 1.003:
                sups.append(("1분 S/R", lv))
    near = R["near_pct"] / 100
    touched = [(nm, x) for nm, x in sups if l[i] <= x * (1 + near) and c[i] >= x * (1 - near / 2)]
    sig = None
    vwap_up = vwap[i] > vwap[max(0, i - 15)]          # VWAP 자체가 오르는 중 (하락하는 날 눌림 매수 방지)
    day_up = c[i] >= o[0]                             # 시가 위 (시가 아래로 무너진 날 제외)
    # 너무 오른 자리 금지 — 기본 꺼짐 (2026-12-16 사용자: 대장은 그대로 뽑기)
    stretched = (R.get("vwap_max", 0) > 0 and c[i] > vwap[i] * (1 + R["vwap_max"] / 100)) or \
                (R.get("open_max", 0) > 0 and c[i] > o[0] * (1 + R["open_max"] / 100))
    if stretched:
        pass
    elif above >= 0.7 and vwap_up and day_up and ma20[i] > ma20[i - 5] and touched and c[i] >= o[i] and c[i] > l[i]:
        nm, x = max(touched, key=lambda t: t[1])
        sig = ("눌림 매수", nm, x)
    elif box and trend and c[i] > bh and v[i] >= vavg * R["vol_x"]:
        sig = ("박스 돌파", "박스 상단", bh)
    return {"ok": True, "price": c[i], "vwap": vwap[i], "ma20": ma20[i], "trend": trend, "above": above,
            "box": (bl, bh) if box else None, "sig": sig, "time": m.index[i], "high": h[i], "low": l[i],
            "day_high": h.max(), "open": o[0]}


def plan_from_signal(st: dict, rules=None) -> dict:
    """손절 = 지지선 −0.7%, 단 진입가 −stop%(1.5) ~ −stop_max%(3) 사이로 맞춤 (2026-12-16: 너무 가까운 손절 수정)
    목표 = 진입가 +target%(3) 와 손절폭×rr_min(1.5) 중 큰 쪽."""
    R = {**DT, **(rules or {})}
    entry = st["price"]
    kind, nm, lv = st["sig"]
    near, far = entry * (1 - R["stop"] / 100), entry * (1 - R["stop_max"] / 100)
    stop = fit(min(max(lv * 0.993, far), near))
    risk = entry - stop
    target = fit(max(entry * (1 + R["target"] / 100), entry + risk * R["rr_min"]), up=True)
    return {"kind": kind, "basis": nm, "level": lv, "entry": entry, "stop": stop,
            "target": target, "time": str(st["time"])[11:16]}


def backtest_minutes(m: pd.DataFrame, levels=None, rules=None) -> list[dict]:
    """하루치 1분봉에서 신호를 순서대로 재생 → 결과(익절/손절/청산). 화면 검증용."""
    R = {**DT, **(rules or {})}
    out, pos, last_exit = [], None, -99
    for i in range(22, len(m)):
        t = m.index[i].strftime("%H%M")
        bar = m.iloc[i]
        if pos:
            if bar["low"] <= pos["stop"]:
                pos.update(exit=pos["stop"], result="손절", out=t)
            elif bar["high"] >= pos["target"]:
                pos.update(exit=pos["target"], result="익절", out=t)
            elif t >= "1510":
                pos.update(exit=bar["close"], result="청산", out=t)
            if "result" in pos:
                pos["ret"] = (pos["exit"] / pos["entry"] - 1) * 100
                out.append(pos)
                stopped = pos["result"] == "손절"
                pos, last_exit = None, i
                if stopped:
                    break
            continue
        if t < R["start"] or t > R["end"] or i - last_exit < 10 or len(out) >= R["max_signals"]:
            continue
        st = minute_state(m.iloc[: i + 1], levels, R)
        if st.get("sig"):
            pos = plan_from_signal(st, R)
    if pos:
        pos.update(exit=float(m["close"].iloc[-1]), result="보유중", out=m.index[-1].strftime("%H%M"))
        pos["ret"] = (pos["exit"] / pos["entry"] - 1) * 100
        out.append(pos)
    return out


# ---------------------------------------------------------------- 스윙 (미장 스캔과 같은 채널 규칙)
SW = {"n_cand": 40, "min_value_eok": 30, "max_loss_krw": 50000, "unit_krw": 2_000_000}


def swing_channel(client, hist: dict, stocks: pd.DataFrame, extra: list | None = None, rules=None,
                  leaders: set | None = None, bear: bool = False) -> list[dict]:
    """후보(대금 상위 + 일봉 상승추세 + extra) → 채널선 위치로 🟢 지금 / ⏳ 대기. 손절 = 실선 −2%, 목표 = 바로 위 선(최대 +15%)."""
    import us_screen as US
    R = {**DT, **(rules or {})}
    rows = []
    for code, df in hist.items():
        if len(df) < 60 or (R["max_mcap_eok"] and stocks["시가총액"].get(code, 0) > R["max_mcap_eok"] * 4):
            continue
        v20 = df["value"].tail(20).mean() / 1e8
        if v20 >= SW["min_value_eok"] and trend_daily(df)[1]:
            rows.append((v20, code))
    cands = [c for _, c in sorted(rows, reverse=True)[: SW["n_cand"]]]
    cands += [c for c in (extra or []) if c in hist and c not in cands]
    out = []
    for code in cands:
        df = hist[code]
        try:
            dl = daily_long(client, code, df)
            ch = channel_lines(dl, weekly_hist(client, code), monthly_hist(client, code))
        except Exception:
            continue
        ps = ch["pos"]
        if ps["st"] not in ("now", "wait") or (bear and ps["st"] == "now"):   # 하락장 모드면 지금 매수 보류
            continue
        e, line = ps["entry"], ps["line"]
        if len(dl) >= 200:                                                  # 200일선 아래는 안 삼
            m200 = float(dl["close"].rolling(200).mean().iloc[-1])
            if ch["close"] < m200 or e < m200:
                continue
        stop = fit(max(line[1] * (1 - US.LV["stop_below"] / 100), e * 0.92))
        cap = e * (1 + US.LV["tgt_cap"] / 100)
        tgt = fit(min(ps["res1"][1], cap) if ps["res1"] else min(e + 2 * (e - stop), cap), up=True)
        if e - stop <= 0 or (tgt - e) / (e - stop) < US.LV["rr_min"]:
            continue
        out.append({"code": code, "name": stocks.loc[code, "name"] if code in stocks.index else code,
                    "kind": ps["st"], "close": ch["close"], "entry": fit(e), "stop": stop, "target": tgt,
                    "line": line, "res1": ps["res1"], "rej": ps.get("rej"), "mode": ch["rg"]["mode"].split(" (")[0],
                    "value": df["value"].tail(20).mean() / 1e8, "leader": code in (leaders or set())})
    out.sort(key=lambda x: (x["kind"] != "now", not x["leader"], -x["value"]))
    return out[:6]


def swing_text(sw: list, cfg=None) -> str:
    if not sw:
        return ""
    import card as K
    L = ["", "📦 스윙 후보 (채널선 기준 · 마스 상승채널 or SJ2 실선)", ""]
    for i, x in enumerate(sw, 1):
        if x["kind"] == "now":
            head = f"🟢 {x['name']} {x['close']:,.0f}" + (" 🏆주도" if x.get("leader") else "")
            buy = f"{x['entry']:,.0f} 근처 (오늘) · 시가 +3% 넘으면 패스"
        else:
            head = f"⏳ {x['name']} 지금 {x['close']:,.0f} → {x['entry']:,.0f}까지 대기" + (" 🏆주도" if x.get("leader") else "") + (
                f" (↓ {x['rej'][0]} 저항 맞고 밀림)" if x.get("rej") else "")
            buy = f"{x['entry']:,.0f}원 지정가 ({x['line'][0]})"
        try:
            import sizing as SZ
            pl = SZ.make_plan(x["entry"], x["stop"], target=x["target"], rules=cfg)
            money = f"{pl['qty']:,}주 · 손절 시 −{pl['max_loss_krw']:,.0f}원 · 손익비 {pl['rr_net']:.1f}" if "risk" in pl else ""
        except Exception:
            money = ""
        L += K.card(head, buy, x["stop"], x["target"], x["entry"], False, money=money,
                    stop_note=f"{x['line'][0]} −2%", tgt_note=x["res1"][0] if x["res1"] else "",
                    why=f"{x['mode']} · {x['line'][0]} {x['line'][1]:,.0f}")
        L.append("")
    import guard as G
    L += [f"📋 스윙 규칙: {G.EXIT_RULE} · 200일선 아래 종목 제외 · 🏆 = 1·3·6개월 상승률 상위 2%"]
    return "\n".join(L)


# ---------------------------------------------------------------- 😴 급등 후 횡보 (쿨라메기 '쉬었다 뚫을 때' · 한컴위드형)
CS = {"spike": 30.0, "spike_win": 20, "rest_min": 4, "rest_max": 15, "hold": 0.85, "vol_drop": 0.5, "n": 4}


def consolidation(hist: dict, stocks: pd.DataFrame, rules=None, leaders: set | None = None) -> list[dict]:
    """최근 20일 안에 +30%↑ 급등 → 4~15일 횡보(종가가 고점 종가의 85% 위) + 거래량 절반 이하로 감소.
    매수 = 돌파 양봉 몸통 절반과 횡보 구간 저점 중 높은 쪽(지정가) · 손절 = 횡보 저점 −2% · 목표 = 급등 고점."""
    R = {**DT, **(rules or {})}
    out = []
    for code, df in hist.items():
        if len(df) < 45 or (R["max_mcap_eok"] and stocks["시가총액"].get(code, 0) > R["max_mcap_eok"] * 2):
            continue
        c, o, h, l, v = (df[k].astype(float).to_numpy() for k in ("close", "open", "high", "low", "volume"))
        n = len(c)
        w0 = n - CS["spike_win"] - CS["rest_max"]
        p = int(np.argmax(c[w0:])) + w0                     # 급등 고점(종가) 위치
        rest = n - 1 - p
        if not (CS["rest_min"] <= rest <= CS["rest_max"]):
            continue
        base = c[max(0, p - CS["spike_win"]):p].min()
        if c[p] / base - 1 < CS["spike"] / 100:
            continue
        seg = slice(p + 1, n)
        if c[seg].min() < c[p] * CS["hold"] or c[-1] > c[p] * 1.02:
            continue
        sp = slice(max(0, p - 5), p + 1)
        if v[seg].mean() > v[sp].mean() * CS["vol_drop"]:
            continue
        body = c[sp] - o[sp]
        k = int(np.argmax(body)) + max(0, p - 5)            # 돌파 양봉
        mid = (o[k] + c[k]) / 2
        rlo = l[seg].min()
        entry = fit(max(mid, rlo))
        if entry > c[-1] * 1.0:
            entry = fit(min(c[-1], max(mid, rlo)))
        stop = fit(rlo * 0.98)
        tgt = fit(h[p], up=True)
        if entry - stop <= 0 or (tgt - entry) / (entry - stop) < 1.5:
            continue
        out.append({"code": code, "name": stocks.loc[code, "name"] if code in stocks.index else code,
                    "close": c[-1], "peak": c[p], "spike": (c[p] / base - 1) * 100, "rest": rest,
                    "vol_ratio": v[seg].mean() / v[sp].mean(), "entry": entry, "stop": stop, "target": tgt,
                    "mid": mid, "rlo": rlo, "leader": code in (leaders or set()),
                    "value": df["value"].tail(20).mean() / 1e8})
    out.sort(key=lambda x: (not x["leader"], -x["value"]))
    return out[: CS["n"]]


def consol_text(cs: list, cfg=None) -> str:
    if not cs:
        return ""
    import card as K
    L = ["", "😴 급등 후 횡보 (쉬었다 다시 갈 자리)", ""]
    for x in cs:
        try:
            import sizing as SZ
            pl = SZ.make_plan(x["entry"], x["stop"], target=x["target"], rules=cfg)
            money = f"{pl['qty']:,}주 · 손절 시 −{pl['max_loss_krw']:,.0f}원 · 손익비 {pl['rr_net']:.1f}" if "risk" in pl else ""
        except Exception:
            money = ""
        L += K.card(f"😴 {x['name']} {x['close']:,.0f}" + (" 🏆주도" if x["leader"] else ""),
                    f"{x['entry']:,.0f}원 지정가 (돌파 양봉 절반 {x['mid']:,.0f} / 횡보 저점 {x['rlo']:,.0f})",
                    x["stop"], x["target"], x["entry"], False, money=money, stop_note="횡보 저점 −2%",
                    tgt_note="급등 고점", why=f"+{x['spike']:.0f}% 급등 후 {x['rest']}일 횡보 · 거래량 {x['vol_ratio'] * 100:.0f}%로 감소")
        L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- /check 국장 종목 (채널선·자리·손절·목표)
def kr_check_text(client, code: str, name: str = "") -> str:
    import us_screen as US
    t = date.today()
    d = client.daily_chart(code, (t - timedelta(days=200)).strftime("%Y%m%d"), t.strftime("%Y%m%d"))
    if d is None or d.empty:
        return f"🔎 {code}: 시세 없음"
    dl = daily_long(client, code, d)
    ch = channel_lines(dl, weekly_hist(client, code), monthly_hist(client, code))
    c, rg, ps = ch["close"], ch["rg"], ch["pos"]
    L = [f"🔎 {name or code} {c:,.0f}원 ({dl.index[-1]:%m/%d})", f"판정: {rg['mode']}", ""]
    near = sorted([(v, n, "━") for n, v in rg["solid"]] + [(v, n, "┄") for n, v in rg["mid"]], reverse=True)
    L += [f"  {k} {n}: {v:,.0f}" + ("  ← 지금" if abs(v / c - 1) < 0.01 else "") for v, n, k in near if 0.6 * c < v < 1.6 * c]
    kor = {"now": "🟢 실선 지지 자리", "wait": "⏳ 실선까지 대기", "mid": "✖ 중앙 점선(지지 약함)", "far": "✖ 지지 실선에서 멂"}
    L += ["", f"위치: {kor.get(ps['st'], ps['st'])}" + (f" · 위 {ps['rej'][0]} {ps['rej'][1]:,.0f} 저항 맞고 밀림" if ps.get("rej") else "")]
    if ps["st"] in ("now", "wait"):
        e, line = ps["entry"], ps["line"][1]
        stop = fit(max(line * 0.98, e * 0.92))
        tgt = fit(min(ps["res1"][1], e * 1.15), up=True) if ps["res1"] else None
        L += [f"🟢 매수  {fit(e):,.0f}" + (" 근처" if ps["st"] == "now" else " 지정가") + f" ({ps['line'][0]})",
              f"🛑 손절  {stop:,.0f} ({(stop / e - 1) * 100:+.1f}%)"]
        if tgt:
            L.append(f"🎯 목표  {tgt:,.0f} ({(tgt / e - 1) * 100:+.1f}%) · {ps['res1'][0]}")
    return "\n".join(L)
