"""평일 아침 장전 리포트를 만들어 텔레그램으로 보내는 '화면 없는' 실행 파일.

GitHub Actions(또는 아무 서버의 예약 실행)에서 돌립니다. 필요한 값은 환경변수로:
  KIS_APP_KEY, KIS_APP_SECRET, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
선택: KIS_ENV(real), DART_KEY
기준(유지선·폭발 배수·분석 종목수 등)은 앱이 자동으로 만들어 두는 rules.json 을 읽습니다.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

APP_DIR = Path(__file__).parent
sys.path.insert(0, str(APP_DIR))
KST = timezone(timedelta(hours=9))


def now():
    return datetime.now(KST)


def log(*a):
    print(f"[{now():%H:%M:%S}]", *a, flush=True)


def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, default=float), encoding="utf-8")


def pick_slot():
    """SLOT 환경변수(cron-job.org가 지정) 우선. 없으면 실행 시각으로 판단."""
    s = os.environ.get("SLOT", "").strip()
    if s:
        return s
    hm = now().hour * 100 + now().minute
    if hm < 820:
        return "0730"
    if hm < 905:
        return "0830"
    if hm >= 1535:
        return "close"
    return "flow"


def rules_cfg(data_dir=None) -> dict:
    """rules.json + 연속 손실이면 1회 최대 손실 절반 (guard.py, 장부 ledger.json 최근 10건)."""
    import guard as G
    import sizing as SZ
    cfg = _load(APP_DIR / "rules.json", {})
    book = _load((data_dir or APP_DIR / "data") / "ledger.json", [])
    sk = G.streak([b.get("own_result") for b in book if b.get("own_result") not in (None, "", "보유", "컷 없음")])
    if sk["mult"] < 1:
        cfg = dict(cfg)
        cfg["sizing"] = {**(cfg.get("sizing") or {}), "max_loss": SZ.cfg_of(cfg)["max_loss"] * sk["mult"]}
    cfg["_streak"] = sk["txt"]
    return cfg


def _money(entry, stop, target, cfg):
    """💰 줄 내용: 수량 · 손절 시 손실 · 손익비 (sizing.py). 실패하면 빈 값."""
    try:
        import sizing as SZ
        pl = SZ.make_plan(entry, stop, target=target, rules=cfg)
        if "risk" not in pl:
            return ""
        return (f"{pl['qty']:,}주 · 손절 시 −{pl['max_loss_krw']:,.0f}원 · 손익비 {pl['rr_net']:.1f}"
                + (f" ⚠{', '.join(pl['skip'])}" if pl.get("skip") else ""))
    except Exception as e:
        log("수량 계산 실패", e)
        return ""


def _size_line(plan, cfg):
    m = _money(plan["entry"], plan["stop"], plan["target"], cfg)
    return f"\n💰 {m}" if m else ""


def live_loop(client, telegram, tok, chat, saved, data_dir):
    """장중 1분봉 감시: 매수 신호 → 익절/손절/청산 알림. LIVE_END(기본 1450)까지.

    + 리딩방 오더: 전날 저녁~아침에 내 봇에게 전달한 오더 글을 읽어 매수가·매도가·컷 도달 알림
    + 끝나면 📒 장부(ledger.json)에 기록 → 손절 %별 누적 손익 + 이번 달 CSV 파일 전송
    """
    import daytrade as D
    import ledger as LG
    import orders as O
    R = {**D.DT, **(saved.get("rules") or {})}
    cfg = rules_cfg(data_dir)
    LG.LG.update(cfg.get("ledger", {}))
    end = os.environ.get("LIVE_END") or R.get("live_end", "1450")
    picks = saved["dt"]["picks"]

    # 리딩방 오더 읽기
    watches = []
    try:
        from master import load_master
        stocks, _ = load_master(data_dir)
        txt = O.fetch_from_bot(tok, chat, hours=float(cfg.get("orders_hours", 20)))
        for o in O.parse(txt, stocks):
            watches.append(O.Watch(o, default_stop=LG.LG["stops"][2] if len(LG.LG["stops"]) > 2 else 3.0))
    except Exception as e:
        log("오더 읽기 실패", e)
    if watches:
        telegram.send(tok, chat, f"📨 리딩방 오더 {len(watches)}건 감시 (매수가·매도가·컷 도달 시 알림)\n"
                      + "\n".join("· " + O.describe(w.o) for w in watches))

    if not picks and not watches:
        telegram.send(tok, chat, "📡 장중 감시: 오늘 단타 후보·오더 없음 — 감시 안 함")
        return
    st = {p["code"]: {"p": p, "pos": None, "n": 0, "last": None, "done": []} for p in picks}
    codes = list(dict.fromkeys([p["code"] for p in picks] + [w.o["code"] for w in watches]))
    mc: dict = {c: None for c in codes}       # 종목별 오늘 1분봉
    seen: dict = {id(w): "" for w in watches}  # 오더별 마지막으로 본 봉 시각
    if picks:
        telegram.send(tok, chat, f"📡 장중 1분봉 감시 시작 ({now():%H:%M}~{end[:2]}:{end[2:]}) · "
                      + ", ".join(p["name"] for p in picks))

    def hm():
        return now().strftime("%H%M")

    while hm() < "0900":
        time.sleep(15)
    # 🔄 실시간 주도주 교체: 10분마다 거래대금·상승률 순위로 지금 주도 테마의 대장을 다시 뽑아 감시 목록에 추가
    live_every = int(R.get("relive_min", 10)) * 60
    live_max = int(R.get("watch_max", 10))
    last_live = 0.0
    leaders: dict = {}
    themes_now = None
    morning = {p["theme"] for p in picks}

    hot = {"themes": None, "prev": {}}           # 지금 상위 테마(신규 진입 허용) · 직전 순위
    parked: dict = {}                            # 감시에서 빠진 종목 상태 (다시 들어와도 진입 횟수·손절 이력 유지, 장부에도 기록)

    ep_seen: dict = {}       # 🚀 장기 저항 돌파: 종목 → 월봉 장기 고점 (하루 1번만 조회)

    def ep_check(rk):
        """🚀 에피소딕 피벗: +8%↑ & 대금 평소 5배↑ 종목이 5~10년 월봉 최고가를 넘으면 알림.
        매수 = 첫 5분봉(09:00~09:04) 고가 돌파 · 손절 = 당일 저가 (책: 『시장의 마법사들』)."""
        import live_theme as LT
        if rk is None or rk.empty:
            return
        pv = themes_now[1]["전일거래대금(억)"].to_dict() if themes_now and "전일거래대금(억)" in themes_now[1].columns else {}
        frac = LT.session_frac(hm())
        for x in rk.to_dict("records"):
            code = x["code"]
            if code in ep_seen or x["chg"] < 8 or x["chg"] >= 29:
                continue
            avg = (pv.get(code, 0) * 1e8) or x.get("avg_value")      # 전일 대금 우선 (순위 API 평균 대금은 부정확)
            if not avg or x["value"] / (avg * frac) < 5:
                continue
            try:
                mo = D.monthly_hist(client, code)
                old = mo.iloc[:-1]                         # 이번 달 제외
                if len(old) < 36:
                    ep_seen[code] = None
                    continue
                hi = float(old["high"].max())
                hi_at = old["high"].idxmax()
                ep_seen[code] = hi
                if x["price"] <= hi or (now().date() - hi_at.date()).days < 365:
                    continue
                m = client.minute_today(code)
                o5 = m[m.index.strftime("%H%M") < "0905"]
                orb = float(o5["high"].max()) if len(o5) else None
                lo = float(m["low"].min()) if len(m) else None
                L = [f"🚀 {now():%H:%M} 장기 저항 돌파 · {x['name']} {x['price']:,.0f} ({x['chg']:+.1f}%)",
                     f"{hi_at:%Y-%m} 월봉 최고가 {hi:,.0f} 돌파 · 대금 평소 {x['value'] / (avg * frac):.0f}배"]
                if orb and lo:
                    far = (x["price"] / orb - 1) * 100
                    L += [f"🟢 매수  첫 5분봉 고가 {orb:,.0f} 돌파 시" + (f" (지금 {far:+.1f}% 위 · 추격 말고 {orb:,.0f} 근처 눌림 대기)" if far > 3 else ""),
                          f"🛑 손절  당일 저가 {lo:,.0f} ({(lo / orb - 1) * 100:+.1f}%)"]
                nw = news(code)
                L += nw or ["📰 오늘 공시·뉴스 못 찾음 — 호재 직접 확인 필수"]
                L.append("📌 책의 '터진 첫날' 자리 (호재가 있어야 성립)")
                telegram.send(tok, chat, "\n".join(L))
            except Exception as e:
                log("장기 돌파 확인 실패", code, e)
                ep_seen[code] = None

    mem_cache: dict = {}     # 테마 종목 목록용 채널선 (종목당 하루 1번 계산)

    def member_lines(b, k=6):
        """🔁 테마 알림에 붙일 종목 목록 — 종목당 한 줄: 가격·등락 · 자리 · 다음 저항까지 %."""
        out = []
        for i, x in enumerate(b["rows"][:k], 1):
            code, px = x["code"], float(x.get("price") or 0)
            tag, res_txt = "", ""
            try:
                if code not in mem_cache:
                    d = client.daily_chart(code, (now() - timedelta(days=200)).strftime("%Y%m%d"), now().strftime("%Y%m%d"))
                    dl = D.daily_long(client, code, d)
                    mem_cache[code] = (D.channel_lines(dl, D.weekly_hist(client, code), D.monthly_hist(client, code)), dl)
                ch, dl = mem_cache[code]
                rg = ch["rg"]
                hist_hi = float(dl["high"].iloc[:-1].max()) if len(dl) > 1 else 0
                ep = ep_seen.get(code)
                if ep and px > ep:
                    tag = "🚀장기 돌파"
                elif px and hist_hi and px >= hist_hi:
                    tag = "신고가"
                elif D.consolidation({code: dl}, themes_now[1]):
                    tag = "😴횡보"
                else:
                    import us_screen as US
                    ps = US.locate(px, rg, float(dl["high"].tail(5).max())) if rg["solid"] and px else {"st": "far"}
                    tag = {"now": f"{ps['line'][0]} 지지" if ps.get("line") else "지지",
                           "wait": f"{ps['line'][0]}까지 대기" if ps.get("line") else "대기",
                           "mid": "중앙선(지지 약함)"}.get(ps["st"], "")
                    if ps.get("rej"):
                        tag = f"{ps['rej'][0]} 저항 맞고 밀림"
                ups = sorted(v for _, v in rg["solid"] + rg["mid"] if px and v > px * 1.002)
                res_txt = f"다음 저항 {(ups[0] / px - 1) * 100:+.0f}%" if ups else "저항 없음"
            except Exception as e:
                log("테마 종목 판정 실패", code, e)
            ld = " 👑" if code == b.get("leader") else ""
            out.append(f"{i}. {x['name']}{ld} {px:,.0f} {x['chg']:+.1f}%" + "".join(f" · {t}" for t in (tag, res_txt) if t))
        return out

    def relive():
        """10분마다: 평소 대비 대금이 몰리며 오르는 테마 순위 → 1~3위 대장을 감시에 추가.
        아침 테마 우선 없음(2026-12-15). 직전보다 순위가 확 오른 테마는 🔁 순환 알림."""
        nonlocal themes_now
        import live_theme as LT
        if themes_now is None:
            from master import load_master
            from themes_map import build_primary
            from themes_map import build_all
            stk, raw = load_master(data_dir)
            themes_now = (build_primary(raw, stk), stk, build_all(raw))
        stk = themes_now[1]
        pv = stk["전일거래대금(억)"].to_dict() if "전일거래대금(억)" in stk.columns else None
        rk, _ = LT.fetch_ranks(client)
        mc_ = stk["시가총액"].to_dict() if "시가총액" in stk.columns else None
        brd = LT.board(rk, themes_now[0], top=8, hm=hm(), prev_value=pv, mcap=mc_, multi=themes_now[2],
                       rules={"chase_max": R.get("lead_max", 29.0), "max_mcap_eok": R.get("max_mcap_eok", 5000),
                              "overlap_bonus": R.get("overlap_bonus", 0.3)})
        # 외인·기관 장중 추정 순매수 가점 (테마 1~3위의 1~3등만 조회 · 2026-12-17)
        for b in brd[:3]:
            cands = [x for x in b["rows"] if LT._ok(x, {**LT.LB, "chase_max": R.get("lead_max", 29.0)})][:3]
            for x in cands:
                try:
                    import kis_client as KC
                    iv = KC.investor_estimate(client, x["code"])
                    net = (iv.get("frgn", 0) or 0) + (iv.get("orgn", 0) or 0)
                    x["inst"] = net
                    if net > 0:
                        x["power"] = x.get("power", 0) * 1.15
                except Exception:
                    pass
            lb_ = {**LT.LB, "chase_max": R.get("lead_max", 29.0)}
            b["rows"] = LT.order_rows(b["rows"], lb_)
            if b["rows"] and LT._ok(b["rows"][0], lb_):
                b["leader"] = b["rows"][0]["code"]
        ep_check(rk)
        prev = hot["prev"]
        hot["themes"] = {b["theme"] for b in brd[:5]}
        diag["top"] = [f"{b['theme']}({LT.rv_txt(b['rv']) or ''})" for b in brd[:5]]
        # 🔁 순환: 직전 10분엔 5위 밖이었는데 지금 3위 안
        if prev:
            for b in brd[:3]:
                was = prev.get(b["theme"])
                if was is None or was > 5:
                    lead = next((r for r in b["rows"] if r["code"] == b["leader"]), b["rows"][0])
                    telegram.send(tok, chat, "\n".join([
                        f"🔁 {now():%H:%M} 돈 들어오는 테마",
                        f"<{b['theme']}> {'새로 등장' if was is None else f'{was}위'} → {b['rank']}위",
                        f"대장 {lead['name']} {lead['chg']:+.1f}% · {LT.rv_txt(lead.get('rv')) or '대금 ' + format(lead['value'] / 1e8, ',.0f') + '억'}",
                        f"동반 상승 {b['n_up']}종목 · 테마 대금 {LT.rv_txt(b['rv'])}", ""] + member_lines(b)
                        + ["※ 목록은 자리 확인용 · 매수는 🟡·🟢 알림 때"]))
        hot["prev"] = {b["theme"]: b["rank"] for b in brd}
        for b in brd[:3]:
            if not b["leader"]:
                continue
            lead = next(r for r in b["rows"] if r["code"] == b["leader"])
            old = leaders.get(b["theme"])
            leaders[b["theme"]] = lead["code"]
            if lead["code"] in st:
                continue
            if len(st) >= live_max:
                free = lambda x: not x["pos"] and not x.get("pend")
                drop = next((c for c, x in st.items() if free(x) and x["p"].get("theme") not in hot["themes"]), None) \
                    or next((c for c, x in st.items() if free(x) and x["p"].get("role", "").startswith("실시간")), None)
                if not drop:
                    continue
                parked[drop] = st.pop(drop)
            if lead["code"] in parked:              # 예전에 보던 종목 → 이력 그대로 복귀 (손절 난 종목 재진입 방지)
                st[lead["code"]] = parked.pop(lead["code"])
                continue
            lines = []
            try:
                d = client.daily_chart(lead["code"], (now() - __import__("datetime").timedelta(days=200)).strftime("%Y%m%d"),
                                       now().strftime("%Y%m%d"))
                ch = D.channel_lines(D.daily_long(client, lead["code"], d), D.weekly_hist(client, lead["code"]),
                                     D.monthly_hist(client, lead["code"]))
                lines = ch["lines"]          # 마스 상승채널 선 or SJ2 실선만 (중앙 점선 제외)
                y = d[d.index.date < now().date()]
                if len(y):                   # 전날 고가·저가·종가 수평선 (2026-12-17)
                    lines = lines + [(float(y["high"].iloc[-1]), "전일 고가"), (float(y["low"].iloc[-1]), "전일 저가"),
                                     (float(y["close"].iloc[-1]), "전일 종가")]
            except Exception:
                pass
            pc = lead["price"] / (1 + lead["chg"] / 100) if lead.get("price") else None
            st[lead["code"]] = {"p": {"code": lead["code"], "name": lead["name"], "theme": b["theme"],
                                      "role": "실시간 대장", "lines": lines, "prev_close": pc},
                                "pos": None, "n": 0, "last": None, "done": []}
            if lead["code"] not in codes:
                codes.append(lead["code"])
                mc[lead["code"]] = None
            oldn = (stk.loc[old, "name"] if old in stk.index else old) if old and old != lead["code"] else ""
            others = [r for r in b["rows"] if r["code"] != lead["code"]][:2]
            telegram.send(tok, chat, "\n".join(
                [f"🔄 {now():%H:%M} <{b['theme']}> {b['rank']}위 · 대장 {'교체' if oldn else '추가'}",
                 f"{lead['name']} {lead['chg']:+.1f}%" + (f" · {LT.rv_txt(lead.get('rv'))}" if LT.rv_txt(lead.get('rv')) else "")
                 + (f" · 🔗{'+'.join(lead['overlap'])}" if len(lead.get("overlap") or []) >= 2 else "")
                 + (f"  (← {oldn})" if oldn else "")]
                + ([" · ".join(f"{r['name']} {r['chg']:+.1f}%" for r in others)] if others else [])
                + news(lead["code"]) + ["→ 눌림 오면 🟡 매수 대기 알림"]))

    why: dict = {}                 # 종목 → 지금 매수 신호가 안 나는 이유 (매시 정각 현황 보고용)
    cmd_t = {"t": 0.0}
    try:
        from dart import Dart
        dart_ = Dart(os.environ.get("DART_KEY", ""), data_dir)
    except Exception:
        dart_ = None

    def news(code, k=2):
        """오늘 공시(DART) → 뉴스(네이버) 제목 k개 — 🔄·🚀 알림에 '왜 오르는지' 붙임."""
        import close_report as CR
        day = now().strftime("%Y%m%d")
        out = []
        try:
            out += ["📑 " + t for t in CR.dart_today(dart_, code, day, k)]
        except Exception:
            pass
        if len(out) < k:
            try:
                out += ["📰 " + t[:60] for t in CR.naver_news(code, day, k - len(out))]
            except Exception:
                pass
        return out[:k]
    diag = {"hour": hm()[:2], "relive_err": "", "top": []}

    def report():
        """📊 매시 단타 감시 현황 — 신호가 왜 안 오는지 보이게 (2026-12-17)."""
        L = [f"📊 {now():%H:%M} 단타 감시 현황 · {len(st)}종목"]
        if diag["top"]:
            L.append("지금 상위 테마: " + " · ".join(diag["top"][:3]))
        if diag["relive_err"]:
            L.append(f"⚠ 실시간 대장 갱신 오류: {diag['relive_err'][:80]}")
        for c, x in list(st.items())[:10]:
            L.append(f"· {x['p']['name']} ({x['p'].get('theme', '')}) — {why.get(c, '1분봉 대기')}")
        telegram.send(tok, chat, "\n".join(L))

    while hm() < end:
        t0 = time.time()
        if time.time() - cmd_t["t"] >= 90:          # 텔레그램 /check 명령어
            cmd_t["t"] = time.time()
            try:
                import commands as CMD
                CMD.process(client, tok, chat, data_dir, log)
            except Exception as e:
                log("명령어 처리 실패", e)
        if hm()[:2] != diag["hour"] and hm() >= "1000":
            diag["hour"] = hm()[:2]
            try:
                report()
            except Exception as e:
                log("현황 보고 실패", e)
        if hm() >= "0905" and time.time() - last_live >= live_every:
            last_live = time.time()
            try:
                relive()
                diag["relive_err"] = ""
            except Exception as e:
                log("실시간 주도주 갱신 실패", e)
                diag["relive_err"] = f"{type(e).__name__}: {e}"
        for code in codes:
            try:
                if mc[code] is None:
                    mc[code] = client.minute_today(code, now().strftime("%H%M%S"))
                else:
                    new = client.minute_chart(code, now().strftime("%H%M%S"))
                    m2 = pd.concat([mc[code], new])
                    mc[code] = m2[~m2.index.duplicated(keep="last")].sort_index()
            except Exception as e:
                log("1분봉 실패", code, e)
        # 리딩방 오더 감시
        for w in watches:
            m = mc.get(w.o["code"])
            if m is None or not len(m):
                continue
            for ts, bar in m[m.index.strftime("%H:%M") >= seen[id(w)]].iterrows():
                for msg in w.step(ts.strftime("%H:%M"), bar):
                    telegram.send(tok, chat, msg)
                seen[id(w)] = ts.strftime("%H:%M")
        # 프로그램 단타 후보
        for code, s in list(st.items()):   # 종목 하나에서 오류가 나도 전체 감시는 계속
          try:
                p = s["p"]
                m = mc.get(code)
                if m is None or len(m) < 5:
                    continue
                bar = m.iloc[-1]
                pos = s["pos"]
                if pos:
                    res = None
                    if m.index[-1].strftime("%H:%M") <= pos["time"]:   # 체결 봉 안의 체결 전 저가로 손절 판정하지 않음
                        continue
                    if bar["low"] <= pos["stop"]:
                        res, px = "🛑 손절", pos["stop"]
                    elif bar["high"] >= pos["target"]:
                        res, px = "✅ 익절 도달", pos["target"]
                    if res:
                        ret = (px / pos["entry"] - 1) * 100
                        telegram.send(tok, chat, f"{res} {now():%H:%M} {p['name']}\n{px:,.0f}원 ({ret:+.1f}%)")
                        s["done"].append({**pos, "result": res, "ret": ret})
                        s["pos"], s["last"] = None, time.time()
                        if res.startswith("🛑"):
                            s["n"] = R["max_signals"]  # 손절 난 종목은 그날 다시 안 삼 (GST 3번 연속 손절 방지)
                    continue
                if hm() < R["start"] or s["n"] >= R["max_signals"] or (s["last"] and time.time() - s["last"] < 600):
                    why[code] = "손절 후 재진입 금지" if s["n"] >= R["max_signals"] else "대기 시간"
                    continue
                # 테마가 식으면(지금 상위 5 테마 밖) 신규 진입 안 함 · 당일 +15% 넘게 오른 뒤 추격 안 함
                if hot["themes"] is not None and p.get("theme") not in hot["themes"]:
                    why[code] = "테마가 상위 5위 밖 (신규 매수 막음)"
                    continue
                # +15%↑ 오른 대장은 VWAP 눌림 때만 매수 (2026-12-17 중간안) · 상한가(+29%↑)는 안 삼
                pc = p.get("prev_close")
                up_ = (bar["close"] / pc - 1) * 100 if pc else 0
                if up_ >= 29.0:
                    why[code] = "상한가권 — 매수 안 함"
                    continue
                ext = p.get("role") not in ("상따", "눌림") and up_ > R.get("chase_max", 15.0)
                # 🟡 대기 중인 신호: 신호 봉 고가를 3분 안에 넘어야 매수 (반등 확인 후 진입 · 2026-12-16)
                pd_ = s.get("pend")
                if pd_:
                    newb = m[m.index > pd_["seen"]]
                    if len(newb):
                        pd_["seen"] = m.index[-1]
                        hit = newb[newb["high"] > pd_["hi"]]
                        if len(hit) and hit.index[0] <= pd_["until"]:
                            e = pd_["hi"]
                            plan = dict(pd_["plan"], entry=e, time=hit.index[0].strftime("%H:%M"))
                            plan["stop"] = D.fit(min(max(plan["stop"], e * (1 - R["stop_max"] / 100)), e * (1 - R["stop"] / 100)))
                            plan["target"] = D.fit(max(e * (1 + R["target"] / 100), e + (e - plan["stop"]) * R["rr_min"]), up=True)
                            s["pos"], s["pend"] = plan, None
                            import card as K
                            telegram.send(tok, chat, "\n".join(K.card(
                                f"🟢 매수 확인 {plan['time']} {p['name']}", f"{e:,.0f}원 체결 (보유 중)",
                                plan["stop"], plan["target"], e, False)))
                        elif m.index[-1] > pd_["until"] or (newb["low"] <= pd_["plan"]["stop"]).any():
                            s["pend"] = None             # 안 넘었거나 손절가부터 깼으면 조용히 취소
                    continue
                lv = [x for x, _ in p.get("lines", [])] + [float(m["open"].iloc[0])]   # + 오늘 시가
                sm = D.minute_state(m, lv, R)
                if ext and not (sm.get("sig") and sm["sig"][0] == "눌림 매수" and sm["sig"][1] == "VWAP"):
                    why[code] = f"전일 대비 {up_:+.0f}% 고가권 — VWAP 눌림 때만 매수"
                    continue
                if not sm.get("sig"):
                    why[code] = ("VWAP 아래·하락 흐름" if sm.get("ok") and sm.get("price", 0) < sm.get("vwap", 0)
                                 else "지지선 눌림·박스 돌파 기다리는 중")
                if sm.get("ok") and sm.get("sig"):
                    plan = D.plan_from_signal(sm, R)
                    hi = float(D.fit(bar["high"], up=True))
                    s["n"] += 1
                    s["pend"] = {"plan": plan, "hi": hi, "seen": m.index[-1],
                                 "until": m.index[-1] + pd.Timedelta(minutes=int(R.get("confirm_bars", 3)))}
                    import card as K
                    st_ = D.fit(min(max(plan["stop"], hi * (1 - R["stop_max"] / 100)), hi * (1 - R["stop"] / 100)))
                    plan["stop"] = st_
                    tg = D.fit(max(hi * (1 + R["target"] / 100), hi + (hi - st_) * R["rr_min"]), up=True)
                    telegram.send(tok, chat, "\n".join(K.card(
                        f"🟡 매수 대기 {plan['time']} {p['name']}",
                        f"{hi:,.0f}원 넘으면 ({s['pend']['until'].strftime('%H:%M')}까지, 못 넘으면 취소)",
                        plan["stop"], tg, hi, False, money=_money(hi, plan["stop"], tg, cfg),
                        why=f"{p['theme']} · {p['role']} · {plan['kind']}")))
          except Exception as e:
            log("단타 판정 오류", code, e)
            why[code] = f"오류: {type(e).__name__}"
        time.sleep(max(5, 60 - (time.time() - t0)))

    L = [f"📋 장중 감시 종료 ({now():%H:%M}) — 신호 결과"]
    st.update({c: x for c, x in parked.items() if c not in st})
    for code, s in st.items():
        for d in s["done"]:
            L.append(f"· {s['p']['name']} {d['time']} {d['kind']} → {d['result']} {d['ret']:+.1f}%")
        if s["pos"]:
            q = s["pos"]
            L.append(f"· {s['p']['name']} {q['time']} 매수 신호 보유 중 — 목표 {q['target']:,.0f} / 손절 {q['stop']:,.0f}, "
                     "15:10 전 청산 원칙")
    if len(L) == 1:
        L.append("프로그램 신호 없음")

    # 📒 장부 기록
    today = now().strftime("%Y%m%d")
    rows = []
    for code, s in st.items():
        m = mc.get(code)
        if m is None or not len(m):
            continue
        for d in s["done"] + ([s["pos"]] if s["pos"] else []):
            own = round((1 - d["stop"] / d["entry"]) * 100, 2)
            tpp = round((d["target"] / d["entry"] - 1) * 100, 2) if d.get("target") else R["target"]
            ev = LG.evaluate(m, d["time"], d["entry"], tpp, sorted(set(LG.LG["stops"]) | {own}),
                             include_entry_bar=False)
            rows.append(LG.row(today, code, s["p"]["name"], "프로그램", f"{s['p']['role']}·{d['kind']}", ev,
                               {"theme": s["p"]["theme"], "own_cut_pct": own, "own_result": ev["scen"][own]["result"],
                                "own_ret": ev["scen"][own]["ret"]}))
    for w in watches:
        m = mc.get(w.o["code"])
        if not w.entry or m is None or not len(m):
            continue
        o = w.o
        tp = (o["sells"][0] / o["buy"] - 1) * 100 if o["sells"] else LG.LG["target"]
        stops = list(LG.LG["stops"])
        own = round((1 - o["cut"] / o["buy"]) * 100, 2) if o["cut"] and o["cut"] < o["buy"] else None
        if own and own not in stops:
            stops.append(own)
        ev = LG.evaluate(m, w.entry[0], o["buy"], tp, stops)
        extra = {"target_pct": round(tp, 2), "own_cut_pct": own or "",
                 "own_result": ev["scen"][own]["result"] if own else "컷 없음",
                 "own_ret": ev["scen"][own]["ret"] if own else "", "order": o["raw"]}
        rows.append(LG.row(today, o["code"], o["name"], "리딩방", "오더 " + ("돌파" if w.breakout else "눌림"), ev, extra))
    book_path = data_dir / "ledger.json"
    book = _load(book_path, [])
    seen_k, uniq = set(), []
    for r in rows:                                            # 같은 종목·시각·출처 행은 1개만
        k = (r["code"], r["entry_time"], r["src"], r["kind"])
        if k not in seen_k:
            seen_k.add(k)
            uniq.append(r)
    rows = uniq
    book = [r for r in book if r.get("day") != today] + rows   # 같은 날 다시 돌려도 중복 안 됨
    _save(book_path, book[-3000:])

    if rows:
        L.append("")
        L.append(f"📒 오늘 장부 (진입 후 1분봉 순서로 판정 · 수수료 {LG.LG['fee']}% 차감)")
        for r in rows:
            s3 = LG.LG["stops"][2] if len(LG.LG["stops"]) > 2 else LG.LG["stops"][-1]
            L.append(f"· [{r['src']}] {r['name']} {r['entry_time']} {r['entry']:,.0f} → 최저 {r['mae']:+.1f}%({r['low_t']})"
                     f" · 익절 {r['tp_t'] or '미도달'} · 손절{s3:g}% 기준 {r.get(f'sl{s3:g}')} {r.get(f'ret{s3:g}', 0):+.2f}%")
    month = today[:6]
    mrows = [r for r in book if str(r.get("day", "")).startswith(month)]
    for src in ("프로그램", "리딩방"):
        sub = [r for r in mrows if r.get("src") == src]
        if sub:
            L.append("")
            L += LG.summary(sub, title=f"📊 {month[4:]}월 누적 [{src}]")
    telegram.send(tok, chat, "\n".join(L))
    if mrows:
        try:
            telegram.send_file(tok, chat, f"장부_{month}.csv", LG.to_csv(mrows),
                               f"{month[4:]}월 신호 장부 {len(mrows)}건 (엑셀로 열기)")
        except Exception as e:
            log("장부 파일 전송 실패", e)
    hist_path = data_dir / "live_log.json"
    log_all = _load(hist_path, [])
    log_all += [{"day": today, "code": c, **{k: (str(v) if not isinstance(v, (int, float)) else v)
                 for k, v in d.items()}} for c, s in st.items() for d in s["done"]]
    _save(hist_path, log_all[-500:])


def us_report_run(client, telegram, tok, chat, data_dir):
    """🇺🇸 미장 리포트 + ETF TOP20. 미국 휴장(데이터가 직전 평일이 아님)이면 짧게 알리고 끝."""
    import us_report as U
    cfg = _load(APP_DIR / "rules.json", {}).get("us", {})
    res = U.build(client)
    if not res["session"]:
        raise RuntimeError("미국 시세를 하나도 못 받음 (한투 해외주식 시세 권한 확인)")
    from zoneinfo import ZoneInfo
    nyt = now().astimezone(ZoneInfo("America/New_York"))
    nyd = pd.Timestamp(nyt.date())
    # 뉴욕 16시 이후 평일이면 그날, 아니면 직전 평일이 '방금 끝난 거래일'
    expect = nyd if (nyd.weekday() < 5 and nyt.hour >= 16) else nyd - pd.offsets.BDay(1)
    if res["session"].normalize() < expect.normalize():
        telegram.send(tok, chat, f"🇺🇸 미국장 휴장 (마지막 거래일 {res['session']:%m/%d}) — 리포트 없음")
        return
    res["sz"] = cfg.get("sizing", {})
    telegram.send(tok, chat, U.telegram_text(res, now()))
    # 📒 미장 ⭐ 장부: 지난 ⭐ 결과 판정 + 오늘 ⭐ 추가 + 이번 달 요약·CSV
    try:
        import ledger as LGK
        bpath = data_dir / "us_ledger.json"
        book, closed = U.ledger_update(_load(bpath, []), res, cfg.get("ledger", {}))
        _save(bpath, book)
        month = f"{res['session']:%Y%m}"
        L = U.ledger_summary(book, month, cfg.get("ledger", {}))
        for r in closed:
            L.append(f"  · {r['sym']} {r['day'][5:]} ${r['entry']:,.2f} → {r['status']} {r['exit_day'][5:]} {r['ret']:+.2f}%")
        telegram.send(tok, chat, "\n".join(L))
        mrows = [r for r in book if str(r.get("day", "")).replace("-", "").startswith(month)
                 or str(r.get("exit_day", "")).replace("-", "").startswith(month)]
        if mrows:
            telegram.send_file(tok, chat, f"미장장부_{month}.csv", LGK.to_csv(mrows),
                               f"{month[4:]}월 미장 ⭐ 장부 {len(mrows)}건 (엑셀로 열기)")
    except Exception as e:
        log("미장 장부 실패", e)
    try:
        top = U.etf_top(client, data_dir, max_n=int(cfg.get("etf_max", 4000)), min_value=float(cfg.get("etf_min_value", 2e6)))
        if len(top["table"]):
            telegram.send(tok, chat, U.etf_text(top, U.periods_for(res["session"]), res["session"]))
    except Exception as e:
        log("ETF TOP20 실패", e)


def main():
    import force as F
    import premarket as PM
    import telegram
    from kis_client import KISClient, expected_price, flow_rank, investor_estimate, is_open_day, program_flow
    from master import load_master
    from scanner import pick_universe
    from store import HistoryStore

    tg_token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not tg_chat:
        tg_chat = telegram.find_chat_id(tg_token) or ""
        if not tg_chat:
            raise RuntimeError("chat id를 찾지 못함: 텔레그램에서 내 봇에게 '안녕'을 보낸 뒤 24시간 안에 다시 실행하세요.")
        os.environ["TELEGRAM_CHAT_ID"] = tg_chat
        telegram.send(tg_token, tg_chat, f"✅ 봇 연결 확인\n내 chat id: {tg_chat}\n"
                      "GitHub Secrets에 TELEGRAM_CHAT_ID 로 넣어 두면 매일 안정적으로 받습니다.")

    data_dir = APP_DIR / "data"
    client = KISClient(os.environ["KIS_APP_KEY"], os.environ["KIS_APP_SECRET"],
                       os.environ.get("KIS_ENV", "real"), data_dir)
    today = now().strftime("%Y%m%d")
    slot = pick_slot()
    force_run = os.environ.get("FORCE_RUN") == "1"
    sent_path = data_dir / "sent.json"
    sent = _load(sent_path, {})
    day = sent.setdefault(today, {"slots": []})
    slot_key = f"flow{now():%H}" if slot == "flow" else f"usl{now():%H}" if slot == "us_live" else slot
    log("slot", slot, "| 오늘 보낸 것", day["slots"])
    if slot_key in day["slots"] and not force_run:
        log("이미 보냄 — 중복 실행 건너뜀")
        return
    try:   # 텔레그램 /check 명령어 (매 실행마다 확인)
        import commands as CMD
        CMD.process(client, tg_token, tg_chat, data_dir, log)
    except Exception as e:
        log("명령어 처리 실패", e)
    if slot.lower().startswith("check"):  # 예: slot = "check CPRT 005930" → 레벨을 텔레그램으로 (TradingView 대조용)
        import us_screen as USC
        for sym in slot.split()[1:]:
            try:
                if sym.isdigit() and len(sym) == 6:
                    import daytrade as DT_
                    telegram.send(tg_token, tg_chat, DT_.kr_check_text(client, sym))
                else:
                    telegram.send(tg_token, tg_chat, USC.check_text(client, sym.upper()))
            except Exception as e:
                telegram.send(tg_token, tg_chat, f"🔎 {sym} 레벨 계산 실패: {e}")
        return
    if slot == "us_screen":  # 🇺🇸 미장 매물대·눌림 스캔 (밤 10시경)
        import us_screen as USC
        cfg_us = _load(APP_DIR / "rules.json", {}).get("us_screen", {})
        USC.C.update({k: v for k, v in cfg_us.items() if k in USC.C})
        USC.PLAN_CFG.update(cfg_us.get("plan", {}))
        USC.run(r2000=bool(cfg_us.get("r2000")), sectors=cfg_us.get("sector", ""), how=cfg_us.get("sj", "sj2"),
                client=client, send=True)
        day["slots"].append(slot_key)
        _save(sent_path, sent)
        return
    if slot == "us_live":  # 미국장 중 1시간 요약 — 뉴욕 장중이 아니면 조용히 끝
        import us_report as U
        if not U.us_open() and not force_run:
            log("미국장 시간이 아님 — 건너뜀")
            return
        book = _load(data_dir / "us_ledger.json", [])
        scan = _load(data_dir / "us_screen_picks.json", None)
        if scan and (now() - pd.Timestamp(scan["day"]).tz_localize(KST)).days > 4:
            scan = None  # 오래된 스캔은 안 붙임
        telegram.send(tg_token, tg_chat, U.live_summary(client, book, kst=now(), scan=scan))
        day["slots"].append(slot_key)
        _save(sent_path, sent)
        return
    if slot == "us":  # 미장은 국내 휴장일과 무관
        us_report_run(client, telegram, tg_token, tg_chat, data_dir)
        day["slots"].append(slot_key)
        _save(sent_path, sent)
        return
    if "open" not in day:
        try:
            day["open"] = is_open_day(client, today)
        except Exception as e:
            log("휴장일 조회 실패, 계속 진행:", e)
            day["open"] = None
    if day["open"] is False and not force_run:
        log("오늘은 휴장일 — 전송 안 함")
        _save(sent_path, sent)
        return

    picks_path = data_dir / f"picks_{today}.json"

    ctx = {}

    def compute_picks():
        import box as BX
        import daytrade as D
        from force import fit  # noqa
        cfg = _load(APP_DIR / "rules.json", {})
        rules = F.merge_rules(cfg.get("rules", {}))
        dtr = {**D.DT, **cfg.get("dt", {}), "max_price": rules.get("max_price", 0)}
        sc = {"n": 1000, "mcap": 1000, **cfg.get("scan", {})}
        log("단타 기준", dtr, "| 종목수", sc["n"], "| 시총", sc["mcap"])
        stocks, themes = load_master(data_dir)
        from themes_map import build_primary, build_all
        multi = build_all(themes)               # 종목 → 속한 대표 테마 전부 (겹침 가점용)
        themes = build_primary(themes, stocks)  # 종목당 대표(주력 사업) 테마 1개
        ctx["themes"], ctx["stocks"] = themes, stocks
        univ = pick_universe(stocks, int(sc["n"]), float(sc["mcap"]))
        store = HistoryStore(client, data_dir, fresh_minutes=180)
        t0 = time.time()
        hist, errs = store.get_many(univ, 130, False,
                                    progress=lambda d, t: log(f"시세 {d}/{t}") if d % 200 == 0 or d == t else None)
        log(f"시세 {len(hist)}종목, 실패 {len(errs)}, {time.time() - t0:.0f}초")
        if not hist:
            raise RuntimeError(f"시세를 하나도 못 받음: {next(iter(errs.values()), '원인 불명')}")
        try:
            from us_market import summary
            us_hot, us_line = summary(client, themes, stocks)
        except Exception as e:
            log("미국장 요약 실패", e)
            us_hot, us_line = set(), ""
        import guard as G
        lead = G.leaders({c: G.returns(d) for c, d in hist.items() if len(d) >= 22})
        try:   # 시장 필터: 코스닥150 ETF(229200) 일봉 10일선 vs 20일선
            idx = client.daily_chart("229200", (now() - timedelta(days=60)).strftime("%Y%m%d"), now().strftime("%Y%m%d"))
            mk = G.market_mode(idx, "코스닥150")
        except Exception as e:
            log("시장 필터 실패", e)
            mk = {"bear": False, "txt": ""}
        dt = D.build_picks(client, hist, stocks, themes, us_hot, dtr, multi=multi)
        for p in dt["picks"]:
            p["leader"] = p["code"] in lead
        # 스윙 후보: 미장 스캔과 같은 채널 규칙 (2026-12-16) — 대금 상위·상승추세 + 박스 돌파 종목 중 채널선 지지 위치
        try:
            bx = [code for code, r in BX.scan(hist)]
            sw = D.swing_channel(client, hist, stocks, extra=bx, rules=dtr, leaders=lead, bear=mk["bear"])
        except Exception as e:
            log("스윙 채널 판정 실패", e)
            sw = []
        try:
            cs = D.consolidation(hist, stocks, dtr, leaders=lead)
        except Exception as e:
            log("급등 후 횡보 판정 실패", e)
            cs = []
        out = {"dt": dt, "swing": sw, "consol": cs, "us_line": us_line, "rules": dtr, "market": mk}
        _save(picks_path, out)
        return out

    def swing_text(sw):
        import daytrade as D
        try:
            return D.swing_text(sw, rules_cfg())
        except Exception as e:   # 예전 형식(박스 돌파)으로 저장된 picks
            log("스윙 표시 실패", e)
            return ""

    if slot == "0730":
        import daytrade as D
        res = compute_picks()
        rc = rules_cfg()
        head = "\n".join(x for x in ((res.get("market") or {}).get("txt"), rc.get("_streak")) if x)
        txt = (head + "\n\n" if head else "") + D.telegram_text(res["dt"], now().strftime("%m/%d %H:%M"), res["us_line"],
                              rc).replace(
            "🎯 [단타 후보]", "🎯 [07:30 단타 후보]") + swing_text(res["swing"]) + D.consol_text(res.get("consol") or [], rc)
        telegram.send(tg_token, tg_chat, txt)

    elif slot == "0830":
        import daytrade as D
        saved = _load(picks_path, None) or compute_picks()
        picks = saved["dt"]["picks"]
        # 08:31엔 동시호가 주문이 덜 쌓여 예상체결가가 0으로 오는 경우가 많음 (12/17 4종목 전부 '없음')
        # → 08:40까지 기다리고, 전부 0이면 2분 간격으로 08:55까지 다시 조회 · 그래도 없으면 넥스트레이드 프리마켓 가격
        wait_until = now().replace(hour=8, minute=40, second=0, microsecond=0)
        if picks and now() < wait_until and (wait_until - now()).total_seconds() < 64 * 60:
            log("08:40까지 대기")
            time.sleep((wait_until - now()).total_seconds())
        exp = {}
        for attempt in range(6):
            if not (830 <= now().hour * 100 + now().minute < 900):
                break
            for p in picks:
                try:
                    e = expected_price(client, p["code"])
                    if e.get("price"):
                        exp[p["code"]] = e
                except Exception as ex:
                    log("예상체결 실패", p["code"], ex)
            if exp or now().hour * 100 + now().minute >= 853:
                break
            log("예상체결가 전부 0 — 2분 뒤 다시")
            time.sleep(120)
        lines = [f"⏰ [08:30] 단타 후보 예상체결가 ({now():%m/%d %H:%M})",
                 "※ KRX 동시호가 예상가 (없으면 넥스트레이드 프리마켓 가격)", ""]
        for p in picks:
            e = exp.get(p["code"])
            lines.append(f"[{p['role']}] {p['name']} ({p['theme']}) 전일 {p['prev_close']:,.0f}")
            if e:
                lines.append(f"   → {D.gap_plan(p, e['price'], saved.get('rules'))}")
                continue
            nx = None
            try:
                q = client.price(p["code"])
                nx = float(q.get("stck_prpr") or 0) or None
            except Exception:
                pass
            if nx and abs(nx / p["prev_close"] - 1) > 0.0005:
                lines.append(f"   → 넥스트레이드 프리 {nx:,.0f}원({(nx / p['prev_close'] - 1) * 100:+.1f}%) · "
                             + D.gap_plan(p, nx, saved.get("rules")).split(" — ", 1)[-1])
            else:
                lines.append(f"   → {D.gap_plan(p, None, saved.get('rules'))}")
        if not picks:
            lines.append("오늘 단타 후보 없음")
        if now().hour >= 9:
            lines.append(f"\n⚠ 실행이 늦어져 {now():%H:%M}에 보냄 — 예상체결가 미반영")
        lines.append("\n※ 규칙 기반 자동 선별 · 투자 권유 아님")
        lines.append("\n※ 외인·기관은 장중 추정치")
        telegram.send(tg_token, tg_chat, "\n".join(lines))

    elif slot == "live":
        try:
            live_loop(client, telegram, tg_token, tg_chat, _load(picks_path, None) or compute_picks(), data_dir)
        except Exception as e:   # 감시가 죽으면 조용히 끝나지 않고 알림
            import traceback
            log("단타 감시 중단", traceback.format_exc())
            telegram.send(tg_token, tg_chat, f"⚠ {now():%H:%M} 단타 감시가 오류로 멈췄습니다\n{type(e).__name__}: {str(e)[:200]}\n"
                                             "→ Actions에서 slot live, force_run 1로 다시 실행하세요")
            raise

    elif slot == "close":
        import close_report as CR
        from dart import Dart
        from kis_client import index_quote
        from themes_map import build_primary
        stocks, raw = load_master(data_dir)
        prim = build_primary(raw, stocks)
        idx = {}
        for nm, cd in (("거래소", "0001"), ("코스닥", "1001")):
            try:
                q = index_quote(client, "U", cd)
                idx[nm] = (q["price"], q["chg"])
            except Exception as e:
                log("지수 실패", nm, e)
        dart = Dart(os.environ.get("DART_KEY", ""), data_dir)
        txt = CR.build(client, stocks, prim, raw, idx, dart, now().strftime("%Y%m%d"))
        telegram.send(tg_token, tg_chat, txt)

    else:  # 장중 수급
        saved = _load(picks_path, {"picks": []})
        saved["picks"] = saved.get("dt", {}).get("picks", saved.get("picks", []))
        lines = [f"📡 장중 수급 {now():%H:%M}", ""]
        # 지금 주도 테마 (거래대금·상승률 상위 → 대표 테마)
        try:
            import live_theme as LT
            from themes_map import build_primary
            st_, raw_ = load_master(data_dir)
            th_ = build_primary(raw_, st_)
            rk, _ = LT.fetch_ranks(client)
            pv_ = st_["전일거래대금(억)"].to_dict() if "전일거래대금(억)" in st_.columns else None
            brd = LT.board(rk, th_, top=5, prev_value=pv_,
                           mcap=st_["시가총액"].to_dict() if "시가총액" in st_.columns else None)
            if brd:
                lines.append("⚡ 지금 돈 몰리는 테마")
                for i, b in enumerate(brd, 1):
                    lead = next((r for r in b["rows"] if r["code"] == b["leader"]), b["rows"][0])
                    lines.append(f"{i}. {b['theme']} · {b['n_up']}종목↑ · {LT.rv_txt(b['rv'])}")
                    lines.append(f"   대장 {lead['name']} {lead['chg']:+.1f}%")
                lines.append("")
        except Exception as e:
            log("주도 테마 실패", e)
        if saved["picks"]:
            lines.append("[아침 후보 수급]")
            for p in saved["picks"]:
                try:
                    pg = program_flow(client, p["code"])
                    iv = investor_estimate(client, p["code"])
                except Exception as e:
                    lines.append(f"· {p['name']}: 조회 실패 ({str(e)[:40]})")
                    continue
                try:
                    q = client.price(p["code"])  # 통합 현재가 (앱과 같은 기준)
                except Exception:
                    q = {}
                if q.get("stck_prpr"):
                    px = (f"{float(q['stck_prpr']):,.0f}원 ({float(q.get('prdy_ctrt', 0)):+.2f}%)"
                          f" [{'통합' if q.get('_mkt') == 'UN' else 'KRX'} {now():%H:%M}]")
                else:
                    px = f"{pg['price']:,.0f}원 ({pg['chg']:+.2f}%)" if pg.get("price") else ""
                lines.append(f"· {p['name']} {px}")
                lines.append(f"   외인 {iv.get('frgn', 0):+,.0f}주 · 기관 {iv.get('orgn', 0):+,.0f}주 · "
                             f"프로그램 {pg.get('amt', 0) / 1e8:+,.1f}억")
        for who, lab in (("1", "외국인"), ("2", "기관")):
            try:
                df = flow_rank(client, who, "0000", 10)
                col = "frgn" if who == "1" else "orgn"
                lines.append(f"\n[{lab} 순매수 상위]")
                lines += [f"{i}. {r['name']} {r[col] / 100:+,.0f}억 ({r['chg']:+.1f}%)"
                          for i, (_, r) in enumerate(df.head(5).iterrows(), 1)]
            except Exception as e:
                lines.append(f"\n[{lab}] 조회 실패 ({str(e)[:40]})")
        telegram.send(tg_token, tg_chat, "\n".join(lines))

    day["slots"].append(slot_key)
    _save(sent_path, {k: v for k, v in sent.items() if k >= (now() - timedelta(days=7)).strftime("%Y%m%d")})
    log("텔레그램 전송 완료", slot_key)


NAMES = {"0730": "07:30 단타 후보", "0830": "08:30 예상체결", "live": "장중 단타 감시", "close": "장마감 리포트",
         "us": "미장 리포트", "us_live": "미장 중간 점검", "us_screen": "미장 스캔"}


def _net_err(e) -> bool:
    t = str(e)
    return any(k in t for k in ("timed out", "접속", "Connection", "Max retries", "재시도 초과"))


if __name__ == "__main__":
    try:
        try:
            main()
        except Exception as e1:
            # 한투 서버 접속이 잠깐 끊긴 경우(12/18 14:01·15:46) → 3분 쉬고 한 번 더
            if not _net_err(e1) or os.environ.get("NO_RETRY"):
                raise
            traceback.print_exc()
            log("한투 접속 문제 — 3분 뒤 한 번 더 시도")
            time.sleep(180)
            main()
    except Exception as e:
        traceback.print_exc()
        tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if tok and chat:
            try:
                import telegram
                slot_ = (os.environ.get("SLOT") or "").strip()
                what = NAMES.get(slot_, f"'{slot_ or '자동'}' 실행")
                if _net_err(e):
                    msg = (f"⚠ {what} 실패 — 한투 서버 접속이 안 됨 (3분 뒤 재시도도 실패)\n"
                           "한투 쪽 장애일 가능성이 큼 · 다음 정시 실행 때 자동으로 다시 돎")
                else:
                    msg = f"❌ {what} 실패: {str(e)[:200]}\n(GitHub Actions 실행 기록 확인)"
                telegram.send(tok, chat, msg)
            except Exception:
                pass
        sys.exit(1)
