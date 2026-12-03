"""STEP 2 · 종목 분석 (규칙 기반). AI 없이 점수표로 판정합니다.

판정은 투자 권유가 아니라 '조건 점검표'입니다. 근거 항목을 같이 보여 주므로
어느 규칙 때문에 그 결론이 나왔는지 확인하고 본인이 판단하세요.
"""
from __future__ import annotations

import pandas as pd

from signals import add_indicators, signal_frame

WARN_CODES = {"01": "투자주의", "02": "투자경고", "03": "투자위험"}


def _f(x, default=0.0):
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return default


def pct(x):
    return f"{x*100:+.1f}%"


def won(x):
    return f"{x:,.0f}원"


def verdict_from(score: int) -> str:
    if score >= 4:
        return "매수"
    if score >= 2:
        return "분할매수"
    if score >= 0:
        return "관망"
    return "회피"


def analyze(code, client, store, stocks, themes, metrics=None, dart=None):
    info = stocks.loc[code] if code in stocks.index else None
    name = info["name"] if info is not None else code
    hist = store.get(code, trading_days=260)
    if hist.empty or len(hist) < 30:
        raise ValueError(f"{name}: 일봉 데이터 부족")
    d = add_indicators(hist)
    last = d.iloc[-1]
    sf = signal_frame(hist).iloc[-1]
    p = client.price(code)
    inv = client.investor(code)
    try:
        fin = client.financial_ratio(code)
    except Exception:
        fin = pd.DataFrame()

    rep = {"code": code, "name": name, "date": str(d.index[-1].date()), "sections": []}
    flags_block = []  # 회피 강제 사유

    # ---------- 1단계 기본 정보 ----------
    mcap = _f(p.get("hts_avls"))  # 억원
    warn = WARN_CODES.get(str(p.get("mrkt_warn_cls_code", "")).zfill(2), "")
    risk = []
    if warn:
        risk.append(warn)
    if p.get("invt_caful_yn") == "Y":
        risk.append("투자유의")
    if p.get("short_over_yn") == "Y":
        risk.append("단기과열")
    if p.get("mang_issu_cls_code") == "Y":
        risk.append("관리종목")
    if risk:
        flags_block.append("시장조치: " + ", ".join(risk))
    s1 = [
        ("현재가", f"{won(last['close'])} (기준일 {rep['date']})"),
        ("시장/업종", f"{info['market'] if info is not None else ''} / {p.get('bstp_kor_isnm', '')}"),
        ("시가총액", f"{mcap:,.0f}억" if mcap else "-"),
        ("PER / PBR", f"{p.get('per', '-')} / {p.get('pbr', '-')}"),
        ("시장 조치", ", ".join(risk) if risk else "없음"),
    ]
    rep["sections"].append(("1단계. 기본 정보", s1, "시장 조치 종목은 변동성·매매 제한 위험이 큼." if risk else "특이 조치 없음."))

    # ---------- 2단계 공시·재료 ----------
    disc = pd.DataFrame()
    if dart is not None and dart.enabled:
        try:
            disc = dart.recent(code, 90)
        except Exception as e:
            s2 = [("DART", f"조회 실패: {e}")]
        else:
            neg = disc[disc["구분"] == "주의"] if not disc.empty else disc
            posd = disc[disc["구분"] == "호재성"] if not disc.empty else disc
            s2 = [("최근 3개월 공시 수", f"{len(disc)}건"),
                  ("주의 공시", ", ".join(neg["공시"].head(4)) if len(neg) else "없음"),
                  ("호재성 공시", ", ".join(posd["공시"].head(4)) if len(posd) else "없음")]
    else:
        s2 = [("DART", "키 미입력 — 설정에서 DART 키를 넣으면 공시를 자동 점검합니다.")]
    neg_n = int((disc["구분"] == "주의").sum()) if not disc.empty else 0
    pos_n = int((disc["구분"] == "호재성").sum()) if not disc.empty else 0
    s2_txt = ("희석·지배구조 관련 주의 공시가 있어 재료보다 리스크 확인이 먼저."
              if neg_n else "호재성 공시 확인됨 — 이미 주가에 반영됐는지 체크." if pos_n
              else "눈에 띄는 공시 재료 없음 — 상승 원인이 테마/수급일 가능성.")
    rep["sections"].append(("2단계. 최근 공시 및 재료", s2, s2_txt))
    rep["disclosures"] = disc

    # ---------- 3단계 테마·동종업계 ----------
    my_th = themes[themes["code"] == code]["theme"].tolist()
    th_lines, lead_in, th_avgs = [], [], []
    if metrics is not None and len(my_th):
        for t in my_th[:6]:
            mem = [c for c in themes[themes["theme"] == t]["code"] if c in metrics.index]
            if len(mem) < 2:
                continue
            mm = metrics.loc[mem]
            score = mm["ret5"].rank(pct=True) + mm["value5"].rank(pct=True)
            is_lead = score.idxmax() == code
            th_avgs.append(mm["ret5"].mean())
            if is_lead:
                lead_in.append(t)
            th_lines.append((f"[{t}]", f"테마 5일 평균 {pct(mm['ret5'].mean())}, 상승 비중 {(mm['ret5']>0).mean()*100:.0f}%"
                                         + (" · 대장주" if is_lead else "")))
    sub = themes.loc[themes["code"] == code, "sub"].tolist() if "sub" in themes else []
    src = themes.loc[themes["code"] == code, "source"].tolist() if "source" in themes else []
    s3 = [("대표 테마(주력 사업)", (my_th[0] + (" · 직접 수정" if src and src[0] == "수정" else "")) if my_th else "분류 없음"),
          ("세부 테마(한투)", sub[0] if sub and sub[0] else "-")] + th_lines
    if metrics is None:
        s3.append(("참고", "STEP 1 검색을 먼저 돌리면 테마 강도·대장주 여부가 같이 나옵니다."))
    hot_theme = any(a >= 0.05 for a in th_avgs)
    s3_txt = ("테마 내 대장주 — 테마가 꺾이면 가장 먼저 흔들릴 수도 있음." if lead_in
              else "테마는 강하나 이 종목은 후발/수혜주 성격." if hot_theme
              else "테마 동반 상승이 약함 — 개별 재료 확인 필요.")
    rep["sections"].append(("3단계. 연관 테마 및 동종업계 흐름", s3, s3_txt))

    # ---------- 4단계 수급 ----------
    f20 = i20 = p20 = 0.0
    if not inv.empty:
        last20 = inv.tail(20)
        f20, i20, p20 = (last20["외국인_금액"].sum(), last20["기관_금액"].sum(), last20["개인_금액"].sum())
        fq, iq = last20["외국인_수량"].sum(), last20["기관_수량"].sum()
        streak_f = _streak(inv["외국인_수량"])
        streak_i = _streak(inv["기관_수량"])
        s4 = [
            ("외국인 20일 순매수", f"{fq:+,.0f}주 ({f20/100:+,.1f}억)"),
            ("기관 20일 순매수", f"{iq:+,.0f}주 ({i20/100:+,.1f}억)"),
            ("개인 20일 순매수", f"{p20/100:+,.1f}억"),
            ("연속 매매", f"외국인 {streak_f}, 기관 {streak_i}"),
            ("외국인 소진율", f"{p.get('hts_frgn_ehrt', '-')}%"),
        ]
    else:
        s4 = [("투자자별 매매", "데이터 없음")]
    if f20 > 0 and i20 > 0:
        s4_txt = "외국인·기관 동반 순매수 — 세력 유입 신호."
    elif i20 > 0 and f20 <= 0:
        s4_txt = "기관 매수 우위, 외국인은 이탈."
    elif f20 > 0 and i20 <= 0:
        s4_txt = "외국인 매수 우위, 기관은 매도."
    elif p20 > 0:
        s4_txt = "개인만 순매수 — 물량을 받아주는 구조라 수급 취약."
    else:
        s4_txt = "뚜렷한 매수 주체 없음."
    rep["sections"].append(("4단계. 외국인·기관 수급", s4, s4_txt))

    # ---------- 5단계 차트 위치 ----------
    hi52, lo52 = _f(p.get("w52_hgpr")) or d["high"].max(), _f(p.get("w52_lwpr")) or d["low"].min()
    pos52 = (last["close"] - lo52) / (hi52 - lo52) if hi52 > lo52 else 0.5
    dist20 = last["close"] / last["ma20"] - 1 if pd.notna(last["ma20"]) else 0
    box_hi = d["high"].iloc[-61:-1].max()
    box_lo = d["low"].iloc[-61:-1].min()
    align = _align(last)
    s5 = [
        ("52주 고/저", f"{won(hi52)} / {won(lo52)}"),
        ("52주 범위 내 위치", f"{pos52*100:.0f}% (고점 대비 {last['close']/hi52*100:.1f}%)"),
        ("이동평균", align),
        ("20일선 이격", pct(dist20)),
        ("RSI(14)", f"{last['rsi']:.0f}" if pd.notna(last["rsi"]) else "-"),
        ("거래량", f"5일 평균이 직전 20일의 x{sf['volx']:.1f}"),
        ("최근 60일 박스", f"{won(box_lo)} ~ {won(box_hi)}" + (" → 상단 돌파" if last["close"] > box_hi else "")),
    ]
    if dist20 > 0.25:
        s5_txt = "20일선과 25% 이상 벌어진 과열 구간 — 추격보다 눌림 대기."
    elif last["close"] > box_hi:
        s5_txt = "박스 상단 돌파 — 돌파가 며칠 유지되는지가 관건."
    elif pd.notna(last["ma20"]) and last["close"] < last["ma20"]:
        s5_txt = "20일선 아래 — 단기 추세 약함."
    else:
        s5_txt = "상승 추세 유지 중."
    rep["sections"].append(("5단계. 차트상 현재 위치", s5, s5_txt))

    # ---------- 6단계 재무 ----------
    debt = roe = op_g = None
    if not fin.empty:
        f0 = fin.iloc[0]
        debt, roe, op_g = f0.get("lblt_rate"), f0.get("roe_val"), f0.get("bsop_prfi_inrt")
        s6 = [("결산", str(f0.get("stac_yymm", ""))),
              ("매출 증가율", f"{f0.get('grs', 0):.1f}%"),
              ("영업이익 증가율", f"{op_g:.1f}%"),
              ("ROE", f"{roe:.1f}%"), ("부채비율", f"{debt:.0f}%")]
        s6_txt = ("고부채 — 금리·증자 리스크." if debt and debt > 200 else
                  "적자 또는 이익 감소 — 테마 외 실적 뒷받침 약함." if (roe is not None and roe < 0) or (op_g is not None and op_g < 0)
                  else "재무 큰 문제 없음.")
    else:
        s6, s6_txt = [("재무비율", "조회 불가")], "재무 데이터 없음."
    rep["sections"].append(("6단계. 재무 체력", s6, s6_txt))

    # ---------- 7단계 판정 ----------
    def add(cond, pts, why, bucket):
        if cond:
            bucket[0] += pts
            bucket[1].append(f"{'+' if pts > 0 else ''}{pts} {why}")
    b = [0, []]
    add(f20 > 0 and i20 > 0, 2, "외국인·기관 동반 순매수", b)
    add((f20 > 0) ^ (i20 > 0), 1, "외국인/기관 중 한쪽 순매수", b)
    add(f20 <= 0 and i20 <= 0 and not inv.empty, -2, "외국인·기관 모두 순매도", b)
    add(pd.notna(last["ma60"]) and last["close"] > last["ma20"] > last["ma60"], 2, "종가>20일선>60일선 정배열", b)
    add(pd.notna(last["ma20"]) and last["close"] < last["ma20"], -1, "20일선 아래", b)
    add(sf["volx"] >= 2 and sf["ret5"] > 0, 1, "거래량 동반 상승", b)
    add(dist20 > 0.25, -2, "20일선 이격 25% 초과(과열)", b)
    add(pd.notna(last["rsi"]) and last["rsi"] > 80, -1, "RSI 80 초과", b)
    add(bool(lead_in), 1, "테마 대장주", b)
    add(neg_n > 0, -2, "주의 공시 존재", b)
    st, st_why = b
    short = verdict_from(st)
    if dist20 > 0.25 and short == "매수":
        short = "분할매수"
        st_why.append("※ 과열이라 '매수'→'분할매수'로 낮춤")

    b = [0, []]
    add(pd.notna(last["ma120"]) and last["close"] > last["ma120"] and last["ma60"] > last["ma120"], 2, "120일선 위 + 60>120 중기 상승추세", b)
    add(pd.notna(last["ma120"]) and last["close"] < last["ma120"], -1, "120일선 아래", b)
    add(debt is not None and debt > 200, -2, "부채비율 200% 초과", b)
    add(debt is not None and 100 < debt <= 200, -1, "부채비율 100~200%", b)
    add(roe is not None and roe >= 10, 1, "ROE 10% 이상", b)
    add(roe is not None and roe < 0, -1, "ROE 적자", b)
    add(op_g is not None and op_g > 0, 1, "영업이익 증가", b)
    add(op_g is not None and op_g < 0, -1, "영업이익 감소", b)
    add(f20 > 0, 1, "외국인 20일 순매수", b)
    add(pos52 > 0.9 and dist20 > 0.2, -1, "52주 고점권 급등 직후", b)
    add(neg_n > 0, -1, "주의 공시 존재", b)
    mt, mt_why = b
    mid = verdict_from(mt)

    if flags_block:
        short = mid = "회피"
        st_why.append("※ " + "; ".join(flags_block) + " → 회피 고정")
        mt_why.append("※ " + "; ".join(flags_block) + " → 회피 고정")

    ma20 = last["ma20"]
    stop = max(ma20 * 0.97, last["close"] * 0.92) if pd.notna(ma20) else last["close"] * 0.92
    plan = {
        "매수": f"진입 가능. 손절 기준 {won(stop)}(20일선 -3% 또는 -8% 중 높은 값) 종가 이탈.",
        "분할매수": (f"1/3 진입 → 20일선 {won(ma20)} 부근 눌림 시 1/3 → "
                   + (f"돌파한 박스 상단 {won(box_hi)} 위에서 3거래일 이상 버티면 1/3. "
                      if last["close"] > box_hi else f"직전 고점 {won(box_hi)} 돌파 확인 시 1/3. ")
                   + f"손절 {won(stop)}."),
        "관망": f"재검토 조건: 20일선 {won(ma20)} 위 안착 + 외국인·기관 순매수 전환.",
        "회피": "조건 개선 전까지 진입하지 않음.",
    }
    rep["short"] = {"verdict": short, "score": st, "why": st_why, "plan": plan[short]}
    rep["mid"] = {"verdict": mid, "score": mt, "why": mt_why, "plan": plan[mid] if mid != "분할매수" else
                  "중기 관점: 분할 진입, 120일선 이탈 시 비중 축소."}
    rep["chart"] = d.tail(160)
    rep["investor"] = inv
    return rep


def _streak(s: pd.Series) -> str:
    s = s[s != 0]
    if s.empty:
        return "-"
    sign = s.iloc[-1] > 0
    n = 0
    for v in reversed(s.tolist()):
        if (v > 0) == sign:
            n += 1
        else:
            break
    return f"{n}일 연속 {'순매수' if sign else '순매도'}"


def _align(r) -> str:
    if pd.isna(r.get("ma60")):
        return "데이터 부족"
    c, a, b, d = r["close"], r["ma5"], r["ma20"], r["ma60"]
    if c > a > b > d:
        return "정배열 (종가>5>20>60)"
    if c < a < b < d:
        return "역배열 (종가<5<20<60)"
    return f"혼조 (종가 {'>' if c > b else '<'} 20일선, {'>' if c > d else '<'} 60일선)"


def report_markdown(rep) -> str:
    lines = [f"# {rep['name']} ({rep['code']}) 분석 — 기준일 {rep['date']}", ""]
    for title, items, one in rep["sections"]:
        lines.append(f"## {title}")
        lines += [f"- **{k}**: {v}" for k, v in items]
        lines += [f"- *한 줄 해석*: {one}", ""]
    lines.append("## 7단계. 최종 판단 (규칙 기반)")
    for lab, key in (("단기·스윙 (1~4주)", "short"), ("중장기 (3~12개월)", "mid")):
        r = rep[key]
        lines += [f"### {lab}: **{r['verdict']}** (점수 {r['score']:+d})", f"- 실행: {r['plan']}"]
        lines += [f"- {w}" for w in r["why"]]
        lines.append("")
    lines.append("> 규칙 기반 점검표이며 투자 권유가 아닙니다. 최종 판단과 책임은 본인에게 있습니다.")
    return "\n".join(lines)
