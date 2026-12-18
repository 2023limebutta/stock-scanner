"""텔레그램 봇으로 메시지 보내기."""
from __future__ import annotations

import requests

API = "https://api.telegram.org/bot{}/{}"


def send(token: str, chat_id: str, text: str) -> None:
    token, chat_id = token.strip(), str(chat_id).strip()
    chunks, cur = [], ""
    for line in text.split("\n"):  # 텔레그램 한 메시지 최대 4096자
        if len(cur) + len(line) + 1 > 3900:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks.append(cur)
    for c in chunks:
        r = requests.post(API.format(token, "sendMessage"),
                          json={"chat_id": chat_id, "text": c, "disable_web_page_preview": True}, timeout=20)
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"텔레그램 전송 실패: {j.get('description')}")


def find_chat_id(token: str) -> str | None:
    """봇에게 아무 메시지나 보낸 뒤 호출하면 내 chat id를 찾아줌."""
    r = requests.get(API.format(token.strip(), "getUpdates"), timeout=20).json()
    if not r.get("ok"):
        raise RuntimeError(f"봇 토큰 확인 실패: {r.get('description')}")
    for u in reversed(r.get("result", [])):
        msg = u.get("message") or u.get("channel_post") or {}
        if msg.get("chat", {}).get("id"):
            return str(msg["chat"]["id"])
    return None


def send_file(token: str, chat_id: str, filename: str, data: bytes, caption: str = "") -> None:
    """파일(엑셀용 CSV 등)을 대화방에 첨부로 보냄."""
    if not data:
        return
    r = requests.post(API.format(token.strip(), "sendDocument"),
                      data={"chat_id": str(chat_id).strip(), "caption": caption[:1000]},
                      files={"document": (filename, data)}, timeout=60)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"텔레그램 파일 전송 실패: {j.get('description')}")


def get_updates(token: str, offset: int = 0) -> list:
    """봇이 받은 새 메시지 (명령어 처리용)."""
    prm = {"timeout": 0}
    if offset:
        prm["offset"] = offset
    r = requests.get(API.format(token.strip(), "getUpdates"), params=prm, timeout=20).json()
    return r.get("result", []) if r.get("ok") else []
