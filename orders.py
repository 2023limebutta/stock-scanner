"""📨 리딩방 오더 읽기 — 내 봇에게 전달(Forward)하거나 붙여넣은 오더 글을 종목·가격으로 바꿉니다.

읽는 예
  하나에어로 7,780매수 8,399매도
           or 신고가11,300            ← 들여쓴 줄 / or 로 시작하는 줄은 윗줄 종목에 붙음
  한국전자인증 4,365언급 익절프리, 4,235이탈컷
  한진칼우 76,414 반등없을시 컷
  지니언스 종베 70,700부터 분할매도

숫자 뒤(다음 숫자 전까지)에 오는 말로 구분합니다.
  매수 → 매수가 · 매도/분할매도/익절 → 매도가 · 컷/이탈/손절 → 컷 · 언급 → 기준가(참고)
  숫자 앞에 '신고가'가 붙으면 매도가
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
NUM = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d{3,})(?![\d,])")
KEYWORDS = ("매수", "매도", "컷", "이탈", "손절", "익절", "언급")


def _kind(after: str, before: str) -> str | None:
    a = after[:14]
    if re.search(r"컷|이탈|손절", a):
        return "cut"
    if "매수" in a:
        return "buy"
    if "언급" in a:
        return "ref"
    if re.search(r"매도|익절", a):
        return "sell"
    if before.rstrip().endswith("신고가"):
        return "sell"
    return None


def _match_name(head: str, names: dict[str, str]) -> tuple[str, str] | None:
    """줄 맨 앞 글자로 종목 찾기. 정확히 같으면 우선, 아니면 가장 긴 접두 일치."""
    h = re.split(r"[\s(\d]", head.strip(), maxsplit=1)[0]
    if h in names:
        return h, names[h]
    best = None
    for nm in names:
        if head.strip().startswith(nm) and (best is None or len(nm) > len(best)):
            best = nm
    return (best, names[best]) if best else None


def parse(text: str, stocks) -> list[dict]:
    """stocks: index=code, column 'name' (master). → [{name, code, buy, sells[], cut, ref, raw}]"""
    names = {str(n): str(c) for c, n in stocks["name"].items()}
    out: list[dict] = []
    cur = None
    for line in text.splitlines():
        if not line.strip() or not NUM.search(line):
            continue
        cont = line[:1].isspace() or line.strip().lower().startswith("or")
        hit = None if cont else _match_name(line, names)
        if hit:
            cur = {"name": hit[0], "code": hit[1], "buy": None, "sells": [], "cut": None, "ref": None,
                   "raw": line.strip(), "cash_only": "신용" not in line}
            out.append(cur)
            body = line.strip()[len(hit[0]):]
        elif cur is not None and cont:
            cur["raw"] += " / " + line.strip()
            body = line
        else:
            continue
        ms = list(NUM.finditer(body))
        for i, mt in enumerate(ms):
            v = float(mt.group(1).replace(",", ""))
            nxt = ms[i + 1].start() if i + 1 < len(ms) else len(body)
            k = _kind(body[mt.end():nxt], body[:mt.start()])
            if k is None and not any(w in body for w in KEYWORDS):
                continue
            if k == "buy" and cur["buy"] is None:
                cur["buy"] = v
            elif k == "sell":
                cur["sells"].append(v)
            elif k == "cut":
                cur["cut"] = v
            elif k == "ref":
                cur["ref"] = v
    return [o for o in out if o["buy"] or o["sells"] or o["cut"]]


def describe(o: dict) -> str:
    p = []
    if o["buy"]:
        p.append(f"매수 {o['buy']:,.0f}")
    if o["sells"]:
        p.append("매도 " + " / ".join(f"{s:,.0f}" for s in o["sells"]))
    if o["cut"]:
        p.append(f"컷 {o['cut']:,.0f}")
    if o["ref"]:
        p.append(f"기준 {o['ref']:,.0f}")
    if o["buy"] and o["sells"]:
        p.append(f"목표 {(o['sells'][0] / o['buy'] - 1) * 100:+.1f}%")
    if o["buy"] and o["cut"]:
        p.append(f"손절 {(o['cut'] / o['buy'] - 1) * 100:+.1f}%")
    elif o["buy"]:
        p.append("⚠ 컷 없음 — 기본 -3%로 계산")
    return f"{o['name']}: " + " · ".join(p)


def fetch_from_bot(token: str, chat_id: str, hours: float = 20) -> str:
    """최근 N시간 동안 내가 봇에게 보낸(전달한) 글 중 오더처럼 보이는 것을 합쳐서 반환."""
    r = requests.get(f"https://api.telegram.org/bot{token.strip()}/getUpdates", timeout=20).json()
    if not r.get("ok"):
        return ""
    since = datetime.now(KST) - timedelta(hours=hours)
    texts = []
    for u in r.get("result", []):
        msg = u.get("message") or u.get("channel_post") or {}
        if str(msg.get("chat", {}).get("id")) != str(chat_id).strip():
            continue
        if datetime.fromtimestamp(msg.get("date", 0), KST) < since:
            continue
        t = msg.get("text") or msg.get("caption") or ""
        if NUM.search(t) and any(w in t for w in KEYWORDS):
            texts.append(t)
    return "\n".join(texts)


class Watch:
    """오더 1건 장중 감시. step(bar) → 보낼 알림 문구 목록."""

    def __init__(self, o: dict, default_stop: float = 3.0):
        self.o = o
        self.entry = None          # (HH:MM, 가격)
        self.sent = set()
        self.default_stop = default_stop
        self.holding = not o["buy"]  # 매수가 없는 오더(매도·컷만)는 '보유 중' 가정
        self.breakout = None       # 매수가가 시가보다 위면 '돌파 매수'(고가가 닿을 때), 아래면 '눌림 매수'

    def step(self, t: str, bar) -> list[str]:
        o, msgs = self.o, []
        lo, hi = float(bar["low"]), float(bar["high"])
        if o["buy"] and self.entry is None:
            if self.breakout is None:
                self.breakout = float(bar["open"]) < o["buy"]
            if (hi >= o["buy"]) if self.breakout else (lo <= o["buy"]):
                self.entry = (t, o["buy"])
                self.holding = True
                tail = ""
                if o["sells"]:
                    tail += f" → 매도 {o['sells'][0]:,.0f}"
                tail += f" / 컷 {o['cut']:,.0f}" if o["cut"] else f" / 컷 없음(기본 -{self.default_stop:g}% "\
                    f"{o['buy'] * (1 - self.default_stop / 100):,.0f})"
                kind = "돌파" if self.breakout else "눌림"
                msgs.append(f"📥 {t} [{o['name']}] 오더 매수가 {o['buy']:,.0f} 도달({kind}){tail}")
            return msgs
        if not self.holding:
            return msgs
        for i, s in enumerate(o["sells"]):
            if hi >= s and ("s", i) not in self.sent:
                self.sent.add(("s", i))
                gain = f" ({(s / o['buy'] - 1) * 100:+.1f}%)" if o["buy"] else ""
                msgs.append(f"✅ {t} [{o['name']}] 오더 {i + 1}차 매도가 {s:,.0f} 도달{gain}")
        if o["cut"] and lo <= o["cut"] and "cut" not in self.sent:
            self.sent.add("cut")
            msgs.append(f"🛑 {t} [{o['name']}] 컷 {o['cut']:,.0f} 이탈")
        return msgs
