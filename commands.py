"""텔레그램 명령어 (2026-12-18)

봇 대화방에 보내면 다음 실행 때 답함 (장중 감시가 도는 동안은 1~2분 안, 그 외엔 매시 실행 때):
  /check 005930        → 국장 종목 채널선·자리·손절·목표
  /check AVGO CPRT     → 미장 종목 마스·SJ2 레벨
  /help                → 사용법
※ 설정된 내 대화방(chat id)에서 온 메시지만 처리 (다른 사람 명령은 무시)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HELP = ("🤖 명령어\n/check 005930 → 국장 종목 채널선·자리\n/check AVGO → 미장 종목 레벨\n"
        "(여러 개는 띄어쓰기로 · 장중엔 1~2분, 그 외엔 다음 매시 실행 때 답함)")


def _name(code: str, data_dir: Path) -> str:
    try:
        from master import load_master
        stk, _ = load_master(data_dir)
        return str(stk.loc[code, "name"]) if code in stk.index else code
    except Exception:
        return code


def process(client, tok: str, chat: str, data_dir, log=print) -> int:
    import telegram
    data_dir = Path(data_dir)
    p = data_dir / "tg_offset.json"
    try:
        off = json.loads(p.read_text()).get("offset", 0) if p.exists() else 0
    except Exception:
        off = 0
    try:
        # offset을 서버에 넘기면 이전 메시지가 지워져 리딩방 오더(orders.py)가 못 읽음 → 전부 받고 여기서 거름
        ups = [u for u in telegram.get_updates(tok, 0) if u.get("update_id", 0) >= off]
    except Exception as e:
        log("명령어 확인 실패", e)
        return 0
    n = 0
    for u in ups:
        off = max(off, u.get("update_id", 0) + 1)
        msg = u.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != str(chat).strip():
            continue                                  # 내 대화방 아닌 곳은 무시
        txt = (msg.get("text") or "").strip()
        if re.match(r"^/?help", txt, re.I) or txt in ("/start", "도움말"):
            telegram.send(tok, chat, HELP)
            n += 1
            continue
        m = re.match(r"^/?(check|체크|확인)\s+(.+)$", txt, re.I)
        if not m:
            continue
        for sym in m.group(2).replace(",", " ").split()[:5]:
            try:
                if re.fullmatch(r"\d{6}", sym):
                    import daytrade as D
                    out = D.kr_check_text(client, sym, _name(sym, data_dir))
                else:
                    import us_screen as US
                    out = US.check_text(client, sym.upper())
            except Exception as e:
                out = f"🔎 {sym} 확인 실패: {str(e)[:80]}"
            telegram.send(tok, chat, out)
            n += 1
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"offset": off}))
    return n
