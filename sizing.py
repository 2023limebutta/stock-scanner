"""📐 매매 계획 계산 — 호가 단위 손절·목표, 비용 포함 수량, 남은 장 재생(몬테카를로).

표준 라이브러리만 씁니다 (pip 설치 필요 없음). 주문은 내지 않습니다.

원본: sinkytiger/day-trader-skill-kr (MIT, Copyright (c) 2026 Jake Schincariol,
      Copyright (c) 2026 sinkytiger) 의 krcommon/krx.py, trader-kr-budget/size.py,
      trader-kr-timemachine/timemachine.py 계산 방식을 stock_scanner 용으로 옮겨 줄였습니다.

rules.json 에 넣을 수 있는 값 (없으면 기본값):
    "sizing": {
        "max_loss": 50000,        # 한 거래 최대 손실(원, 비용 포함)
        "unit": 3000000,          # 한 종목 최대 매수 금액(원) — 장부의 건당 금액과 같게
        "commission": 0.00015,    # 매수·매도 수수료율 (내 한투 계좌 값으로 바꾸기)
        "sell_tax": 0.002,        # 매도 거래세 (2026년 매도분 0.20%)
        "min_rr_net": 1.0,        # 비용 뺀 손익비가 이보다 낮으면 '거름'
        "max_cost_to_risk": 0.3,  # 손절 때 비용이 주당 위험의 30% 넘으면 '거름'
        "replays": 10000
    }
"""

import math
import random
import statistics

# ---------------------------------------------------------------- 기본값

DEFAULTS = {
    "max_loss": 50000,
    "unit": 3000000,
    "commission": 0.00015,
    "sell_tax": 0.002,
    "min_rr_net": 1.0,
    "max_cost_to_risk": 0.3,
    "replays": 10000,
}

# 2023-01-25 이후 코스피·코스닥 공통 호가 단위
TICK_TABLE = ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500))
TOP_TICK = 1000

COIN_FLIP = 0.05   # 본전 비율과 5%p 미만 차이면 '동전 던지기'
STRONG = 0.15      # 15%p 이상이면 '강하게'


def cfg_of(rules):
    c = dict(DEFAULTS)
    c.update((rules or {}).get("sizing") or {})
    return c


# ---------------------------------------------------------------- 호가 단위

def tick_size(price):
    for limit, t in TICK_TABLE:
        if price < limit:
            return t
    return TOP_TICK


def floor_tick(price):
    """호가 단위로 내림 — 매수 손절가 (진입가에서 멀어지는 쪽)."""
    t = tick_size(price)
    return int(math.floor(price / t + 1e-9) * t)


def ceil_tick(price):
    """호가 단위로 올림 — 돌파 매수 진입가."""
    t = tick_size(price)
    return int(math.ceil(price / t - 1e-9) * t)


def round_tick(price):
    """호가 단위로 반올림 — 목표가 (0.5 는 올림)."""
    t = tick_size(price)
    return int(math.floor(price / t + 0.5) * t)


def won(x):
    return "{:,}".format(int(round(x)))


# ---------------------------------------------------------------- 비용

def cost_per_share(entry, exit_price, commission, sell_tax):
    """주당 비용: 매수 수수료 + 매도 수수료 + 매도 거래세."""
    return entry * commission + exit_price * (commission + sell_tax)


# ---------------------------------------------------------------- 계획 + 수량

def make_plan(entry, stop, target=None, target_r=None, rules=None):
    """진입·손절(·목표)을 호가 단위로 맞추고, 비용 포함 최대 손실에 맞춰 수량을 정한다.

    target 을 안 주면 target_r(예: 2.0 → 2R) 로 목표가를 만든다.
    돌려주는 dict 의 ok 가 False 면 skip 에 거른 이유가 있다 (qty 는 0).
    """
    c = cfg_of(rules)
    cr, tr = float(c["commission"]), float(c["sell_tax"])
    e = ceil_tick(entry)
    s = floor_tick(stop)
    out = {"entry": e, "stop": s, "target": None, "qty": 0, "ok": False, "skip": []}
    if s >= e:
        out["skip"].append("손절가가 진입가 아래가 아님")
        return out
    risk = e - s
    if target is None:
        if not target_r:
            out["skip"].append("목표가 없음")
            return out
        target = e + risk * float(target_r)
    t = round_tick(target)
    out["target"] = t
    if t <= e:
        out["skip"].append("목표가가 진입가 위가 아님")
        return out

    cost_stop = cost_per_share(e, s, cr, tr)
    cost_tgt = cost_per_share(e, t, cr, tr)
    loss_ps = risk + cost_stop
    rr = (t - e) / risk
    rr_net = (t - e - cost_tgt) / loss_ps

    by_loss = int(math.floor(float(c["max_loss"]) / loss_ps + 1e-9))
    by_unit = int(math.floor(float(c["unit"]) / (e * (1 + cr)) + 1e-9))
    qty = max(0, min(by_loss, by_unit))

    out.update({
        "risk": risk, "risk_pct": risk / e * 100,
        "cost_stop": cost_stop, "cost_to_risk": cost_stop / risk,
        "rr": round(rr, 2), "rr_net": round(rr_net, 2),
        "qty": qty, "limited_by": "최대 손실" if by_loss <= by_unit else "종목 한도",
        "amount": qty * e,
        "max_loss_krw": qty * loss_ps,
        "gain_krw": qty * (t - e - cost_tgt),
    })
    if qty == 0:
        out["skip"].append("손절이 너무 멀어 1주도 못 삼")
    if rr_net < float(c["min_rr_net"]):
        out["skip"].append("비용 뺀 손익비 %.2f < %.2f" % (rr_net, float(c["min_rr_net"])))
    if out["cost_to_risk"] > float(c["max_cost_to_risk"]):
        out["skip"].append("손절 비용이 위험의 %.0f%% (손절폭이 너무 좁음)" % (out["cost_to_risk"] * 100))
    out["ok"] = not out["skip"]
    return out


# ---------------------------------------------------------------- 남은 장 재생

def build_pool(sessions):
    """sessions: [[{o,h,l,c}, ...같은 하루 5분봉 순서대로], ...] (온전한 거래일만).
    봉 자리마다 '직전 봉 종가 대비 비율'을 모은다."""
    n = min(len(s) for s in sessions)
    pool = [[] for _ in range(n)]
    for bars in sessions:
        for i in range(1, n):
            pc = float(bars[i - 1]["c"])
            if pc <= 0:
                continue
            b = bars[i]
            pool[i].append((b["h"] / pc, b["l"] / pc, b["c"] / pc))
    return pool


def replay(sessions, plan, k, replays=None, seed=19, window=2, rules=None):
    """진입 봉 자리 k 다음부터 장 끝까지 replays 번 돌려, 목표·손절 중 먼저 닿는 쪽을 센다.

    한 봉 안에서 손절을 먼저 본다(둘 다 닿으면 손절로 셈 — 보수적).
    최근 거래일로 만든 모의일 뿐 예측이 아니다.
    """
    c = cfg_of(rules)
    replays = int(replays or c["replays"])
    if len(sessions) < 20:
        return {"error": "온전한 거래일이 %d일뿐입니다 (20일 이상 필요)" % len(sessions)}
    pool = build_pool(sessions)
    last = len(pool) - 1
    if k >= last:
        return {"error": "남은 봉이 없습니다"}
    e, s, t = plan["entry"], plan["stop"], plan["target"]
    risk = e - s
    cr, tr = float(c["commission"]), float(c["sell_tax"])
    rng = random.Random(seed)
    cnt = {"target": 0, "stop": 0, "close": 0}
    rn = []
    for _ in range(replays):
        px = float(e)
        res = None
        for i in range(k + 1, last + 1):
            j = i if window == 0 else min(last, max(1, i + rng.randint(-window, window)))
            h, l, cl = rng.choice(pool[j])
            if l * px <= s:
                res = "stop"
                break
            if h * px >= t:
                res = "target"
                break
            px *= cl
        res = res or "close"
        cnt[res] += 1
        exitp = t if res == "target" else s if res == "stop" else px
        rn.append((exitp - e - cost_per_share(e, exitp, cr, tr)) / risk)
    pt, ps = cnt["target"] / replays, cnt["stop"] / replays
    r = (t - e) / risk
    out = {"replays": replays, "p_target": pt, "p_stop": ps, "p_close": cnt["close"] / replays,
           "avg_r_net": round(statistics.mean(rn), 3), "days": len(sessions)}
    out["verdict"], out["lean"] = verdict(pt, ps, r)
    return out


def verdict(pt, ps, r):
    """한쪽에 닿은 재생 중 목표 비율을, 그 손익비의 본전 비율 1/(1+R) 과 비교한다."""
    if pt + ps <= 0:
        return "장 끝까지 어느 쪽에도 안 닿음", 0.0
    share, even = pt / (pt + ps), 1.0 / (1.0 + r)
    d = share - even
    if abs(d) < COIN_FLIP:
        head = "동전 던지기" if abs(r - 1) < 0.01 else "본전 근처"
    elif abs(d) < STRONG:
        head = "목표 쪽" if d > 0 else "손절 쪽"
    else:
        head = "목표 쪽 강함" if d > 0 else "손절 쪽 강함"
    return head, d


# ---------------------------------------------------------------- 텔레그램 한 덩어리

def plan_text(name, plan, sim=None):
    """후보 하나를 텔레그램 메시지 몇 줄로."""
    if plan.get("target") is None or "risk" not in plan:
        return "· %s: 계산 불가 — %s" % (name, ", ".join(plan["skip"]))
    head = "✔" if plan["ok"] else "✖ 거름"
    lines = [
        "%s %s" % (head, name),
        "  진입 %s · 손절 %s (-%.1f%%) · 목표 %s" % (
            won(plan["entry"]), won(plan["stop"]), plan["risk_pct"], won(plan["target"])),
        "  손익비 %.2f (비용 뺀 %.2f) · %s주 ≈ %s원 [%s]" % (
            plan["rr"], plan["rr_net"], won(plan["qty"]), won(plan["amount"]), plan["limited_by"]),
        "  손절 시 -%s원 / 목표 시 %s%s원 (수수료·세금 포함)" % (
            won(plan["max_loss_krw"]), "+" if plan["gain_krw"] >= 0 else "", won(plan["gain_krw"])),
    ]
    if sim and "error" not in sim:
        lines.append("  🎲 %s회 재생: 목표 %.0f%% · 손절 %.0f%% · 장끝 %.0f%% → %s" % (
            won(sim["replays"]), sim["p_target"] * 100, sim["p_stop"] * 100,
            sim["p_close"] * 100, sim["verdict"]))
        if sim["verdict"] in ("동전 던지기", "본전 근처") or sim["lean"] < 0:
            lines.append("  ⚠ 재생 결과가 유리하지 않음 — 거르는 쪽을 권함")
    elif sim:
        lines.append("  🎲 재생 생략: %s" % sim["error"])
    if plan["skip"]:
        lines.append("  사유: " + ", ".join(plan["skip"]))
    return "\n".join(lines)


def short_line(plan, rules=None):
    """기존 알림에 붙일 한 줄: 수량·금액·비용 뺀 손익비·경고."""
    c = cfg_of(rules)
    if "risk" not in plan:
        return "💰 수량 계산 불가 — " + ", ".join(plan["skip"])
    s = "💰 %s주(%s원, %s 한도) · 손익비 %.2f→비용 뺀 %.2f · 손절 시 -%s원" % (
        won(plan["qty"]), won(plan["amount"]), plan["limited_by"], plan["rr"], plan["rr_net"],
        won(plan["max_loss_krw"]))
    if plan["skip"]:
        s += "\n     ⚠ " + ", ".join(plan["skip"])
    return s
