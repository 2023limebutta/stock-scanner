"""종목 검색기 — 실행: 2_run.bat 더블클릭 (또는 streamlit run app.py)"""
from __future__ import annotations

import hashlib
import hmac
import json
import socket
import time
from datetime import datetime as _dt, timedelta as _tdl, timezone as _tz


class datetime(_dt):
    """클라우드 서버(UTC)에서도 한국 시각으로."""
    @classmethod
    def now(cls, tz=None):
        return _dt.now(_tz(_tdl(hours=9))).replace(tzinfo=None)
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analyzer
import backtest
import force as F
import premarket as PM
from dart import Dart
from scanner import latest_metrics, pick_universe, scan, theme_members
from store import HistoryStore
from theme_rank import PERIODS, bar_blocks, rank_themes, theme_stocks

APP_DIR = Path(__file__).parent
CFG_PATH = APP_DIR / "config.json"
ss = st.session_state

st.set_page_config(page_title="종목 검색기", page_icon="📈", layout="wide")
st.markdown("""
<style>
.hdr{background:var(--hd,#111);color:#fff;padding:14px 18px;border-radius:8px;margin-bottom:8px;display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.hdr b{font-size:24px}.hdr .sub{color:var(--acc,#f5c518);font-size:12px;letter-spacing:1px;font-weight:800}
.hdr .skins{margin-left:auto;display:flex;gap:4px}.hdr .skins span{border:1px solid #888;color:#bbb;font-size:11px;padding:2px 8px;letter-spacing:1px}
.hdr .skins span.on{background:var(--acc,#f5c518);color:#111;border-color:var(--acc,#f5c518);font-weight:800}
.ptitle{background:var(--pt,#111);color:#fff;font-size:20px;font-weight:900;padding:10px 16px;border-radius:4px;margin:4px 0 10px}
[class*="st-key-panel"]{border:1px solid #d5d8dc;border-radius:6px;padding:12px 16px 6px;background:#fff}
.stTabs [aria-selected="true"]{color:var(--pt,#111)!important;font-weight:800}
.fc-top{display:flex;justify-content:space-between;align-items:center}
.fpill{font-size:12px;font-weight:800;padding:3px 10px;border-radius:999px}
.f-fire{background:#ff3d00;color:#fff}.f-hold{background:#e8f5e9;color:#2e7d32}.f-watch{background:#fff8e1;color:#b28704}.f-broken{background:#eceff1;color:#78909c}
[class*="st-key-card_Ffire"]{border-top:5px solid #ff3d00;background:#fff8f5}
[class*="st-key-card_Fhold"]{border-top:5px solid #2e7d32}
[class*="st-key-card_Fwatch"]{border-top:5px solid #f5c518}
[class*="st-key-card_Fbroken"]{border-top:5px solid #b0bec5;opacity:.75}
.flags{font-size:12.5px;color:#555;margin-top:6px;line-height:1.5}
.tbox{border:2px solid var(--pt,#111);border-radius:12px;padding:12px 14px;margin:6px 0 10px;background:#fff}
.tbox .tv{font-size:20px;font-weight:900}.tgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:6px;margin-top:8px}
.tgrid div{background:#f5f6f8;border-radius:8px;padding:6px 8px;font-size:12px;color:#666}.tgrid b{display:block;font-size:16px;color:#111}
.cmp{margin-top:10px}.cmp .row{display:flex;align-items:center;gap:8px;font-size:12.5px;margin:4px 0}
.cmp .row i{display:block;height:10px;border-radius:99px}.cmp .row span{min-width:84px;color:#555}.cmp .row b{min-width:60px;text-align:right}
.pick{border:1px solid #e6e8eb;border-radius:14px;padding:14px 16px;margin-bottom:10px;background:#fff;border-left:6px solid var(--pt,#111)}
.pick .pn{font-size:19px;font-weight:900}.pick .plan{background:#fffbe6;border-radius:8px;padding:8px 10px;margin-top:8px;font-size:13.5px}
.vbox{padding:8px 14px;border-radius:6px;font-weight:700;display:inline-block;margin:4px 0;font-size:18px}
.v-매수{background:#2e7d32;color:#fff}.v-분할매수{background:#f5c518;color:#111}
.v-관망{background:#f0a35e;color:#111}.v-회피{background:#c62828;color:#fff}
.one{background:#f3f3f3;padding:6px 10px;border-left:4px solid #111;margin:4px 0 14px 0}
[class*="st-key-row_"] button,[class*="st-key-th_"] button{justify-content:flex-start;text-align:left;padding:6px 10px;min-height:0}
[class*="st-key-row_"] button p,[class*="st-key-th_"] button p{font-size:15px}
.thm{font-size:19px;font-weight:700}.thm small{font-weight:400;color:#666;font-size:13px;margin-left:6px}
/* ---- 종목 카드 ---- */
[class*="st-key-card_"]{position:relative;background:#fff;border:1px solid #e6e8eb;border-radius:14px;
  padding:14px 16px 16px;box-shadow:0 2px 6px rgba(0,0,0,.05);gap:0;transition:box-shadow .15s,transform .15s}
[class*="st-key-card_"]:hover{box-shadow:0 6px 16px rgba(0,0,0,.12);transform:translateY(-1px)}
[class*="st-key-card_L"]{border-top:5px solid #ff7a00;background:#fffaf3}
[class*="st-key-card_H"]{border-top:5px solid #e53935}
[class*="st-key-card_B"]{border-top:5px solid #90a4ae}
[class*="st-key-card_N"]{border-top:5px solid #cfd8dc}
[class*="st-key-card_"] [data-testid="stElementContainer"]:has(button){position:absolute;inset:0;z-index:3;margin:0;width:100%!important;height:100%}
[class*="st-key-card_"] [data-testid="stButton"],[class*="st-key-card_"] [data-testid="stButton"] button{width:100%;height:100%;opacity:0;cursor:pointer}
.sc-top{display:flex;justify-content:space-between;align-items:center}
.pill{font-size:12px;font-weight:800;padding:3px 10px;border-radius:999px;letter-spacing:.5px}
.p-L{background:#ff7a00;color:#fff}.p-H{background:#fdecea;color:#e53935}.p-B{background:#eceff1;color:#546e7a}.p-N{background:#f5f5f5;color:#888}
.sc-code{font-size:12px;color:#999}
.sc-name{font-size:18px;font-weight:800;margin:8px 0 0;line-height:1.25;color:#111;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sc-px{font-size:23px;font-weight:800;margin:2px 0 2px;color:#111}
.sc-px .up,.sc-px .dn{font-size:15px;font-weight:700;margin-left:8px}
.sc-chips > span{display:inline-block;background:#f3f4f6;border-radius:8px;padding:3px 8px;font-size:12.5px;margin:6px 6px 0 0;color:#555}
.sc-chips b{font-weight:700}
.sc-hint{font-size:11.5px;color:#9aa0a6;margin-top:10px}
.thead{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px;margin:4px 0 10px}
.thead .tn{font-size:22px;font-weight:900;color:#111}
.thead span:not(.tn){background:#111;color:#fff;border-radius:999px;padding:3px 10px;font-size:12.5px}
[class*="st-key-card_TU"]{border-top:5px solid #e53935}
[class*="st-key-card_TD"]{border-top:5px solid #1e88e5}
.tc-top{display:flex;align-items:center;gap:8px;font-size:13px;font-weight:700}
.tc-top .cat{margin-left:auto;color:#999;font-weight:500;font-size:12px}
.rk{display:inline-flex;align-items:center;justify-content:center;min-width:26px;height:26px;border-radius:8px;
  background:#f0f1f3;color:#333;font-weight:900;font-size:14px;padding:0 6px}
.rk3{background:#111;color:#f5c518}
.flat{color:#aaa}
.tc-chg{font-size:26px;font-weight:900;margin:2px 0 8px}
.bar{display:flex;height:8px;border-radius:99px;overflow:hidden;background:#eee}
.bar i{display:block;height:100%}
.bar-lab{display:flex;justify-content:space-between;font-size:12.5px;margin-top:5px;color:#888;font-weight:600}
.ixs{display:flex;gap:8px;overflow-x:auto;padding:2px 0 4px;scrollbar-width:none}
.ixs::-webkit-scrollbar{display:none}
.ix{flex:0 0 auto;background:#fff;border:1px solid #e6e8eb;border-radius:12px;padding:6px 12px;min-width:112px}
.ix span{display:block;font-size:12px;color:#777;font-weight:600}.ix b{font-size:16px;font-weight:800;margin-right:6px}
.ix i{font-style:normal;font-size:12.5px;font-weight:700}
.ixt{font-size:11px;color:#aaa;margin:0 0 6px}
.sec{font-size:13px;font-weight:800;color:#666;margin:10px 0 4px;letter-spacing:.5px}
.px{font-size:26px;font-weight:700}
.per{display:flex;gap:6px;flex-wrap:wrap}.per div{flex:1;min-width:64px;text-align:center;background:#f5f5f5;border-radius:6px;padding:6px 2px}
.per b{display:block;font-size:16px}.up{color:#d32f2f}.dn{color:#1565c0}
.lock{display:flex;flex-wrap:wrap;gap:6px;margin:2px 0 6px}.lock span{background:#f3f4f6;border-radius:8px;padding:4px 9px;font-size:13px;color:#444}
.lock b{color:#c62828}
.lt-row{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:7px 2px;border-bottom:1px solid #f0f0f0;font-size:14.5px}
.lt-row .nm{font-weight:700;flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.lt-row .pp{font-weight:700;min-width:84px;text-align:right}.lt-row .cc{min-width:62px;text-align:right;font-weight:700}
.lt-row .vv{min-width:52px;text-align:right;color:#888;font-size:12.5px}
.lt-row.over{opacity:.45}.lt-row .tg{font-size:11px;background:#ff7a00;color:#fff;border-radius:6px;padding:1px 5px;margin-right:4px}
[class*="st-key-ltr_"]{position:relative;gap:0}
[class*="st-key-ltr_"] [data-testid="stElementContainer"]:has(button){position:absolute;inset:0;z-index:3;margin:0;width:100%!important;height:100%}
[class*="st-key-ltr_"] [data-testid="stButton"],[class*="st-key-ltr_"] [data-testid="stButton"] button{width:100%;height:100%;opacity:0;cursor:pointer}
/* ---- 폰(좁은 화면): 글씨·여백 줄이고 카드 2열 ---- */
@media (max-width: 640px){
  .block-container{padding:0.6rem 0.6rem 3rem!important}
  .ptitle{font-size:16px;padding:7px 10px;margin:2px 0 6px}
  .hdr{padding:8px 10px}.hdr b{font-size:18px}.hdr .skins{display:none}
  [class*="st-key-card_"]{padding:9px 10px 10px;border-radius:11px}
  .sc-name{font-size:14.5px;margin-top:4px}
  .sc-px{font-size:16.5px}.sc-px .up,.sc-px .dn{font-size:12.5px;margin-left:4px;display:block}
  .sc-chips > span{font-size:11px;padding:2px 6px;margin:4px 4px 0 0}
  .sc-hint{display:none}.pill,.fpill{font-size:10.5px;padding:2px 7px}.sc-code{font-size:10.5px}
  .flags{font-size:11.5px}.tc-chg{font-size:20px}
  .thead .tn{font-size:18px}.thead span:not(.tn){font-size:11px;padding:2px 8px}
  [data-testid="stHorizontalBlock"]:has([class*="st-key-card_"]){flex-direction:row!important;flex-wrap:wrap!important;gap:8px!important}
  [data-testid="stHorizontalBlock"]:has([class*="st-key-card_"]) > [data-testid="stColumn"]{
     width:calc(50% - 4px)!important;flex:0 0 calc(50% - 4px)!important;min-width:0!important}
  .stTabs [data-baseweb="tab"]{font-size:13px;padding:6px 8px}
}
</style>
""", unsafe_allow_html=True)

IS_LOCAL = st.context.ip_address in (None, "127.0.0.1", "::1")


def pw_hash(pw: str) -> str:
    return hashlib.sha256(("stock-scanner:" + pw).encode()).hexdigest()


def load_cfg():
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        cfg = {"mode": "demo", "app_key": "", "app_secret": "", "env": "real", "dart_key": "", "pw_hash": ""}
    # 클라우드 배포 시: Streamlit Secrets 값이 우선 (config.json은 올리지 않음)
    try:
        sec = dict(st.secrets)
    except Exception:
        sec = {}
    for k in ("mode", "app_key", "app_secret", "env", "dart_key"):
        if sec.get(k):
            cfg[k] = str(sec[k])
    if sec.get("app_password"):
        cfg["pw_hash"] = pw_hash(str(sec["app_password"]))
    return cfg


def local_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        ips |= set(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


cfg = load_cfg()

def save_cfg(**changes):
    """설정 즉시 자동 저장 (config.json)."""
    cur = load_cfg_file()
    cur.update(changes)
    CFG_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    cfg.update(changes)
    if {"rules", "scan"} & set(changes):
        # 키가 없는 기준 파일 → GitHub에 같이 올리면 아침 자동 리포트도 같은 기준 사용
        (APP_DIR / "rules.json").write_text(json.dumps({"rules": cur.get("rules", {}), "scan": cur.get("scan", {})},
                                                       ensure_ascii=False, indent=1), encoding="utf-8")


def load_cfg_file():
    try:
        return json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def remember_token():
    """로그인 유지용 토큰. 비밀번호를 바꾸면 자동으로 무효."""
    return hashlib.sha256(("remember:" + cfg.get("pw_hash", "")).encode()).hexdigest()[:24]


# ---------------- 폰(다른 기기) 접속 잠금 ----------------
if not IS_LOCAL:
    if not cfg.get("pw_hash"):
        st.error("폰 접속용 비밀번호가 아직 없습니다. PC에서 왼쪽 설정 → '폰 접속 비밀번호'를 먼저 정하세요.")
        st.stop()
    if not ss.get("authed") and st.query_params.get("k") == remember_token():
        ss.authed = True  # 로그인 유지 주소로 들어온 경우
    if not ss.get("authed"):
        with st.form("login"):
            pw = st.text_input("비밀번호", type="password")
            keep = st.checkbox("이 기기에서 로그인 유지", value=True)
            ok = st.form_submit_button("들어가기", type="primary")
        if ok:
            if hmac.compare_digest(pw_hash(pw), cfg["pw_hash"]):
                ss.authed = True
                if keep:
                    st.query_params["k"] = remember_token()
                st.rerun()
            st.error("비밀번호가 다릅니다.")
        st.stop()
    if ss.get("authed") and "k" not in st.query_params and ss.get("keep", True):
        st.query_params["k"] = remember_token()


def _on_change(field, widget_key, transform=lambda v: v, reset=True):
    def cb():
        v = ss[widget_key]
        if v is None:
            return
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return
        save_cfg(**{field: transform(v)})
        if isinstance(ss[widget_key], str):
            ss[widget_key] = ""  # 입력칸 비우기(화면에 키가 남지 않게)
        if reset:
            st.cache_resource.clear()
        st.toast("저장됨 ✅")
    return cb


def masked(v):
    return f"✅ 저장됨 ({v[:4]}••••)" if v else "❌ 없음"


# ---------------- 설정 (바꾸면 자동 저장) ----------------
with st.sidebar:
    st.header("설정")
    st.caption("바꾸는 즉시 자동 저장됩니다. 프로그램을 껐다 켜도 유지.")
    st.segmented_control("화면 스킨", ["CLASSIC", "LUXE", "ROYAL"], default=cfg.get("skin", "ROYAL"), key="w_skin",
                         on_change=_on_change("skin", "w_skin", reset=False))
    auto = st.toggle("⚡ 실시간 자동 갱신", value=bool(cfg.get("auto", False)), key="w_auto",
                     on_change=_on_change("auto", "w_auto", reset=False),
                     help="지수와 화면에 보이는 종목 현재가를 주기적으로 다시 받습니다(장중용)")
    interval = st.select_slider("갱신 주기(초)", [10, 20, 30, 60, 120], value=int(cfg.get("interval", 30)),
                                key="w_int", on_change=_on_change("interval", "w_int", reset=False), disabled=not auto)
    fresh = st.number_input("캐시 유지(분)", 5, 1440, int(cfg.get("fresh", 30)), key="w_fresh",
                            on_change=_on_change("fresh", "w_fresh", reset=False),
                            help="이 시간 안에 받은 일봉은 다시 받지 않음")
    if IS_LOCAL:
        mode = st.radio("데이터", ["demo", "kis"], index=0 if cfg.get("mode", "demo") == "demo" else 1, key="w_mode",
                        on_change=_on_change("mode", "w_mode"),
                        format_func=lambda x: "데모 (가짜 데이터)" if x == "demo" else "한국투자증권 API")
        with st.expander("🔑 API 키", expanded=(mode == "kis" and not cfg.get("app_key"))):
            st.markdown(f"App Key: {masked(cfg.get('app_key', ''))}  \nApp Secret: {masked(cfg.get('app_secret', ''))}"
                        f"  \nDART: {masked(cfg.get('dart_key', ''))}")
            st.text_input("App Key (새로 넣거나 바꿀 때만)", key="w_ak", type="password",
                          on_change=_on_change("app_key", "w_ak"))
            st.text_input("App Secret (새로 넣거나 바꿀 때만)", key="w_sk", type="password",
                          on_change=_on_change("app_secret", "w_sk"))
            st.radio("계좌 구분", ["real", "demo"], index=0 if cfg.get("env", "real") == "real" else 1, key="w_env",
                     on_change=_on_change("env", "w_env"), horizontal=True,
                     format_func=lambda x: "실전 (권장)" if x == "real" else "모의투자 (매우 느림)")
            st.text_input("DART 키 (선택)", key="w_dk", type="password", on_change=_on_change("dart_key", "w_dk"))
            st.caption("입력 후 Enter → 자동 저장. 키는 이 PC의 config.json에만 저장(조회 전용, 주문 기능 없음). "
                       "한투 접속 토큰도 24시간 자동 재사용됩니다.")
        with st.expander("📨 텔레그램 알림"):
            st.markdown(f"봇 토큰: {masked(cfg.get('tg_token', ''))}  \nchat id: {cfg.get('tg_chat') or '❌ 없음'}")
            st.text_input("봇 토큰 (BotFather가 준 값)", key="w_tg", type="password",
                          on_change=_on_change("tg_token", "w_tg", reset=False))
            if st.button("내 chat id 찾기 + 테스트 전송", disabled=not cfg.get("tg_token")):
                import telegram
                try:
                    cid = telegram.find_chat_id(cfg["tg_token"])
                    if not cid:
                        st.warning("텔레그램에서 내 봇에게 아무 메시지나 먼저 보낸 뒤 다시 누르세요.")
                    else:
                        save_cfg(tg_chat=cid)
                        telegram.send(cfg["tg_token"], cid, "✅ 종목 검색기 연결 완료. 장전 리포트가 여기로 옵니다.")
                        st.success(f"chat id {cid} 저장 + 테스트 메시지 전송")
                except Exception as e:
                    st.error(str(e))
        with st.expander("📱 폰에서 보기"):
            st.markdown(f"폰 비밀번호: {'✅ 설정됨' if cfg.get('pw_hash') else '❌ 없음(필수)'}")
            st.text_input("비밀번호 정하기/바꾸기", key="w_pw", type="password",
                          on_change=_on_change("pw_hash", "w_pw", transform=pw_hash, reset=False))
            for ip in local_ips():
                st.code(f"http://{ip}:8501" + ("  (Tailscale·외부용)" if ip.startswith("100.") else ""))
            st.caption("폰에서 한 번 로그인하면 주소에 유지 표시가 붙습니다. 그 상태로 '홈 화면에 추가'하면 "
                       "다음부터 비밀번호 없이 열립니다. 비밀번호를 바꾸면 모든 기기 로그인이 풀립니다.")
    else:
        st.caption("📱 원격 접속 중 — 키·비밀번호 변경은 PC에서만 가능합니다.")
        if st.button("이 기기 로그아웃"):
            ss.authed = False
            ss.keep = False
            st.query_params.clear()
            st.rerun()

with st.sidebar:
    if st.button("🩺 연결 진단", width="stretch"):
        st.session_state["_diag"] = True
mk = "kr"
SKINS = {"CLASSIC": ("#111111", "#f5c518", "#111111"),
         "LUXE": ("#0f1b33", "#d4af37", "#0f1b33"),
         "ROYAL": ("#0f1b33", "#f5c518", "#1b6e46")}
skin = cfg.get("skin", "ROYAL") if cfg.get("skin") in SKINS else "ROYAL"
hd, acc, pt = SKINS[skin]
st.markdown(f"<style>:root{{--hd:{hd};--acc:{acc};--pt:{pt}}}</style>"
            f"<div class='hdr'><b>종목 검색기</b><span class='sub'>THEME SCANNER · ANALYST</span>"
            f"<div class='skins'>{''.join(f'<span class={chr(39)}on{chr(39)}>{k}</span>' if k == skin else f'<span>{k}</span>' for k in SKINS)}</div></div>",
            unsafe_allow_html=True)


@st.cache_resource(show_spinner="준비 중…")
def get_ctx(mk, mode, app_key, app_secret, env, dart_key, fresh):
    data_dir = APP_DIR / ("data_demo" if mode == "demo" else "data")
    desc = {}
    if mode == "demo":
        from demo import FakeClient, demo_master
        client = FakeClient()
        stocks, themes = demo_master()
    else:
        from kis_client import KISClient
        from master import load_master
        client = KISClient(app_key, app_secret, env, data_dir)
        stocks, themes = load_master(data_dir)
    dart = Dart(dart_key if mode == "kis" else "", data_dir)
    anal = analyzer.analyze
    raw_themes = themes
    from themes_map import build_primary
    themes = build_primary(raw_themes, stocks)  # 종목당 대표(주력 사업) 테마 1개 — theme_override.csv 우선
    store = HistoryStore(client, data_dir, fresh_minutes=fresh)
    return dict(client=client, store=store, stocks=stocks, themes=themes, dart=dart, desc=desc,
                analyze=anal, data_dir=data_dir)


try:
    C = get_ctx(mk, cfg.get("mode", "demo"), cfg.get("app_key", ""), cfg.get("app_secret", ""),
                cfg.get("env", "real"), cfg.get("dart_key", ""), int(fresh))
except Exception as e:
    st.error(f"초기화 실패: {e}")
    st.stop()
client, store, stocks, themes, dart = C["client"], C["store"], C["stocks"], C["themes"], C["dart"]


def run_diag():
    out = [f"- 모드: **{cfg.get('mode')}** / 계좌: {cfg.get('env')} / 앱키 {masked(cfg.get('app_key', ''))}",
           f"- 종목 마스터: {len(stocks):,}종목, 테마 {themes['theme'].nunique():,}개 / {len(themes):,}건"]
    if cfg.get("mode") != "kis":
        out.append("- 데모 모드라 한투 연결은 검사하지 않습니다. 왼쪽 '데이터'를 한국투자증권 API로 바꾸세요.")
        return out
    try:
        client.token()
        out.append("- ✅ 접속 토큰 OK")
    except Exception as e:
        out.append(f"- ❌ 토큰: `{e}`")
        return out
    from datetime import timedelta as _td
    end = datetime.now()
    try:
        j = client.get("/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice", "FHKST03010100",
                       {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": "005930",
                        "FID_INPUT_DATE_1": (end - _td(days=40)).strftime("%Y%m%d"),
                        "FID_INPUT_DATE_2": end.strftime("%Y%m%d"), "FID_PERIOD_DIV_CODE": "D", "FID_ORG_ADJ_PRC": "0"})
        rows = j.get("output2") or []
        out.append(f"- 일봉 원본(삼성전자): rt_cd={j.get('rt_cd')} msg={j.get('msg_cd')} {j.get('msg1', '')} · {len(rows)}행")
        if rows:
            out.append(f"  - 첫 행 키: `{', '.join(list(rows[0].keys())[:8])}`")
            out.append(f"  - 첫 행 값: `{dict(list(rows[0].items())[:6])}`")
        df = client.daily_chart("005930", (end - _td(days=40)).strftime("%Y%m%d"), end.strftime("%Y%m%d"))
        out.append(f"- {'✅' if len(df) else '❌'} 일봉 변환: {len(df)}행" + (f", 마지막 {df.index[-1].date()} 종가 {df['close'].iloc[-1]:,.0f}" if len(df) else ""))
    except Exception as e:
        out.append(f"- ❌ 일봉: `{e}`")
    try:
        p = client.price("005930")
        out.append(f"- {'✅' if p.get('stck_prpr') else '❌'} 현재가: {p.get('stck_prpr')} ({p.get('prdy_ctrt')}%)")
    except Exception as e:
        out.append(f"- ❌ 현재가: `{e}`")
    return out


if ss.pop("_diag", False):
    with st.expander("🩺 연결 진단 결과 (이 화면을 캡처해 보내주세요)", expanded=True):
        with st.spinner("진단 중…"):
            st.markdown("\n".join(run_diag()))
S = ss.setdefault("S_kr", {})  # 화면 상태

if cfg.get("mode", "demo") == "demo":
    st.info("**데모 모드(가짜 시세)** 입니다. PC에서 왼쪽 설정 → '한국투자증권 API' + 키 입력 → 설정 저장.")


# ---------------- 지수 띠 + 실시간 자동 갱신 ----------------
def load_indices():
    try:
        return pd.read_csv(APP_DIR / "indices.csv", dtype=str).fillna("").to_dict("records")
    except Exception:
        return []


def refresh_indices():
    from kis_client import index_quote
    from demo import demo_index_quote
    q, bad = ss.setdefault("IDX", {}), ss.setdefault("IDX_BAD", set())
    fn = demo_index_quote if cfg.get("mode", "demo") == "demo" else index_quote
    for r in load_indices():
        for code in r["codes"].split():
            if (r["kind"], code) in bad:
                continue
            try:
                v = fn(client, r["kind"], code)
                if v["price"] > 0:
                    q[r["name"]] = v
                    break
                bad.add((r["kind"], code))
            except Exception:
                bad.add((r["kind"], code))
    ss.IDX_AT = time.time()
    ss.IDX_TIME = datetime.now().strftime("%H:%M:%S")


def index_strip():
    if time.time() - ss.get("IDX_AT", 0) > (interval if auto else 300):
        refresh_indices()
    q = ss.get("IDX", {})
    if not q:
        return
    chips = []
    for nm, v in q.items():
        c = v["chg"]
        cls = "up" if c > 0 else "dn" if c < 0 else ""
        arrow = "▲" if c > 0 else "▼" if c < 0 else ""
        px = f"{v['price']:,.2f}"
        chips.append(f"<div class='ix'><span>{nm}</span><b>{px}</b><i class='{cls}'>{arrow}{abs(c):.2f}%</i></div>")
    st.markdown(f"<div class='ixs'>{''.join(chips)}</div>"
                f"<div class='ixt'>지수 {ss.get('IDX_TIME', '')}{' · ⚡자동 ' + str(interval) + '초' if auto else ''}</div>",
                unsafe_allow_html=True)


st.fragment(run_every=interval if auto else None)(index_strip)()

S["shown_run"] = []  # 이번 화면에 그려진 종목 (자동 갱신 대상)


def _auto_tick():
    if time.time() - S.get("auto_at", time.time()) >= interval - 1 and S.get("shown"):
        S["auto_at"] = time.time()
        fetch_live(S["shown"][:80])
        st.rerun(scope="app")
    S.setdefault("auto_at", time.time())


if auto:
    st.fragment(run_every=interval)(_auto_tick)()


# ---------------- 공통 함수 ----------------
def fmt_px(x):
    return f"{x:,.0f}원"


def fmt_val(v):
    if not v:
        return ""
    return f"{v / 1e8:,.0f}억"


def sign_color(x):
    return f":red[{x:+.2f}%]" if x > 0 else f":blue[{x:+.2f}%]" if x < 0 else f"{x:+.2f}%"


def name_of(c):
    return stocks.loc[c, "name"] if c in stocks.index else c


def fetch_live(codes):
    live = S.setdefault("live", {})
    for c in dict.fromkeys(codes):
        try:
            p = client.price(c)
            live[c] = {"price": float(p.get("stck_prpr") or 0), "chg": float(p.get("prdy_ctrt") or 0),
                       "value": float(p.get("acml_tr_pbmn") or 0)}
        except Exception:
            pass
    S["live_at"] = datetime.now().strftime("%H:%M:%S")


def get_report(code, max_age=600):
    cache = S.setdefault("rep_cache", {})
    hit = cache.get(code)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    rep = C["analyze"](code, client, store, stocks, themes, S.get("metrics"), dart)
    cache[code] = (time.time(), rep)
    return rep


def chart(d, height=340, levels=None):
    fig = go.Figure([go.Candlestick(x=d.index, open=d["open"], high=d["high"], low=d["low"], close=d["close"],
                                    increasing_line_color="#d32f2f", decreasing_line_color="#1565c0", name="일봉")])
    for ma, col in (("ma20", "#f5a623"), ("ma60", "#2e7d32"), ("ma120", "#6a1b9a")):
        fig.add_scatter(x=d.index, y=d[ma], name=ma.upper(), line=dict(width=1.2, color=col))
    for y, lab, col, dash in (levels or []):
        fig.add_hline(y=y, line=dict(color=col, width=1.3, dash=dash), annotation_text=lab,
                      annotation_position="top left", annotation_font_size=11, annotation_font_color=col)
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=10, b=0), xaxis_rangeslider_visible=False,
                      legend=dict(orientation="h", y=1.05), dragmode=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def fetch_failed(hist, errs, total):
    """시세를 하나도 못 받았을 때 원인을 화면에 보여주고 True 반환."""
    if hist:
        return False
    st.error(f"시세를 하나도 받지 못했습니다 (요청 {total}종목, 오류 {len(errs)}건).")
    if errs:
        from collections import Counter
        top = Counter(errs.values()).most_common(3)
        st.markdown("**가장 많이 나온 오류**\n" + "\n".join(f"- `{m}` × {n}" for m, n in top))
    else:
        st.markdown("한투 서버는 응답했지만 일봉이 비어 있었습니다.")
    st.info("왼쪽 설정 맨 아래 **🩺 연결 진단**을 눌러 결과 화면을 캡처해 보내주세요.")
    return True


def rules():
    return F.merge_rules(cfg.get("rules", {}))


def price_cap():
    return int(rules().get("max_price", 0) or 0)


def over_cap(price):
    c = price_cap()
    return bool(c and price and price > c)


def cap_widget(key):
    """주가 상한 입력 (모든 탭·아침 텔레그램 공통, 자동 저장)."""
    opts = [0, 10000, 20000, 30000, 50000, 100000, 200000]
    cur = price_cap()
    if cur not in opts:
        opts.append(cur)
        opts.sort()

    def cb():
        save_cfg(rules={**cfg.get("rules", {}), "max_price": ss[key]})
        S["tm_cache"] = {}
    st.selectbox("💰 주가 상한 (이보다 비싼 종목 숨김)", opts, index=opts.index(cur), key=key, on_change=cb,
                 format_func=lambda v: "제한 없음" if v == 0 else f"{v:,}원 이하")


def timing_info(code):
    """종목의 세력 흔적 상태 + 바이 타이밍 + 이 종목 과거 검증."""
    cache = S.setdefault("tm_cache", {})
    hit = cache.get(code)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    df = store.get(code, 260)
    ev = F.evaluate(df, rules()) if len(df) >= 30 else None
    bt = F.buy_timing(df, ev, rules()) if len(df) >= 30 else None
    tb = F.timing_backtest(df, rules()) if len(df) >= 60 else None
    out = (ev, bt, tb)
    cache[code] = (time.time(), out)
    return out


def timing_levels(ev, bt):
    lv = [(bt["zone"][1], f"1차 {bt['zone'][0]:,.0f}~{bt['zone'][1]:,.0f}", "#2e7d32", "solid"),
          (bt["zone2"][1], f"2차 {bt['zone2'][0]:,.0f}~{bt['zone2'][1]:,.0f}", "#66bb6a", "dot"),
          (bt["breakout"], f"돌파 {bt['breakout']:,.0f}", "#ff6d00", "dash"),
          (bt["stop"], f"손절 {bt['stop']:,.0f}", "#1565c0", "dot")]
    return lv


def render_timing(ev, bt, tb):
    if bt is None:
        st.caption("바이 타이밍: 데이터 부족")
        return
    st_icon, st_name = F.STATUS[ev["status"]] if ev else ("⚪", "폭발 이력 없음(20일선 기준)")
    cmp = ""
    if tb and tb["n"]:
        a, b0 = tb["avg"] * 100, tb["base_avg"] * 100
        mx = max(abs(a), abs(b0), 0.1)
        def bar(v, col):
            col = col if v >= 0 else "#90caf9"
            return f"<i style='width:{max(abs(v) / mx * 60, 2):.0f}%;background:{col}'></i>"
        cmp = (f"<div class='cmp'><div style='font-size:12px;color:#888'>이 종목 과거 1년 · 10일 보유 기준 "
               f"(신호 {tb['n']}회, 승률 {tb['win']:.0%})</div>"
               f"<div class='row'><span>아무 날 매수</span>{bar(b0, '#b0bec5')}<b>{b0:+.1f}%</b></div>"
               f"<div class='row'><span>바이 타이밍</span>{bar(a, '#f5c518')}<b>{a:+.1f}%</b></div>"
               f"<div style='font-size:12.5px;font-weight:800;margin-top:2px'>차이 {a - b0:+.1f}%p"
               + (" · ⚠ 표본이 적어 참고만" if tb["n"] < 5 else "") + "</div></div>")
    elif tb is not None:
        cmp = "<div class='cmp' style='font-size:12px;color:#888'>이 종목은 과거 1년간 같은 신호가 없었습니다.</div>"
    flags = " · ".join(ev["flags"][:4]) if ev else ""
    st.markdown(
        f"<div class='tbox'><div style='font-size:12px;color:#888'>⏱ 바이 타이밍 · {st_icon} {st_name} · 기준 {bt['src']}</div>"
        f"<span class='vbox v-{bt['color']}'>{bt['verdict']}</span>"
        f"<div style='font-size:13px;margin-top:2px'>{bt['why']}</div>"
        f"<div class='tgrid'><div>1차 매수<b>{bt['zone'][0]:,.0f}~{bt['zone'][1]:,.0f}</b></div>"
        + (f"<div>2차(눌림)<b>{bt['zone2'][0]:,.0f}~{bt['zone2'][1]:,.0f}</b></div>" if bt['zone2'][1] < bt['zone'][0] else "")
        + f"<div>돌파 매수<b>{bt['breakout']:,.0f}</b></div><div>손절<b>{bt['stop']:,.0f}</b></div>"
        f"<div>목표 1·2<b>{bt['t1']:,.0f} · {bt['t2']:,.0f}</b></div><div>손익비<b>1 : {bt['rr']:.1f}</b></div></div>"
        + (f"<div class='flags'>{flags}</div>" if flags else "") + cmp + "</div>", unsafe_allow_html=True)


def render_report(rep, compact=False):
    lv = S.get("live", {}).get(rep["code"])
    price = lv["price"] if lv and lv["price"] else rep["chart"]["close"].iloc[-1]
    st.markdown(f"<span class='px'>{fmt_px(price)}</span>", unsafe_allow_html=True)
    if lv:
        st.markdown(f"전일 대비 {sign_color(lv['chg'])}")
    a, b = st.columns(2)
    st.caption("아래는 보조 점수표(추세·수급·재무)입니다. 매수 타이밍은 위 '⏱ 바이 타이밍'을 우선하세요.")
    for col, lab, key in ((a, "점수표 · 단기(1~4주)", "short"), (b, "점수표 · 중장기(3~12개월)", "mid")):
        r = rep[key]
        col.markdown(f"**{lab}**")
        col.markdown(f"<span class='vbox v-{r['verdict']}'>{r['verdict']}</span> &nbsp;점수 {r['score']:+d}",
                     unsafe_allow_html=True)
        col.caption(r["plan"])
    chart(rep["chart"], 300 if compact else 360, S.pop("_levels", None))
    with st.expander("판정 근거 (점수표)", expanded=not compact):
        for lab, key in (("단기", "short"), ("중장기", "mid")):
            st.markdown(f"**{lab}**")
            st.markdown("\n".join(f"- {w}" for w in rep[key]["why"]) or "- 해당 규칙 없음")
    with st.expander("단계별 상세", expanded=not compact):
        for title, items, one in rep["sections"]:
            st.markdown(f"**{title}**")
            st.markdown("\n".join(f"- **{k}**: {v}" for k, v in items))
            st.markdown(f"<div class='one'>한 줄 해석: {one}</div>", unsafe_allow_html=True)
            disc = rep.get("disclosures")
            if title.startswith("2단계") and isinstance(disc, pd.DataFrame) and len(disc):
                st.dataframe(disc, hide_index=True, width="stretch",
                             column_config={"링크": st.column_config.LinkColumn("링크", display_text="원문")})
    st.caption("규칙 기반 점검표 · 투자 권유 아님")


@st.dialog("종목 상세", width="large")
def show_detail(code):
    st.subheader(f"{name_of(code)} ({code})")
    try:
        with st.spinner("분석 중…"):
            rep = get_report(code)
    except Exception as e:
        st.error(f"분석 실패: {e}")
        return
    try:
        ev, bt, tb = timing_info(code)
        render_timing(ev, bt, tb)
        S["_levels"] = timing_levels(ev, bt) if bt else None
    except Exception as e:
        st.caption(f"바이 타이밍 계산 실패: {e}")
        S["_levels"] = None
    bx = S.get("box_map", {}).get(code)
    if bx and S.get("box_open") == code:
        import box as BX
        ic, lab = BX.STATUS[bx["status"]]
        st.info(f"📦 {ic} {lab} · 박스 {bx['W']}일 ({bx['start']:%m/%d}~) · 상단 {bx['top']:,.0f} / 하단 {bx['bottom']:,.0f} "
                f"(높이 {bx['height']:.0f}%) · 상단 터치 {bx['touch']}회 · 돌파일 거래대금 {bx['vol_x']:.1f}배\n\n"
                f"매수: 상단 {bx['entry']:,.0f} 부근 눌림 · 손절 {bx['stop']:,.0f} · 목표 {bx['target']:,.0f}")
        S["_levels"] = BX.levels(bx)
    theme_editor(code)
    render_report(rep, compact=True)


def theme_editor(code):
    from themes_map import all_main_names, save_override
    row = themes[themes["code"] == code]
    cur = row["theme"].iloc[0] if len(row) else "분류 없음"
    src = row["source"].iloc[0] if len(row) else "-"
    with st.expander(f"🏷 대표 테마: **{cur}** ({src}) — 틀리면 수정"):
        if len(row) and row["sub"].iloc[0]:
            st.caption(f"한투 세부 테마: {row['sub'].iloc[0]}")
        opts = list(dict.fromkeys(all_main_names() + sorted(themes["theme"].unique())))
        choices = ["(자동으로 되돌리기)"] + opts + ["직접 입력"]
        pick = st.selectbox("대표 테마", choices, index=choices.index(cur) if cur in choices else 0,
                            key=f"thsel_{code}")
        custom = st.text_input("직접 입력할 테마 이름", key=f"thtxt_{code}") if pick == "직접 입력" else ""
        if st.button("저장", key=f"thsave_{code}"):
            val = "" if pick == "(자동으로 되돌리기)" else (custom.strip() if pick == "직접 입력" else pick)
            save_override(code, name_of(code), val)
            st.cache_resource.clear()
            for k in ("groups", "rank", "force", "pre", "rep_cache", "tm_cache"):
                S.pop(k, None)
            st.success("저장했습니다. 검색·스캔을 다시 돌리면 반영됩니다. "
                       "아침 텔레그램에도 반영하려면 theme_override.csv 파일을 GitHub에 올리세요.")


ROLE = {"대장": ("L", "대장주"), "급등": ("H", "급등주"), "수혜": ("B", "수혜주"), "": ("N", "관련주")}


def pct_html(x, digits=2):
    """x: % 단위 숫자 → 빨강/파랑 화살표 표기"""
    if x > 0:
        return f"<span class='up'>▲ {x:.{digits}f}%</span>"
    if x < 0:
        return f"<span class='dn'>▼ {abs(x):.{digits}f}%</span>"
    return f"<span>{x:.{digits}f}%</span>"


def stock_card(code, role, price, chg, ret5, value, key, extra=""):
    """카드 한 장. 카드 아무 곳이나 누르면 차트·판정 팝업."""
    k, lab = ROLE[role]
    S["shown_run"].append(code)
    nm = name_of(code)
    sub = code
    chips = [f"5일 {pct_html(ret5, 1)}"]
    if value:
        chips.append(f"거래대금 <b>{fmt_val(value)}</b>")
    if extra:
        chips.append(extra)
    with st.container(key=f"card_{k}_{key}"):
        st.markdown(
            f"<div class='sc-top'><span class='pill p-{k}'>{lab}</span><span class='sc-code'>{sub}</span></div>"
            f"<div class='sc-name'>{nm}</div>"
            f"<div class='sc-px'>{fmt_px(price)}{pct_html(chg)}</div>"
            f"<div class='sc-chips'>{''.join(f'<span>{c}</span>' for c in chips)}</div>"
            f"<div class='sc-hint'>눌러서 차트 · 매수판단 보기 ›</div>", unsafe_allow_html=True)
        if st.button("상세", key=f"btn_{key}"):
            show_detail(code)


def card_grid(items, ncol=3):
    """items: [(code, role, price, chg%, ret5%, value, key, extra)] — PC 3열, 폰에서는 자동 1열."""
    for i in range(0, len(items), ncol):
        cols = st.columns(ncol)
        for col, it in zip(cols, items[i:i + ncol]):
            with col:
                stock_card(*it)


# ---------------- 관심 테마 / 테마 순위 캐시 ----------------
def watch_path():
    return C["data_dir"] / "watch_themes.json"


def load_watch():
    try:
        return set(json.loads(watch_path().read_text(encoding="utf-8")))
    except Exception:
        return set()


def save_watch(w):
    watch_path().parent.mkdir(parents=True, exist_ok=True)
    watch_path().write_text(json.dumps(sorted(w), ensure_ascii=False), encoding="utf-8")


def rank_cache_path():
    return C["data_dir"] / "theme_rank.pkl"


if "rank" not in S and rank_cache_path().exists():
    try:
        S["rank"], S["rank_idx"], S["rank_at"] = pd.read_pickle(rank_cache_path())
    except Exception:
        pass


def theme_card(r, watched):
    """테마 순위 카드. 카드를 누르면 테마 상세."""
    chg = r["chg"] * 100
    mv = int(r["move"])
    mv_html = (f"<span class='up'>▲{mv}</span>" if mv > 0 else f"<span class='dn'>▼{-mv}</span>" if mv < 0
               else "<span class='flat'>-</span>")
    tot = max(r["up"] + r["flat"] + r["down"], 1)
    wu, wf = r["up"] / tot * 100, r["flat"] / tot * 100
    chips = []
    for lab in ("1주", "1개월"):
        if pd.notna(r.get(lab)):
            chips.append(f"{lab} {pct_html(r[lab] * 100, 1)}")
    chips.append(f"{int(r['n'])}종목")
    k = "TU" if chg >= 0 else "TD"
    with st.container(key=f"card_{k}_{mk}_{r['theme_code']}"):
        st.markdown(
            f"<div class='tc-top'><span class='rk{' rk3' if r['rank'] <= 3 else ''}'>{r['rank']}</span>{mv_html}"
            f"<span class='cat'>{'★ ' if watched else ''}{r.get('category') or ''}</span></div>"
            f"<div class='sc-name'>{r['theme']}</div>"
            f"<div class='tc-chg {'up' if chg > 0 else 'dn' if chg < 0 else ''}'>{chg:+.2f}%</div>"
            f"<div class='bar'><i style='width:{wu:.1f}%;background:#e53935'></i>"
            f"<i style='width:{wf:.1f}%;background:#cfd2d6'></i><i style='flex:1;background:#1e88e5'></i></div>"
            f"<div class='bar-lab'><span class='up'>상승 {r['up']}</span><span>보합 {r['flat']}</span>"
            f"<span class='dn'>하락 {r['down']}</span></div>"
            f"<div class='sc-chips'>{''.join(f'<span>{c}</span>' for c in chips)}</div>", unsafe_allow_html=True)
        if st.button("열기", key=f"thb_{mk}_{r['theme_code']}"):
            S["sel_theme"] = r["theme"]
            st.rerun()


t_dt, t_usm, t_live, t_scan, t_anal, t_force, t_box, t_pre, t_us, t_flow, t_rank, t_bt, t_help = st.tabs(["🎯 단타", "🇺🇸 미장", "⚡ 실시간 테마", "STEP 1 · 수급 테마 검색", "STEP 2 · 종목 분석", "◆ 세력 흔적 스캔 · 매집 각인", "📦 박스권 돌파", "⏰ 장전 08:30", "🇺🇸 전날 미국장", "📡 장중 수급", "🔥 테마 순위", "백테스트", "사용법"])

# ================= 테마 순위 (알파스퀘어식) =================
with t_rank:
    all_codes = list(dict.fromkeys(themes["code"]))
    if not S.get("sel_theme"):
        c1, c2 = st.columns([3, 2])
        view = c1.segmented_control("보기", ["급상승테마", "관심테마"], default="급상승테마",
                                    key=f"view_{mk}", label_visibility="collapsed") or "급상승테마"
        q = c2.text_input("테마 검색", placeholder="🔍 테마 검색", label_visibility="collapsed", key=f"q_{mk}")
        with st.expander("🏷 대표 테마 점검 (종목별 주력 사업 테마)"):
            st.caption("한투 테마에서 '신규상장·지수·그룹·정치인' 같은 사업 무관 분류를 빼고, 남은 세부 테마로 "
                       "종목마다 대표 테마 1개를 정했습니다. 틀린 종목은 종목 카드 → 🏷 대표 테마에서 고치거나, "
                       "아래 CSV를 엑셀로 고쳐 code·name·theme 3열만 남겨 theme_override.csv 로 저장하면 됩니다.")
            chk = themes.merge(stocks[["name"]], left_on="code", right_index=True, how="left")
            st.dataframe(chk[["name", "code", "theme", "category", "source", "sub"]].rename(columns={
                "name": "종목", "code": "코드", "theme": "대표 테마", "category": "분류", "source": "방식",
                "sub": "한투 세부 테마"}), hide_index=True, width="stretch", height=260)
            st.download_button("전체 목록 CSV 받기", chk[["code", "name", "theme", "source", "sub"]].to_csv(
                index=False, encoding="utf-8-sig"), "대표테마_점검.csv", key="thcsv")
        with st.expander("🔄 테마 순위 갱신", expanded="rank" not in S):
            long = st.checkbox("6개월·12개월 수익률도 계산 (첫 실행 시 조회 3배)", key=f"long_{mk}")
            est = len(all_codes) * (3 if long else 1) / 12 / 60
            st.caption(f"대상 {len(all_codes):,}종목 · 첫 실행 약 {max(est, 0.1):.0f}~{max(est * 1.5, 1):.0f}분, "
                       f"이후 {int(fresh)}분 안에는 캐시 사용")
            if st.button("테마 순위 계산", type="primary", width="stretch"):
                bar = st.progress(0.0, text="시세 수집 중…")
                hist, errs = store.get_many(all_codes, 260 if long else 80, False,
                                            progress=lambda d, t: bar.progress(d / t, text=f"시세 수집 {d}/{t}"))
                rk, idx = rank_themes(hist, themes)
                at = datetime.now().strftime("%m/%d %H:%M")
                S.update(rank=rk, rank_idx=idx, rank_at=at, metrics=latest_metrics(hist).join(
                    stocks[["name", "market"]], how="left"))
                pd.to_pickle((rk, idx, at), rank_cache_path())
                bar.empty()
                st.rerun()
        rk = S.get("rank")
        if rk is not None and len(rk):
            watch = load_watch()
            v = rk
            if view == "관심테마":
                v = v[v["theme"].isin(watch)]
                if v.empty:
                    st.caption("관심 테마가 없습니다. 테마를 누르고 ☆ 관심을 누르세요.")
            if q:
                v = v[v["theme"].str.contains(q, case=False, regex=False)]
            n_show = 20 if view == "급상승테마" and not q else len(v)
            if len(v) > 20 and view == "급상승테마" and not q:
                n_show = st.select_slider("표시 개수", [20, 50, 100, len(v)], value=20, key=f"ns_{mk}")
            st.caption(f"기준 {rk.attrs.get('date', '')} 종가 · 계산 {S.get('rank_at', '')} · "
                       "테마 등락률 = 소속 종목 평균 · 테마를 누르면 종목 목록")
            rows = list(v.head(n_show).iterrows())
            for i in range(0, len(rows), 3):
                cols = st.columns(3)
                for col, (_, r) in zip(cols, rows[i:i + 3]):
                    with col:
                        theme_card(r, r["theme"] in watch)
        elif rk is not None:
            st.warning("계산된 테마가 없습니다(데이터 부족).")
    else:
        # ---------- 테마 상세 ----------
        th = S["sel_theme"]
        top = st.columns([1, 3, 1])
        if top[0].button("← 목록"):
            S["sel_theme"] = None
            st.rerun()
        watch = load_watch()
        if top[2].button("★ 관심 해제" if th in watch else "☆ 관심"):
            watch ^= {th}
            save_watch(watch)
            st.rerun()
        rk = S.get("rank")
        row = rk[rk["theme"] == th].iloc[0] if rk is not None and (rk["theme"] == th).any() else None
        top[1].markdown(f"<div class='thm'>{th}<small>{row['category'] if row is not None and row.get('category') else ''}</small></div>",
                        unsafe_allow_html=True)
        if C["desc"].get(th):
            st.caption(C["desc"][th])
        if row is not None:
            cells = "".join(
                f"<div>{lab}<b class='{'up' if row[lab] > 0 else 'dn'}'>{row[lab] * 100:+.2f}%</b></div>"
                if pd.notna(row[lab]) else f"<div>{lab}<b>-</b></div>" for lab in PERIODS)
            st.markdown(f"<div class='per'>{cells}</div>", unsafe_allow_html=True)
            idx = S.get("rank_idx", {}).get(th)
            if idx is not None:
                avail = [k for k, n in PERIODS.items() if len(idx) > n and pd.notna(row[k])]
                if avail:
                    per = st.segmented_control("기간", avail, default=avail[min(1, len(avail) - 1)],
                                               key=f"per_{mk}", label_visibility="collapsed") or avail[0]
                    seg = idx.iloc[-(PERIODS[per] + 1):]
                    seg = (seg / seg.iloc[0] - 1) * 100
                    colr = "#d32f2f" if seg.iloc[-1] >= 0 else "#1565c0"
                    fig = go.Figure(go.Scatter(x=seg.index, y=seg.values, fill="tozeroy", line=dict(color=colr)))
                    fig.update_layout(height=220, margin=dict(l=0, r=0, t=6, b=0), yaxis_ticksuffix="%",
                                      dragmode=False, showlegend=False)
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        mem = list(dict.fromkeys(themes.loc[themes["theme"] == th, "code"]))
        hist, _ = store.get_many(mem, 80)
        tbl = theme_stocks(hist, themes, th)
        s1, s2 = st.columns([3, 1])
        sort = s1.selectbox("정렬", ["거래대금 높은 순", "변동률 높은 순", "변동률 낮은 순", "현재가 높은 순",
                                    "5일 수익률 높은 순", "종목명 가나다 순"], key=f"sort_{mk}", label_visibility="collapsed")
        if s2.button("🔄 현재가", width="stretch"):
            fetch_live(tbl.index.tolist())
        if len(tbl):
            live = S.get("live", {})
            tbl["px"] = [live.get(c, {}).get("price") or tbl.at[c, "close"] for c in tbl.index]
            tbl["chg_now"] = [live[c]["chg"] / 100 if c in live else tbl.at[c, "chg"] for c in tbl.index]
            tbl["val_now"] = [live.get(c, {}).get("value") or tbl.at[c, "value"] for c in tbl.index]
            tbl["nm"] = [name_of(c) for c in tbl.index]
            key = {"거래대금 높은 순": ("val_now", False), "변동률 높은 순": ("chg_now", False),
                   "변동률 낮은 순": ("chg_now", True), "현재가 높은 순": ("px", False),
                   "5일 수익률 높은 순": ("ret5", False), "종목명 가나다 순": ("nm", True)}[sort]
            tbl = tbl.sort_values(key[0], ascending=key[1])
            st.caption(f"{len(tbl)}종목 · 현재가 {S.get('live_at', '일봉 종가 기준')} · 카드를 누르면 차트·매수판단")
            items = [(c, r["role"], r["px"], r["chg_now"] * 100, r["ret5"] * 100, r["val_now"], f"t_{mk}_{c}", "")
                     for c, r in tbl.iterrows()]
            if sort == "거래대금 높은 순":
                for j in range(0, len(items), 6):
                    if j:
                        st.markdown(f"<div class='sec'>거래대금 {j + 1}위~</div>", unsafe_allow_html=True)
                    card_grid(items[j:j + 6])
            else:
                card_grid(items)
        else:
            st.caption("종목 시세를 받지 못했습니다.")

# ================= 급등 스캔 =================
with t_scan:
    SC = {"ret5": 10, "volx": 2.0, "up": 3, "mcap": 1000, "n": 2000 if cfg.get("mode") == "kis" else 300, "topk": 5,
          **cfg.get("scan", {})}

    def _save_scan(name, key):
        def cb():
            save_cfg(scan={**cfg.get("scan", {}), name: ss[key]})
        return cb

    def sl(col, label, name, lo, hi, step, unit, fmt="{}"):
        cur = ss.get(f"sc_{name}", SC[name])
        return col.slider(f"{label} :red[**{fmt.format(cur)}{unit}**]", lo, hi, SC[name], step, key=f"sc_{name}",
                          on_change=_save_scan(name, f"sc_{name}"))

    locked = cfg.get("scan_lock", True)
    with st.container(key="panel_scan"):
        st.markdown("<div class='ptitle'>수급 테마 검색</div>", unsafe_allow_html=True)
        if locked:
            min_ret5, min_volx, min_up = SC["ret5"] / 100, float(SC["volx"]), int(SC["up"])
            min_mcap, n_univ, top_k = int(SC["mcap"]), int(SC["n"]), int(SC["topk"])
            force = False
            cap = price_cap()
            st.markdown(
                "<div class='lock'>"
                f"<span>5일 누적 <b>{SC['ret5']}%</b>↑</span><span>거래량 <b>{float(SC['volx']):.1f}배</b>↑</span>"
                f"<span>상승일 <b>{SC['up']}일</b>↑</span><span>시총 <b>{int(SC['mcap']):,}억</b>↑</span>"
                f"<span>분석 <b>{int(SC['n']):,}</b>종목</span><span>테마 <b>{SC['topk']}</b>개</span>"
                f"<span>주가 <b>{'제한 없음' if not cap else f'{cap:,}원 이하'}</b></span></div>", unsafe_allow_html=True)
        else:
            c = st.columns(2)
            min_ret5 = sl(c[0], "5일 누적 하한", "ret5", 5, 60, 1, "%") / 100
            min_volx = sl(c[1], "거래량 배수", "volx", 1.0, 5.0, 0.1, "x", "{:.1f}")
            c = st.columns(2)
            min_up = sl(c[0], "상승일 하한", "up", 1, 5, 1, "일")
            min_mcap = sl(c[1], "시총 하한", "mcap", 0, 10000, 100, "억")
            c = st.columns(2)
            n_univ = sl(c[0], "분석 종목수", "n", 100, 2500, 100, "")
            force = c[1].checkbox("캐시 무시(강제 재스캔)", key=f"fc_{mk}")
            top_k = sl(c[1], "표시 테마 수", "topk", 1, 15, 1, "")
            cap_widget("cap_scan")
            st.caption("조건은 바꾸는 즉시 저장됩니다. 첫 실행 2,000종목 약 3~4분, 이후 캐시.")
        st.toggle("🔒 조건 고정 (폰에서 스크롤하다 슬라이더가 움직이지 않게)", value=locked, key="scan_lock_t",
                  on_change=lambda: save_cfg(scan_lock=ss["scan_lock_t"]))
    b1, b2 = st.columns([3, 1])
    if b1.button("🔍 검색", type="primary", width="stretch", key=f"scan_{mk}"):
        univ = pick_universe(stocks, n_univ, min_mcap)
        bar = st.progress(0.0, text="시세 수집 중…")
        hist, errs = store.get_many(univ, 80, force,
                                    progress=lambda d, t: bar.progress(d / t, text=f"시세 수집 {d}/{t}"))
        if fetch_failed(hist, errs, len(univ)):
            bar.empty()
            st.stop()
        metrics = latest_metrics(hist)
        cand, groups, no_theme, m, _ = scan(stocks, themes, metrics, min_ret5, min_volx, min_up, top_k)
        S.update(metrics=m, scan_m=m, groups=groups, cand=cand, no_theme=no_theme, scan_errs=errs, rep_cache={})
        bar.progress(1.0, text="현재가 갱신 중…")
        fetch_live([c for g in groups for c, _ in theme_members(g)] + list(no_theme))
        bar.empty()
        st.rerun()
    if "groups" in S and b2.button("🔄 시세", width="stretch", key=f"lv_{mk}"):
        fetch_live([c for g in S["groups"] for c, _ in theme_members(g)] + list(S["no_theme"]))

    if "groups" in S:
        m, groups, cand = S.get("scan_m", S["metrics"]), S["groups"], S["cand"]
        live = S.get("live", {})
        st.caption(f"후보 {len(cand)}개 · 테마 {len(groups)}개 · 일봉 {m['date'].max() if len(m) else '-'}"
                   f" · 현재가 {S.get('live_at', '-')} · 조회 실패 {len(S['scan_errs'])}건 · **종목을 누르면 차트·판정**")

        def item(code, role, key):
            r = m.loc[code]
            lv = live.get(code, {})
            extra = "🆕 신고가" if r.get("newhigh") else ""
            return (code, role, lv.get("price") or r["close"], lv.get("chg", r["ret1"] * 100), r["ret5"] * 100,
                    lv.get("value") or 0, key, extra)

        for i, g in enumerate(groups):
            with st.container(border=True):
                st.markdown(f"<div class='thead'><span class='tn'>{g['theme']}</span>"
                            f"<span>오늘 {g.get('day1', 0)*100:+.1f}%</span><span>5일 {g['avg5']*100:+.1f}%</span>"
                            f"<span>5일 상승 {g['breadth']*100:.0f}% · {g['n_members']}종목</span>"
                            f"<span>급등 {len(g['hits'])}</span></div>", unsafe_allow_html=True)
                mem = theme_members(g)
                lead = [x for x in mem if x[1] in ("대장", "급등")]
                ben = [x for x in mem if x[1] == "수혜"]
                st.markdown("<div class='sec'>👑 대장주 · 급등주</div>", unsafe_allow_html=True)
                def _ok(c, rl):
                    return rl == "대장" or not over_cap(live.get(c, {}).get("price") or m.loc[c, "close"])
                lead = [x for x in lead if x[0] in m.index and _ok(*x)]
                ben = [x for x in ben if x[0] in m.index and _ok(*x)]
                card_grid([item(c, rl, f"s_{mk}_{i}_{c}") for c, rl in lead if c in m.index])
                if ben:
                    st.markdown("<div class='sec'>🤝 수혜주 (같은 테마에서 따라 오르는 종목)</div>", unsafe_allow_html=True)
                    card_grid([item(c, rl, f"s_{mk}_{i}_{c}") for c, rl in ben if c in m.index])
                if dart.enabled:
                    dl = S.setdefault("dart_leader", {})
                    if g["leader"] not in dl:
                        try:
                            dd = dart.recent(g["leader"], 30)
                            dl[g["leader"]] = f"{dd.iloc[0]['일자']} {dd.iloc[0]['공시']}" if len(dd) else ""
                        except Exception:
                            dl[g["leader"]] = ""
                    if dl[g["leader"]]:
                        st.caption(f"📢 대장주 최근 공시: {dl[g['leader']]}")
        if S["no_theme"]:
            with st.container(border=True):
                st.markdown("<div class='thead'><span class='tn'>테마 분류 없는 급등 후보</span></div>", unsafe_allow_html=True)
                card_grid([item(c, "급등", f"n_{mk}_{c}") for c in S["no_theme"] if c in m.index])
        st.caption("대장주: 테마 내 상승률+거래대금 1위 · 급등주: 검색 조건 통과 · 수혜주: 같은 테마에서 따라 오르는 종목. "
                   "조건 특성상 '이미 오른 종목'이 잡힙니다.")

# ================= 종목 분석 =================
with t_anal:
    opts = list(dict.fromkeys(c for g in S.get("groups", []) for c, _ in theme_members(g)))
    pick = st.multiselect("급등 스캔 결과에서 선택", opts, format_func=name_of, key=f"pk_{mk}")
    typed = st.text_area("또는 종목명/코드 입력 (여러 개는 줄바꿈·쉼표)", height=80, key=f"ty_{mk}",
                         placeholder="예) 삼성전자, 005930")

    def resolve(tok):
        tok = tok.strip()
        if not tok:
            return None
        if tok.upper() in stocks.index:
            return tok.upper()
        if tok in stocks.index:
            return tok
        exact = stocks.index[stocks["name"] == tok]
        if len(exact):
            return exact[0]
        part = stocks.index[stocks["name"].str.contains(tok, case=False, regex=False)]
        if len(part):
            return part[0]
        return None

    if st.button("분석하기", type="primary", key=f"an_{mk}"):
        toks = [t for t in typed.replace(",", "\n").split("\n") if t.strip()]
        codes = list(dict.fromkeys(pick + [c for c in map(resolve, toks) if c]))
        bad = [t for t in toks if not resolve(t)]
        if bad:
            st.warning(f"찾지 못함: {', '.join(bad)}")
        fetch_live(codes)
        S["reports"] = []
        for i, code in enumerate(codes):
            with st.spinner(f"{name_of(code)} 분석 중… ({i+1}/{len(codes)})"):
                try:
                    S["reports"].append(get_report(code, max_age=0))
                except Exception as e:
                    st.error(f"{code}: {e}")
    for rep in S.get("reports", []):
        with st.expander(f"📄 {rep['name']} — 단기 {rep['short']['verdict']} / 중장기 {rep['mid']['verdict']}",
                         expanded=True):
            try:
                ev, bt, tb = timing_info(rep["code"])
                render_timing(ev, bt, tb)
                S["_levels"] = timing_levels(ev, bt) if bt else None
            except Exception:
                S["_levels"] = None
            render_report(rep)
            st.download_button("리포트 저장 (.md)", analyzer.report_markdown(rep),
                               f"{rep['code']}_{rep['date']}.md", key=f"dl_{mk}_{rep['code']}")
    st.caption("판정: 점수 4↑ 매수 / 2~3 분할매수 / 0~1 관망 / 음수 회피. 투자 권유 아님.")

# ================= 세력 흔적 스캔 · 매집 각인 =================
def run_force_scan(univ, force_reload=False, bar=None):
    hist, errs = store.get_many(univ, 80, force_reload,
                                progress=(lambda d, t: bar.progress(d / t, text=f"시세 수집 {d}/{t}")) if bar else None)
    if fetch_failed(hist, errs, len(univ)):
        st.stop()
    R = rules()
    rows = []
    for code, df in hist.items():
        ev = F.evaluate(df, R)
        if ev:
            rows.append((code, ev, F.buy_timing(df, ev, R)))
    rot, days = F.rotation_board(hist, themes, stocks["name"].to_dict())
    S["force"] = {"rows": rows, "rot": rot, "days": days, "mkt": F.market_trend(hist),
                  "at": datetime.now().strftime("%m/%d %H:%M"), "n": len(hist), "errs": len(errs)}
    S["force_hist"] = hist
    S["metrics"] = latest_metrics(hist).join(stocks[["name", "market"]], how="left")
    S["tm_cache"] = {}


def force_card(code, ev, bt, key):
    stt = ev["status"]
    icon, label = F.STATUS[stt]
    S["shown_run"].append(code)
    lv = S.get("live", {}).get(code, {})
    price = lv.get("price") or ev["close"]
    chg = lv.get("chg")
    b = ev["base"]
    chips = [f"폭발 {b['date']:%m/%d} ({ev['days']}일 전)", f"기준 거래대금 <b>{b['value'] / 1e8:,.0f}억</b>",
             f"유지선 <b>{ev['hold_px']:,.0f}</b>"]
    with st.container(key=f"card_F{stt}_{key}"):
        st.markdown(
            f"<div class='fc-top'><span class='fpill f-{stt}'>{icon} {label}</span><span class='sc-code'>{code}</span></div>"
            f"<div class='sc-name'>{name_of(code)}</div>"
            f"<div class='sc-px'>{fmt_px(price)}{pct_html(chg) if chg is not None else ''}</div>"
            f"<div class='sc-chips'>{''.join(f'<span>{c}</span>' for c in chips)}</div>"
            f"<div class='flags'>{' · '.join(ev['flags'][:2])}</div>"
            f"<div class='flags'><b>⏱ {bt['verdict']}</b> · 1차 {bt['zone'][0]:,.0f}~{bt['zone'][1]:,.0f} · 손절 {bt['stop']:,.0f}</div>"
            f"<div class='sc-hint'>눌러서 차트 · 바이 타이밍 ›</div>", unsafe_allow_html=True)
        if st.button("상세", key=f"btn_{key}"):
            show_detail(code)


with t_force:
    with st.container(key="panel_force"):
        st.markdown("<div class='ptitle'>세력 흔적 스캔 · 매집 각인</div>", unsafe_allow_html=True)
        st.caption("거래대금 폭발(기준 캔들) → 하방 거래량 없음 → 기준 캔들 가격 유지 → 수렴·아랫꼬리 → 상방 재점화. "
                   f"대상: STEP 1의 분석 종목수 {n_univ:,} · 시총 {min_mcap:,}억 이상")
        R0 = rules()

        def _save_rule(name, key):
            def cb():
                save_cfg(rules={**cfg.get("rules", {}), name: ss[key]})
                S["tm_cache"] = {}
            return cb

        with st.expander("⚙ 내 기준 (본인만의 지표) — 바꾸면 자동 저장"):
            c = st.columns(2)
            c[0].slider("폭발 기준: 거래대금이 20일 평균의 몇 배", 2.0, 10.0, float(R0["burst_mult"]), 0.5,
                        key="ru_burst_mult", on_change=_save_rule("burst_mult", "ru_burst_mult"))
            c[1].slider("폭발 최소 거래대금(억)", 10, 2000, int(R0["burst_min_eok"]), 10,
                        key="ru_burst_min_eok", on_change=_save_rule("burst_min_eok", "ru_burst_min_eok"))
            c = st.columns(2)
            c[0].slider("며칠 전 폭발까지 추적", 5, 60, int(R0["lookback"]), 1,
                        key="ru_lookback", on_change=_save_rule("lookback", "ru_lookback"))
            c[1].radio("유지선", ["mid", "low"], index=0 if R0["hold_line"] == "mid" else 1, horizontal=True,
                       format_func=lambda x: "기준 캔들 몸통 중간" if x == "mid" else "기준 캔들 저가",
                       key="ru_hold_line", on_change=_save_rule("hold_line", "ru_hold_line"))
            c = st.columns(2)
            c[0].slider("하방 거래량: 하락일 거래량 ≥ 기준일의", 0.2, 1.0, float(R0["down_ratio"]), 0.05,
                        key="ru_down_ratio", on_change=_save_rule("down_ratio", "ru_down_ratio"))
            c[1].slider("거래 잠잠: 최근 3일 평균 ≤ 기준일의", 0.1, 0.8, float(R0["quiet_ratio"]), 0.05,
                        key="ru_quiet_ratio", on_change=_save_rule("quiet_ratio", "ru_quiet_ratio"))
            c = st.columns(2)
            c[0].slider("상방 재점화: 거래량 ≥ 직전 5일 평균의", 1.2, 5.0, float(R0["reignite_mult"]), 0.1,
                        key="ru_reignite_mult", on_change=_save_rule("reignite_mult", "ru_reignite_mult"))
            c[1].slider("손절 = 유지선 아래 %", 0.5, 8.0, float(R0["stop_pad"]), 0.5,
                        key="ru_stop_pad", on_change=_save_rule("stop_pad", "ru_stop_pad"))
            c = st.columns(3)
            modes = ["open", "near", "deep"]
            c[0].radio("1차 매수가 기준", modes, index=modes.index(R0.get("entry_mode", "open")),
                       format_func={"open": "시초가 부근(실제 체결)", "near": "종가 아래 지지(눌림)",
                                    "deep": "유지선까지 기다림(보수)"}.get,
                       key="ru_entry_mode", on_change=_save_rule("entry_mode", "ru_entry_mode"))
            c[1].slider("1차 하단: 전일 종가 대비 -%", 1.0, 10.0, float(R0.get("near_pct", 3.0)), 0.5,
                        key="ru_near_pct", on_change=_save_rule("near_pct", "ru_near_pct"))
            c[1].slider("1차 상단: 전일 종가 대비 +% (시초가 부근 모드)", 0.0, 5.0, float(R0.get("up_pct", 2.0)), 0.5,
                        key="ru_up_pct", on_change=_save_rule("up_pct", "ru_up_pct"))
            c[2].slider("최대 손절 폭(1차 매수가 대비 %)", 3.0, 15.0, float(R0.get("max_loss", 7.0)), 0.5,
                        key="ru_max_loss", on_change=_save_rule("max_loss", "ru_max_loss"))
            st.caption("기준을 바꾸면 다시 스캔하세요. 같은 기준으로 기록이 쌓여야 기준을 다듬을 수 있습니다(자료 15장).")
        if st.button("◆ 세력 흔적 스캔", type="primary", width="stretch"):
            bar = st.progress(0.0, text="시세 수집 중…")
            run_force_scan(pick_universe(stocks, n_univ, min_mcap), force, bar)
            bar.empty()
            st.rerun()

    FS = S.get("force")
    if FS:
        mkt = FS["mkt"]
        st.markdown(f"<div class='thead'><span class='tn'>결과</span><span>{FS['at']} · {FS['n']:,}종목</span>"
                    f"<span>시장 {mkt['label']} (20일선 위 {mkt['pct']:.0%})</span></div>", unsafe_allow_html=True)
        if len(FS["rot"]):
            with st.expander(f"🔄 3일 순환매 보드 ({' · '.join(f'{d:%m/%d}' for d in FS['days'])} 거래대금 상위 30)",
                             expanded=True):
                st.dataframe(FS["rot"].drop(columns=["점수"]).head(15), hide_index=True, width="stretch",
                             column_config={"D-2": st.column_config.NumberColumn("D-2", help="전전날 거래대금 상위 30 안 종목 수"),
                                            "D-1": st.column_config.NumberColumn("D-1"), "D-0": st.column_config.NumberColumn("D-0")})
                st.caption("같은 테마가 사흘 연속 거래대금 상위에 있으면 돈이 머무는 중, 오늘 빠졌으면 쉬는 중(순번 대기).")
        groups = {k: [r for r in FS["rows"] if r[1]["status"] == k and not over_cap(r[1]["close"])]
                  for k in ("fire", "hold", "watch", "broken")}
        for k in ("fire", "hold", "watch"):
            icon, label = F.STATUS[k]
            items = sorted(groups[k], key=lambda r: -r[1]["base"]["value"])
            st.markdown(f"<div class='sec'>{icon} {label} · {len(items)}종목</div>", unsafe_allow_html=True)
            if not items:
                st.caption("해당 없음")
            for i in range(0, len(items[:30]), 3):
                cols = st.columns(3)
                for col, (code, ev, bt) in zip(cols, items[i:i + 3]):
                    with col:
                        force_card(code, ev, bt, f"f_{k}_{code}")
        with st.expander(f"🔴 이탈 — 해석 폐기 · {len(groups['broken'])}종목"):
            items = groups["broken"][:30]
            for i in range(0, len(items), 3):
                cols = st.columns(3)
                for col, (code, ev, bt) in zip(cols, items[i:i + 3]):
                    with col:
                        force_card(code, ev, bt, f"f_b_{code}")
        st.caption("※ 거래량이 줄었다는 사실만으로 오른다고 단정하지 않습니다. 관심이 식은 경우도 같은 모양입니다(자료 9장).")

# ================= 장전 08:30 =================
def make_premarket():
    if not S.get("force_hist"):
        run_force_scan(pick_universe(stocks, n_univ, min_mcap))
    FS = S["force"]
    picks = PM.build_picks(S["force_hist"], stocks, themes, FS["rot"], FS["mkt"], rules(), top_n=8)
    S["pre"] = {"picks": picks, "at": datetime.now().strftime("%m/%d %H:%M"), "day": datetime.now().date(),
                "mkt": FS["mkt"]}
    S["pre_exp"] = {}


def refresh_expected():
    exp = S.setdefault("pre_exp", {})
    for p in S.get("pre", {}).get("picks", []):
        try:
            if cfg.get("mode", "demo") == "demo":
                import random
                px = p["prev_close"] * (1 + random.gauss(0.01, 0.03))
                exp[p["code"]] = {"price": round(px), "chg": (px / p["prev_close"] - 1) * 100}
            else:
                from kis_client import expected_price
                exp[p["code"]] = expected_price(client, p["code"])
        except Exception:
            pass
    S["pre_exp_at"] = datetime.now().strftime("%H:%M:%S")


def _pre_auto():
    now = datetime.now()
    if now.weekday() >= 5:
        return
    hm = now.hour * 100 + now.minute
    if 830 <= hm < 900:
        if S.get("pre", {}).get("day") != now.date():
            make_premarket()
            refresh_expected()
            st.rerun(scope="app")
        elif time.time() - S.get("pre_exp_ts", 0) > 120:
            S["pre_exp_ts"] = time.time()
            refresh_expected()
            st.rerun(scope="app")


# ================= 🎯 단타 (당일 매수·당일 매도) =================
def dt_rules():
    import daytrade as D
    return {**D.DT, **cfg.get("dt", {}), "max_price": price_cap()}


def make_daytrade():
    import daytrade as D
    univ = pick_universe(stocks, n_univ, min_mcap)
    bar = st.progress(0.0, text="시세 수집…")
    hist, errs = store.get_many(univ, 130, False,
                                progress=lambda d, t: bar.progress(d / t, text=f"시세 수집 {d}/{t}"))
    bar.empty()
    if fetch_failed(hist, errs, len(univ)):
        st.stop()
    us_hot, us_line = set(), ""
    try:
        from us_market import summary
        us_hot, us_line = summary(client, themes, stocks, demo=cfg.get("mode", "demo") == "demo")
    except Exception as e:
        us_line = f"🇺🇸 미국장 조회 실패: {e}"
    with st.spinner("주봉·SJ2 지지/저항 계산…"):
        res = D.build_picks(client, hist, stocks, themes, us_hot, dt_rules())
    S["dt"] = {**res, "us_line": us_line, "at": datetime.now().strftime("%m/%d %H:%M"), "hist": hist}


@st.dialog("단타 상세 · 일봉 SJ2 + 오늘 1분봉", width="large")
def dt_detail(p):
    import daytrade as D
    st.subheader(f"{p['name']} ({p['code']}) · {p['theme']} {p['role']}")
    st.caption(" · ".join(p["notes"]))
    try:
        import sizing as SZ
        st.markdown(SZ.short_line(SZ.make_plan(p["prev_close"], p["stop"], target=p["target"], rules=cfg), cfg)
                    .replace("💰 ", "💰 전일 종가 진입 시 ").replace("\n     ", "  \n"))
    except Exception:
        pass
    d = S["dt"]["hist"].get(p["code"])
    if d is not None and len(d):
        dd = d.copy()
        for n_ in (5, 20, 60, 120):
            dd[f"ma{n_}"] = dd["close"].rolling(n_).mean()
        lv = [(v, nm, "#c62828" if "주봉" in nm else "#e6a500", "solid" if "기준선" in nm else "dot")
              for v, nm in p["lines"]]
        st.markdown("<div class='sec'>일봉 · SJ2 선 (빨강 = 주봉 기준선/채널, 노랑 = 일봉 S/R)</div>", unsafe_allow_html=True)
        chart(dd.tail(90), 300, lv)
    st.markdown("<div class='sec'>오늘 1분봉 · VWAP · 신호 재생</div>", unsafe_allow_html=True)
    try:
        m = client.minute_today(p["code"], datetime.now().strftime("%H%M%S"))
    except Exception as e:
        st.caption(f"1분봉 조회 실패: {e}")
        return
    if m is None or len(m) < 22:
        st.caption("1분봉이 아직 부족합니다 (장 시작 후 20분 이상 지나야 판단).")
        return
    R = dt_rules()
    levels = [v for v, _ in p["lines"]]
    sm = D.minute_state(m, levels, R)
    tp = (m["high"] + m["low"] + m["close"]) / 3
    vwap = (tp * m["volume"]).cumsum() / m["volume"].cumsum()
    fig = go.Figure([go.Candlestick(x=m.index, open=m["open"], high=m["high"], low=m["low"], close=m["close"],
                                    increasing_line_color="#d32f2f", decreasing_line_color="#1565c0", name="1분")])
    fig.add_scatter(x=m.index, y=vwap, name="VWAP", line=dict(color="#6a1b9a", width=1.4))
    fig.add_scatter(x=m.index, y=m["close"].rolling(20).mean(), name="20선", line=dict(color="#f5a623", width=1))
    trades = D.backtest_minutes(m, levels, R)
    for t_ in trades:
        fig.add_annotation(x=pd.Timestamp(f"{m.index[0]:%Y-%m-%d} {t_['time']}"), y=t_["entry"], text="▲매수",
                           showarrow=True, arrowhead=2, ay=30, font=dict(color="#2e7d32", size=11))
    fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), xaxis_rangeslider_visible=False,
                      legend=dict(orientation="h", y=1.08), dragmode=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    trend = "1분봉 상승추세 ✔" if sm.get("trend") else "1분봉 추세 약함"
    box = f" · 박스 {sm['box'][0]:,.0f}~{sm['box'][1]:,.0f}" if sm.get("box") else ""
    st.markdown(f"**지금 {sm['price']:,.0f}원** · VWAP {sm['vwap']:,.0f} · {trend}{box}")
    if sm.get("sig"):
        pl = D.plan_from_signal(sm, R)
        st.success(f"🟢 {pl['kind']} 신호 ({pl['basis']} {pl['level']:,.0f}) → 목표 {pl['target']:,.0f} / 손절 {pl['stop']:,.0f}")
    else:
        st.info("지금은 신호 없음 — VWAP·1분 20선·박스 하단·SJ2 선 근처로 눌렸다가 양봉으로 버틸 때 신호")
    if trades:
        st.dataframe(pd.DataFrame([{"시각": t_["time"], "유형": t_["kind"], "기준": t_["basis"], "매수": round(t_["entry"]),
                                    "결과": t_["result"], "수익률%": round(t_["ret"], 2)} for t_ in trades]),
                     hide_index=True, width="stretch")
        st.caption("오늘 1분봉에 같은 규칙을 적용했을 때의 신호 재생 (수수료·슬리피지 제외)")


with t_dt:
    st.markdown("<div class='ptitle'>🎯 단타 후보 (당일 매수 · 당일 매도)</div>", unsafe_allow_html=True)
    st.caption("전일 대금이 들어온 주도 테마 → 대장·2등 → 일봉 상승추세 + SJ2 지지/저항으로 거르고, "
               "장중엔 1분봉 VWAP·박스 눌림에서 매수 신호. 종목을 누르면 일봉 SJ2 선과 오늘 1분봉.")
    with st.expander("⚙ 단타 기준 — 바꾸면 자동 저장"):
        import daytrade as _D
        DR = {**_D.DT, **cfg.get("dt", {})}

        def _sv(name, key):
            def cb():
                save_cfg(dt={**cfg.get("dt", {}), name: ss[key]})
            return cb
        c = st.columns(2)
        c[0].slider("전일 거래대금 하한(억)", 20, 2000, int(DR["min_value_eok"]), 10, key="dt_mv",
                    on_change=_sv("min_value_eok", "dt_mv"))
        c[1].slider("주도 테마 수", 1, 6, int(DR["top_themes"]), 1, key="dt_tt", on_change=_sv("top_themes", "dt_tt"))
        c = st.columns(2)
        c[0].slider("평소 대비 거래대금 배수", 1.0, 6.0, float(DR["min_vx"]), 0.5, key="dt_vx",
                    on_change=_sv("min_vx", "dt_vx"), help="전일 거래대금 ÷ 자기 20일 평균. 대형주 상시 대금을 걸러냄")
        c[1].slider("전일 등락률 하한(%)", 0.0, 15.0, float(DR["min_chg"]), 1.0, key="dt_mc",
                    on_change=_sv("min_chg", "dt_mc"))
        c = st.columns(2)
        c[0].slider("목표 %", 1.0, 5.0, float(DR["target"]), 0.5, key="dt_tg", on_change=_sv("target", "dt_tg"))
        c[1].slider("최대 손절 %", 0.5, 4.0, float(DR["stop"]), 0.5, key="dt_sp", on_change=_sv("stop", "dt_sp"))
        cap_widget("cap_dt")
        st.caption("텔레그램에도 같은 기준을 쓰려면 GitHub의 rules.json 에 \"dt\": {...} 로 같은 값을 넣으세요.")
    if st.button("🎯 단타 후보 만들기", type="primary", width="stretch", key="dt_go"):
        make_daytrade()
    DTS = S.get("dt")
    if DTS:
        st.caption(f"{DTS['at']} 기준 · 일봉은 전일까지 (장중엔 오늘 봉 포함)")
        if DTS.get("us_line"):
            st.markdown("<div class='one'>" + DTS["us_line"].replace("\n", "<br>") + "</div>", unsafe_allow_html=True)
        if not DTS["picks"]:
            st.info("전일 대금 유입 테마가 없습니다. ⚙에서 거래대금 하한을 낮춰 보세요.")
        for ti, t in enumerate(DTS["themes"]):
            with st.container(border=True):
                st.markdown(f"<div class='thead'><span class='tn'>{ti + 1}. {t['theme']}</span>"
                            f"<span>유입 {t['n']}종목</span><span>{t['value']:,.0f}억</span>"
                            f"<span>중앙 {t['chg']:+.1f}%</span>{'<span>🇺🇸 미국장 동반</span>' if t['us'] else ''}</div>",
                            unsafe_allow_html=True)
                for p in [x for x in DTS["picks"] if x["theme"] == t["theme"]]:
                    k = "Ffire" if p["trend"] and p["pts"] >= 2 else "Fhold" if p["trend"] else "Fwatch"
                    sr = " / ".join(x for x in (f"지지 {p['sup']:,.0f}" if p["sup"] else "",
                                                f"저항 {p['res']:,.0f}" if p["res"] else "") if x)
                    with st.container(key=f"card_{k}_dt_{p['code']}"):
                        st.markdown(
                            f"<div class='fc-top'><span class='fpill f-{'fire' if k == 'Ffire' else 'hold' if k == 'Fhold' else 'watch'}'>"
                            f"{'⭐ ' if k == 'Ffire' else ''}{p['role']}</span><span class='sc-code'>{p['code']}</span></div>"
                            f"<div class='sc-name'>{p['name']}</div>"
                            f"<div class='sc-px'>{fmt_px(p['prev_close'])}{pct_html(p['chg'], 1)}</div>"
                            f"<div class='sc-chips'><span>전일 <b>{p['value']:,.0f}억</b></span><span>{sr or 'S/R 없음'}</span>"
                            f"<span>목표 <b>{p['target']:,.0f}</b></span><span>손절 {p['stop']:,.0f}</span></div>"
                            f"<div class='flags'>{' · '.join(p['notes'][:3])}</div>", unsafe_allow_html=True)
                        if st.button("상세", key=f"dtb_{p['code']}"):
                            dt_detail(p)
    else:
        st.caption("버튼을 누르면 만듭니다. 텔레그램 07:30 메시지와 같은 방식입니다.")


# ================= 🇺🇸 미장 (지수 → 섹터 ETF → 종목, 스윙) =================
@st.dialog("미장 종목 · 일봉 SJ2 + 마스 피보", width="large")
def us_detail(sym):
    import us_report as UR
    R_ = S["usm"]
    a = R_["stocks"][sym]
    d = R_["data"][sym][0].copy()
    st.subheader(f"{'⭐ ' if a['star'] else ''}{sym}  ${a['close']:,.2f}  ({a['d1']:+.2f}%)")
    st.caption(f"1주 {a['w1']:+.1f}% · 1개월 {a['m1']:+.1f}% · {a['trend_txt']}")
    for n_ in (5, 20, 60, 120):
        d[f"ma{n_}"] = d["close"].rolling(n_).mean()
    c = a["close"]
    lv = [(v, nm, "#c62828" if "주봉" in nm else "#e6a500", "solid" if "기준선" in nm else "dot") for v, nm in a["lines"]]
    if a["fib"] and a["fib"]["channel"]:
        for k, v in a["fib"]["channel"]["levels"].items():
            if 0.85 * c < v < 1.18 * c:
                lv.append((v, f"피보 {k}", "#1565c0", "dash"))
    if a["box"]:
        lv.append((a["box"]["top"], "박스 상단", "#ff6d00", "solid"))
    chart(d.tail(150), 330, lv)
    sup_s = f"{a['sup']:,.2f}" if a["sup"] else "-"
    res_s = f"{a['res']:,.2f}" if a["res"] else "-"
    box_s = f"돌파·재테스트 (상단 {a['box']['top']:,.2f})" if a["box"] else "없음"
    fb = " (최근 5일 레벨 돌파↑)" if a.get("fib_break") else ""
    st.markdown(f"- **SJ2**: 지지 {sup_s} / 저항 {res_s}\n- **피보**: {a['fib_txt'] or '세트 없음'}{fb}\n- **박스**: {box_s}")
    st.markdown(UR.plan_line(UR.us_plan(a, cfg.get("sizing_us", {}))).replace("\n     ", "  \n"))
    st.caption("트레이딩뷰와 비교용 — SJ2 기준선1 " + (f"{a.get('b1'):,.2f}" if a.get("b1") else "없음")
               + " · 기준선2 " + (f"{a.get('b2'):,.2f}" if a.get("b2") else "없음"))
    if a["fib"] and a["fib"]["last"]:
        s_ = a["fib"]["last"]
        st.caption(f"피보 세트 {s_['no']}: 첫고점 {s_['first_high'][0]:%Y-%m-%d} {s_['first_high'][1]:,.2f} · "
                   f"변곡 {s_['inflection'][0]:%Y-%m-%d} {s_['inflection'][1]:,.2f} · 꼭지 {s_['top'][0]:%Y-%m-%d} {s_['top'][1]:,.2f}"
                   + (" (확인중)" if s_["conf"] else ""))


with t_usm:
    import us_report as UR
    st.markdown("<div class='ptitle'>🇺🇸 미장 · 지수 → 섹터 ETF → 종목</div>", unsafe_allow_html=True)
    st.caption("미국장 마감 기준 스윙 참고. 종목마다 일봉 추세 · SJ2 지지/저항 · 마스 피보나치 채널 · 박스권 돌파. "
               "⭐ = 상승추세 + (박스 돌파·재테스트 또는 피보 레벨 돌파). 텔레그램 07:00 리포트와 같은 계산.")
    if st.button("🇺🇸 미장 리포트 만들기 (1~2분)", type="primary", width="stretch", key="us_go"):
        with st.spinner("미국 지수·섹터 ETF·종목 일봉/주봉 받는 중…"):
            S["usm"] = UR.build(client, demo=cfg.get("mode", "demo") == "demo")
    USM = S.get("usm")
    if USM and USM["session"] is not None:
        sb = USM["sectors"]
        idx = sb[sb["index"]]
        st.markdown("<div class='lock'>" + "".join(
            f"<span>{r.sector} <b class='{'up' if r.d1 > 0 else 'dn'}'>{r.d1:+.2f}%</b></span>" for r in idx.itertuples())
            + f"<span>{USM['session']:%m/%d} 마감</span></div>", unsafe_allow_html=True)
        sec = sb[~sb["index"]].sort_values("d1", ascending=False)
        per = st.segmented_control("섹터 정렬", ["1일", "1주", "1개월"], default="1일", key="us_per") or "1일"
        col_ = {"1일": "d1", "1주": "w1", "1개월": "m1"}[per]
        sec = sec.sort_values(col_, ascending=False)
        pick = st.selectbox("섹터", [f"{r.sector} ({r.etf}) {getattr(r, col_):+.2f}%" for r in sec.itertuples()],
                            key="us_sec")
        row = sec.iloc[[f"{r.sector} ({r.etf}) {getattr(r, col_):+.2f}%" for r in sec.itertuples()].index(pick)]
        cards = []
        for h in row["holdings"]:
            a = USM["stocks"].get(h)
            if a:
                cards.append((h, a))
        cards.sort(key=lambda x: -x[1]["d1"])
        stars = sorted([(s_, a) for s_, a in USM["stocks"].items() if a["star"]], key=lambda x: -x[1]["d1"])
        for title, lst in ((f"{row['sector']} 종목", cards), ("⭐ 전체 섹터 중 차트 조건 충족", stars[:12])):
            st.markdown(f"<div class='sec'>{title}</div>", unsafe_allow_html=True)
            for i in range(0, len(lst), 3):
                cols = st.columns(3)
                for colx, (sym, a) in zip(cols, lst[i:i + 3]):
                    k = "Ffire" if a["star"] else "Fhold" if a["trend"] else "Fwatch"
                    chips = [x for x in (a["sup"] and f"지지 {a['sup']:,.2f}", a["res"] and f"저항 {a['res']:,.2f}",
                                         a["box"] and "📦 박스", a.get("fib_break") and "피보 돌파↑") if x]
                    with colx, st.container(key=f"card_{k}_us_{title[:2]}_{sym}"):
                        st.markdown(
                            f"<div class='fc-top'><span class='fpill f-{'fire' if k == 'Ffire' else 'hold' if k == 'Fhold' else 'watch'}'>"
                            f"{'⭐ ' if a['star'] else ''}{'상승추세' if a['trend'] else '추세 약함'}</span></div>"
                            f"<div class='sc-name'>{sym}</div>"
                            f"<div class='sc-px'>${a['close']:,.2f}{pct_html(a['d1'], 2)}</div>"
                            f"<div class='sc-chips'>{''.join(f'<span>{x}</span>' for x in chips)}</div>"
                            f"<div class='flags'>{a['fib_txt']}</div>", unsafe_allow_html=True)
                        if st.button("상세", key=f"usb_{title[:2]}_{sym}"):
                            us_detail(sym)
    elif USM:
        st.error("미국 시세를 받지 못했습니다. 한투 계정의 해외주식 시세 권한을 확인하세요.")
    with st.expander("📈 미국 ETF 상승·하락 TOP20 (레버리지·인버스·커버드콜·버퍼·크립토 제외)"):
        st.caption("한투 미국 종목 마스터의 ETF 전체(약 3~4천 개)를 훑어서 3~5분 걸립니다. 데모 모드는 대표 ETF 110여 개.")
        if st.button("ETF TOP20 계산", key="us_etf_go"):
            with st.spinner("ETF 시세 받는 중…"):
                S["us_etf"] = UR.etf_top(client, APP_DIR / "data", demo=cfg.get("mode", "demo") == "demo")
        ET = S.get("us_etf")
        if ET is not None and len(ET["table"]):
            pp = st.segmented_control("기간", ["1일", "1주", "1개월"], default="1일", key="us_etf_p") or "1일"
            cc = {"1일": "d1", "1주": "w1", "1개월": "m1"}[pp]
            t_ = ET["table"].dropna(subset=[cc]).sort_values(cc, ascending=False)
            show = lambda x: x[["symbol", "name", cc, "close"]].rename(
                columns={"symbol": "티커", "name": "이름", cc: f"{pp} %", "close": "종가($)"}).round(2)
            c1, c2 = st.columns(2)
            c1.markdown("**🔼 상승 TOP20**")
            c1.dataframe(show(t_.head(20)), hide_index=True, width="stretch")
            c2.markdown("**🔽 하락 TOP20**")
            c2.dataframe(show(t_.tail(20).iloc[::-1]), hide_index=True, width="stretch")


# ================= ⚡ 실시간 주도 테마 =================
def refresh_live_theme():
    import live_theme as LT
    rank, errs = LT.fetch_ranks(client, demo=cfg.get("mode", "demo") == "demo")
    pv = stocks["전일거래대금(억)"].to_dict() if "전일거래대금(억)" in stocks.columns else None
    brd = LT.board(rank, themes, top=8, prev_value=pv,
                   mcap=stocks["시가총액"].to_dict() if "시가총액" in stocks.columns else None)
    shown = set(rank["code"]) if len(rank) else set()
    peer = {}
    for b in brd[:5]:
        ps = LT.peers(b["theme"], themes, stocks, shown, 4)
        fetch_live(ps)
        peer[b["theme"]] = ps
    S["lt"] = {"board": brd, "peer": peer, "errs": errs, "n": len(rank), "at": datetime.now().strftime("%H:%M:%S")}


def lt_row(code, name, price, chg, value, key, tag=""):
    over = over_cap(price)
    with st.container(key=f"ltr_{key}"):
        st.markdown(
            f"<div class='lt-row{' over' if over else ''}'><span class='nm'>{tag}{name}</span>"
            f"<span class='pp'>{fmt_px(price)}</span><span class='cc'>{pct_html(chg, 1)}</span>"
            f"<span class='vv'>{value / 1e8:,.0f}억</span></div>" if value else
            f"<div class='lt-row{' over' if over else ''}'><span class='nm'>{tag}{name}</span>"
            f"<span class='pp'>{fmt_px(price)}</span><span class='cc'>{pct_html(chg, 1)}</span><span class='vv'></span></div>",
            unsafe_allow_html=True)
        if st.button("상세", key=f"ltb_{key}"):
            show_detail(code)


def LT_rv(b):
    import live_theme as LT
    return LT.rv_txt(b.get("rv")) or f"{b['value']:,.0f}억"


def render_live_theme():
    LTS = S.get("lt")
    if not LTS:
        return
    st.caption(f"{LTS['at']} 기준 · 거래대금·대금증가·상승률 상위 {LTS['n']}종목을 대표 테마로 묶음 "
               "(순위 = 평소 대비 대금 배수 + 동반 상승 종목 수, 대장 = 상승률×대금 배수 1등)"
               + (f" · 조회 실패: {'; '.join(LTS['errs'])}" if LTS["errs"] else ""))
    if not LTS["board"]:
        st.info("묶이는 테마가 없습니다 (장 시작 전이거나 순위 조회 실패).")
    for i, b in enumerate(LTS["board"]):
        with st.container(border=True):
            st.markdown(f"<div class='thead'><span class='tn'>{i + 1}. {b['theme']}</span>"
                        f"<span>상위권 {b['n_up']}종목 상승</span><span>중앙 {b['avg']:+.1f}%</span>"
                        f"<span>대금 {LT_rv(b)}</span></div>", unsafe_allow_html=True)
            for j, r in enumerate(b["rows"][:6]):
                lt_row(r["code"], r["name"], r["price"], r["chg"], r["value"], f"{i}_{j}_{r['code']}",
                       "<span class='tg'>대장</span>" if j == 0 else "")
            ps = LTS["peer"].get(b["theme"], [])
            lv = S.get("live", {})
            ps = [c for c in ps if c in lv and lv[c]["price"]]
            if ps:
                st.markdown("<div class='sec'>🤝 같은 테마 · 아직 상위권 밖 (덜 오른 종목)</div>", unsafe_allow_html=True)
                for c in ps:
                    lt_row(c, name_of(c), lv[c]["price"], lv[c]["chg"], lv[c]["value"], f"p{i}_{c}")
    if price_cap():
        st.caption(f"흐리게 보이는 종목 = 주가 상한 {price_cap():,}원 초과")


def _lt_tick():
    refresh_live_theme()
    render_live_theme()


with t_live:
    st.markdown("<div class='ptitle'>⚡ 실시간 주도 테마</div>", unsafe_allow_html=True)
    st.caption("지금 평소보다 대금이 몰리며 오르는 종목을 대표 테마로 묶었습니다. "
               "종목을 누르면 차트·매수 판단.")
    c1, c2 = st.columns([1, 1])
    lt_auto = c1.toggle("1분마다 자동 갱신", value=False, key="lt_auto")
    if c2.button("🔄 지금 갱신", key="lt_go", width="stretch") or "lt" not in S:
        with st.spinner("순위 조회 중…"):
            try:
                refresh_live_theme()
            except Exception as e:
                st.error(f"조회 실패: {e}")
    with st.expander("💰 주가 상한"):
        cap_widget("cap_live")
    if lt_auto:
        st.fragment(run_every=60)(_lt_tick)()
    else:
        render_live_theme()


# ================= 박스권 돌파 =================
with t_box:
    import box as BX
    st.markdown("<div class='ptitle'>📦 박스권 돌파 (일봉)</div>", unsafe_allow_html=True)
    st.caption("최근 15~120일 동안 종가가 못 넘던 상단(2번 이상 두드림)을 종가로 넘은 종목. "
               f"가장 긴 박스를 자동으로 찾습니다. 대상: STEP 1 설정 {n_univ:,}종목 · 시총 {min_mcap:,}억 이상")
    BR = {**BX.BOX_RULES, **cfg.get("box", {})}

    def _save_box(name, key):
        def cb():
            save_cfg(box={**cfg.get("box", {}), name: ss[key]})
        return cb

    with st.expander("⚙ 박스 기준 — 바꾸면 자동 저장"):
        c = st.columns(2)
        c[0].slider("최근 며칠 안의 돌파까지", 0, 10, int(BR["recent"]), 1, key="bx_recent",
                    on_change=_save_box("recent", "bx_recent"), help="0 = 오늘 돌파만")
        c[1].slider("박스 최대 길이(거래일)", 30, 120, int(BR["max_w"]), 10, key="bx_max_w",
                    on_change=_save_box("max_w", "bx_max_w"))
        c = st.columns(2)
        c[0].slider("박스 높이 상한(%)", 15, 150, int(BR["max_height"]), 5, key="bx_max_height",
                    on_change=_save_box("max_height", "bx_max_height"), help="상단 ÷ 하단(종가 하위 20%) − 1")
        c[1].slider("상단 터치 최소 횟수", 2, 5, int(BR["min_touch"]), 1, key="bx_min_touch",
                    on_change=_save_box("min_touch", "bx_min_touch"))
        c = st.columns(2)
        c[0].slider("추격 한도: 상단보다 몇 % 위까지", 3, 40, int(BR["max_chase"]), 1, key="bx_max_chase",
                    on_change=_save_box("max_chase", "bx_max_chase"))
        c[1].slider("돌파일 거래대금 하한(억)", 0, 500, int(BR["min_value_eok"]), 10, key="bx_min_value_eok",
                    on_change=_save_box("min_value_eok", "bx_min_value_eok"))
    if st.button("📦 박스권 돌파 찾기", type="primary", width="stretch", key="bx_run"):
        univ = pick_universe(stocks, n_univ, min_mcap)
        bar = st.progress(0.0, text="시세 수집…")
        hist, errs = store.get_many(univ, 130, False,
                                    progress=lambda d, t: bar.progress(d / t, text=f"시세 수집 {d}/{t}"))
        bar.empty()
        if fetch_failed(hist, errs, len(univ)):
            st.stop()
        res = BX.scan(hist, BR)
        S["box"] = {"rows": res, "at": datetime.now().strftime("%m/%d %H:%M"), "n": len(hist)}
        S["box_map"] = dict(res)
    B = S.get("box")
    if B:
        rows = [(c, r) for c, r in B["rows"] if not over_cap(r["close"])]
        cnt = {k: sum(1 for _, r in rows if r["status"] == k) for k in BX.STATUS}
        st.markdown(f"<div class='thead'><span class='tn'>{len(rows)}종목</span><span>{B['at']} · {B['n']:,}종목 중 · "
                    + " · ".join(f"{BX.STATUS[k][0]} {BX.STATUS[k][1]} {cnt[k]}" for k in BX.STATUS)
                    + "</span></div>", unsafe_allow_html=True)
        pick = st.segmented_control("보기", ["전체"] + [f"{BX.STATUS[k][0]} {BX.STATUS[k][1]}" for k in BX.STATUS],
                                    default="전체", key="bx_view") or "전체"
        keymap = {f"{BX.STATUS[k][0]} {BX.STATUS[k][1]}": k for k in BX.STATUS}
        view = [(c, r) for c, r in rows if pick == "전체" or r["status"] == keymap.get(pick)]
        if not view:
            st.info("조건에 맞는 종목이 없습니다. ⚙ 박스 기준에서 '최근 며칠'이나 '높이 상한'을 늘려 보세요.")
        cls = {"today": "Ffire", "hold": "Fhold", "retest": "Fwatch"}
        thm = themes.set_index("code")["theme"].to_dict() if len(themes) else {}
        for i in range(0, min(len(view), 60), 3):
            cols = st.columns(3)
            for col, (code, r) in zip(cols, view[i:i + 3]):
                ic, lab = BX.STATUS[r["status"]]
                chips = [f"박스 <b>{r['W']}일</b>", f"높이 {r['height']:.0f}%", f"터치 {r['touch']}회",
                         f"거래대금 <b>{r['vol_x']:.1f}배</b>"]
                when = "오늘" if r["days"] == 0 else f"{r['days']}일 전({r['date']:%m/%d})"
                with col, st.container(key=f"card_{cls[r['status']]}_box_{code}"):
                    st.markdown(
                        f"<div class='fc-top'><span class='fpill f-{'fire' if r['status'] == 'today' else 'hold' if r['status'] == 'hold' else 'watch'}'>"
                        f"{ic} {lab}</span><span class='sc-code'>{code}</span></div>"
                        f"<div class='sc-name'>{name_of(code)}</div>"
                        f"<div class='sc-px'>{fmt_px(r['close'])} <span class='sc-code'>상단 대비 {r['chase']:+.1f}%</span></div>"
                        f"<div class='sc-chips'>{''.join(f'<span>{x}</span>' for x in chips)}</div>"
                        f"<div class='flags'>{thm.get(code, '')} · 돌파 {when} · 상단 {r['top']:,.0f}</div>"
                        f"<div class='flags'><b>매수 {r['entry']:,.0f} 부근 · 손절 {r['stop']:,.0f} · 목표 {r['target']:,.0f}</b></div>"
                        f"<div class='sc-hint'>눌러서 차트(박스선) ›</div>", unsafe_allow_html=True)
                    if st.button("상세", key=f"bxb_{code}"):
                        S["box_open"] = code
                        show_detail(code)
        if len(view) > 60:
            st.caption(f"상위 60개만 표시 (전체 {len(view)}개). 기준을 좁히면 줄어듭니다.")
    else:
        st.caption("버튼을 누르면 스캔합니다. 첫 실행은 시세 수집 때문에 몇 분 걸리고 이후엔 캐시로 빠릅니다.")


with t_pre:
    st.markdown("<div class='ptitle'>⏰ 장전 08:30 선별 종목</div>", unsafe_allow_html=True)
    st.caption("전일 종가까지의 '세력 흔적' 상태 + 3일 순환매 + 추세로 고르고, 08:30~09:00에는 예상체결가로 "
               "시초 대응을 정합니다. 전날 장 마감 후 언제든 미리 만들 수 있습니다.")
    c1, c2 = st.columns(2)
    if c1.button("📋 장전 리포트 만들기", type="primary", width="stretch"):
        with st.spinner("선별 중…"):
            make_premarket()
            refresh_expected()
    if "pre" in S and c2.button("🔄 예상체결가 갱신", width="stretch"):
        refresh_expected()
    st.toggle("08:30 자동 생성 (앱이 켜져 있을 때 · 09:00까지 2분마다 예상체결가 갱신)",
              value=bool(cfg.get("pre_auto", False)), key="w_pre_auto",
              on_change=_on_change("pre_auto", "w_pre_auto", reset=False))
    if cfg.get("pre_auto"):
        st.fragment(run_every=60)(_pre_auto)()
    P = S.get("pre")
    if P:
        exp = S.get("pre_exp", {})
        st.markdown(f"<div class='thead'><span class='tn'>{len(P['picks'])}종목</span><span>생성 {P['at']}</span>"
                    f"<span>시장 {P['mkt']['label']}</span>"
                    + (f"<span>예상체결 {S.get('pre_exp_at', '')}</span>" if exp else "") + "</div>",
                    unsafe_allow_html=True)
        if not P["picks"]:
            st.info("조건을 만족하는 종목이 없습니다. 무리하게 고르지 않는 것도 기준입니다.")
        for i, p in enumerate(P["picks"], 1):
            bt = p["bt"]
            icon, label = F.STATUS[p["status"]]
            e = exp.get(p["code"])
            exp_txt = (f"예상체결 <b>{e['price']:,.0f}원</b> {pct_html(e['chg'])}" if e and e.get("price") else
                       "예상체결가: 08:30 이후 갱신")
            st.markdown(
                f"<div class='pick'><div class='fc-top'><span class='fpill f-{p['status']}'>{i}. {icon} {label}</span>"
                f"<span class='sc-code'>{p['code']} · {p['theme']}</span></div>"
                f"<div class='pn'>{p['name']}</div>"
                f"<div style='font-size:13.5px'>전일 종가 <b>{p['prev_close']:,.0f}원</b> · {exp_txt}</div>"
                f"<div class='tgrid'><div>1차 매수<b>{bt['zone'][0]:,.0f}~{bt['zone'][1]:,.0f}</b></div>"
        + (f"<div>2차(눌림)<b>{bt['zone2'][0]:,.0f}~{bt['zone2'][1]:,.0f}</b></div>" if bt['zone2'][1] < bt['zone'][0] else "")
        + f"<div>돌파 매수<b>{bt['breakout']:,.0f}</b></div><div>손절<b>{bt['stop']:,.0f}</b></div>"
                f"<div>목표<b>{bt['t1']:,.0f} · {bt['t2']:,.0f}</b></div></div>"
                f"<div class='flags'>{' · '.join(p['why'])}</div>"
                f"<div class='plan'>🧭 {PM.open_plan(p, e)}</div></div>", unsafe_allow_html=True)
            if st.button(f"📈 {p['name']} 차트 · 바이 타이밍", key=f"pre_{p['code']}"):
                show_detail(p["code"])
        txt = PM.telegram_text(P["picks"], P["mkt"], P["at"])
        if cfg.get("tg_token") and cfg.get("tg_chat") and st.button("📨 텔레그램으로 보내기", key="pre_tg"):
            import telegram
            try:
                plan = "\n".join(f"{i}. {p['name']}: {PM.open_plan(p, exp.get(p['code']))}"
                                  for i, p in enumerate(P["picks"], 1))
                telegram.send(cfg["tg_token"], cfg["tg_chat"], txt + ("\n\n🧭 시초 대응\n" + plan if plan else ""))
                st.toast("텔레그램 전송 완료 ✅")
            except Exception as e:
                st.error(str(e))
        with st.expander("📨 메시지로 복사 (카톡·텔레그램 붙여넣기용)"):
            st.code(txt, language=None)
            st.download_button("텍스트 저장", txt, f"장전선별_{P['day']}.txt", key="pre_dl")
    st.caption("규칙 기반 자동 선별이며 수익을 보장하지 않습니다. 시초 갭이 크면 추격하지 않는 것이 기본값입니다.")

# ================= 장중 수급 =================
def _flow_fns():
    if cfg.get("mode", "demo") == "demo":
        from demo import demo_flow_rank, demo_investor_estimate, demo_program_flow
        return demo_flow_rank, demo_investor_estimate, demo_program_flow
    from kis_client import flow_rank, investor_estimate, program_flow
    return flow_rank, investor_estimate, program_flow


def refresh_flow(codes):
    fr, ie, pf = _flow_fns()
    out = {"rank": {}, "stocks": {}, "at": datetime.now().strftime("%H:%M:%S")}
    for who in ("1", "2"):
        try:
            out["rank"][who] = fr(client, who, S.get("flow_mkt", "0000"), 20)
        except Exception as e:
            out["rank"][who] = str(e)
    for c in codes:
        try:
            out["stocks"][c] = (ie(client, c), pf(client, c))
        except Exception as e:
            out["stocks"][c] = str(e)
    S["flow"] = out


def _flow_tick():
    if time.time() - S.get("flow_ts", 0) >= interval - 1:
        S["flow_ts"] = time.time()
        refresh_flow(S.get("flow_codes", []))
        st.rerun(scope="app")


with t_flow:
    st.markdown("<div class='ptitle'>📡 장중 수급</div>", unsafe_allow_html=True)
    st.caption("외국인·기관 = 거래소 '추정 가집계'(장중 정해진 시각마다 갱신, 확정치는 장 마감 후). "
               "프로그램 매매 = 체결 기준으로 실시간에 가까움. 왼쪽 ⚡ 실시간 자동 갱신을 켜면 주기적으로 다시 받습니다.")
    pre_codes = [p["code"] for p in S.get("pre", {}).get("picks", [])]
    c1, c2 = st.columns([3, 1])
    extra = c1.text_input("추가로 볼 종목 (이름·코드, 쉼표로)", key="flow_extra", placeholder="예) 삼성전자, 042700")
    S["flow_mkt"] = c2.selectbox("시장", ["0000", "0001", "1001"], key="flow_mkt_sel",
                                 format_func={"0000": "전체", "0001": "코스피", "1001": "코스닥"}.get)
    ex_codes = []
    for tok in [t.strip() for t in extra.split(",") if t.strip()]:
        hit = stocks.index[(stocks.index == tok) | (stocks["name"] == tok)]
        if len(hit):
            ex_codes.append(hit[0])
    S["flow_codes"] = list(dict.fromkeys(pre_codes + ex_codes))
    if st.button("🔄 수급 불러오기", type="primary", width="stretch"):
        with st.spinner("조회 중…"):
            refresh_flow(S["flow_codes"])
    if auto and "flow" in S:
        st.fragment(run_every=interval)(_flow_tick)()
    FL = S.get("flow")
    if FL:
        st.markdown(f"<div class='thead'><span class='tn'>수급</span><span>{FL['at']} 기준</span></div>",
                    unsafe_allow_html=True)
        if FL["stocks"]:
            st.markdown("<div class='sec'>⏰ 장전 선별 · 관심 종목</div>", unsafe_allow_html=True)
            items = list(FL["stocks"].items())
            for i in range(0, len(items), 3):
                cols = st.columns(3)
                for col, (code, v) in zip(cols, items[i:i + 3]):
                    with col, st.container(key=f"card_N_flow_{code}"):
                        if isinstance(v, str):
                            st.markdown(f"<div class='sc-name'>{name_of(code)}</div><div class='flags'>조회 실패: {v}</div>",
                                        unsafe_allow_html=True)
                            continue
                        iv, pg = v
                        f_, o_, amt = iv.get("frgn", 0), iv.get("orgn", 0), pg.get("amt", 0) / 100
                        both = f_ > 0 and o_ > 0
                        tag = ("<span class='fpill f-fire'>외인·기관 동반 매수</span>" if both else
                               "<span class='fpill f-hold'>한쪽 매수</span>" if (f_ > 0 or o_ > 0) else
                               "<span class='fpill f-broken'>매도 우위</span>")
                        st.markdown(
                            f"<div class='fc-top'>{tag}<span class='sc-code'>{code}</span></div>"
                            f"<div class='sc-name'>{name_of(code)}</div>"
                            + (f"<div class='sc-px'>{fmt_px(pg['price'])}{pct_html(pg['chg'])}</div>" if pg.get("price") else "")
                            + f"<div class='sc-chips'><span>외국인 <b>{f_:+,.0f}주</b></span><span>기관 <b>{o_:+,.0f}주</b></span>"
                              f"<span>프로그램 <b>{amt:+,.1f}억</b></span></div>", unsafe_allow_html=True)
        elif not pre_codes:
            st.caption("장전 리포트를 만들거나 위에 종목을 입력하면 종목별 수급 카드가 나옵니다.")
        cols = st.columns(2)
        for col, (who, lab, key) in zip(cols, (("1", "외국인", "frgn"), ("2", "기관", "orgn"))):
            with col:
                st.markdown(f"<div class='sec'>{lab} 순매수 상위 (가집계)</div>", unsafe_allow_html=True)
                df = FL["rank"].get(who)
                if isinstance(df, str):
                    st.caption(f"조회 실패: {df}")
                elif df is not None and len(df):
                    show = pd.DataFrame({"종목": df["name"], "순매수(억)": (df[key] / 100).round(1),
                                         "등락률": df["chg"].round(2), "현재가": df["price"]})
                    st.dataframe(show, hide_index=True, width="stretch",
                                 column_config={"등락률": st.column_config.NumberColumn(format="%+.2f%%"),
                                                "현재가": st.column_config.NumberColumn(format="%,d")})
                else:
                    st.caption("데이터 없음 (장 시작 전이거나 첫 집계 전)")

# ================= 전날 미국장 → 국장 테마 =================
@st.cache_data(ttl=1800, show_spinner=False)
def load_us(_client, demo, stamp):
    from us_market import fetch_us
    return fetch_us(_client, demo=demo)


with t_us:
    st.markdown("<div class='ptitle'>🇺🇸 전날 미국장 → 오늘 국장 테마</div>", unsafe_allow_html=True)
    st.caption("미국 대표 종목 약 100개의 최근 거래일 등락률을 국장 대표 테마로 묶었습니다. "
               "🔥 = 테마 평균 +2% 이상 또는 한 종목이라도 +5% 이상. 종목 목록은 us_watch.csv 를 엑셀로 고치면 됩니다.")
    c1, c2 = st.columns([1, 3])
    if c1.button("🔄 다시 받기", key="us_reload", width="stretch"):
        load_us.clear()
    demo_mode = cfg.get("mode", "demo") == "demo"
    with st.spinner("미국 종목 시세 받는 중… (10초 내외)"):
        try:
            us_df, us_fail = load_us(client, demo_mode, datetime.now().strftime("%Y%m%d%H"))
        except Exception as e:
            us_df, us_fail = pd.DataFrame(), [str(e)]
    c2.caption(f"{datetime.now():%m/%d %H:%M} 조회 · {len(us_df)}종목"
               + (f" · 실패 {len(us_fail)}개: {', '.join(us_fail[:8])}" if us_fail else ""))
    if us_df.empty:
        st.warning("미국 시세를 받지 못했습니다. 한투 API 키가 해외주식 시세 조회를 지원하는지 🩺 연결 진단으로 확인하세요.")
    else:
        from us_market import theme_board
        tb = theme_board(us_df, themes, stocks)
        only_hot = st.toggle("🔥 오른 테마만 보기", value=True, key="us_hot")
        view = tb[tb["hot"]] if only_hot else tb
        if view.empty:
            st.info("어제 미국장에서 뚜렷하게 오른 테마가 없습니다. 토글을 끄면 전체가 보입니다.")
        for i in range(0, len(view), 3):
            cols = st.columns(3)
            for col, (_, r) in zip(cols, view.iloc[i:i + 3].iterrows()):
                with col, st.container(key=f"card_N_us_{r['theme']}"):
                    us_chips = "".join(f"<span>{nm} <b>{pct_html(rt)}</b></span>" for nm, tk, rt in r["us"][:4])
                    kr_chips = "".join(f"<span>{nm}</span>" for cd, nm in r["kr"]) or "<span>국장 해당 종목 없음</span>"
                    hot_tag = "<span class='fpill f-fire'>🔥 주목</span>" if r["hot"] else ""
                    st.markdown(
                        f"<div class='fc-top'>{hot_tag}"
                        f"<span class='sc-code'>미국 {r['up']}/{r['n']} 상승</span></div>"
                        f"<div class='sc-name'>{r['theme']}</div>"
                        f"<div class='tc-chg {'up' if r['avg'] > 0 else 'dn'}'>{r['avg']:+.2f}%</div>"
                        f"<div class='sec'>미국</div><div class='sc-chips'>{us_chips}</div>"
                        f"<div class='sec'>국장 연관 (거래대금 순)</div><div class='sc-chips'>{kr_chips}</div>",
                        unsafe_allow_html=True)
        with st.expander("미국 종목 전체 등락률"):
            show = us_df.sort_values("rate", ascending=False)
            st.dataframe(pd.DataFrame({"종목": show["name"], "티커": show["ticker"], "등락률": show["rate"].round(2),
                                       "종가($)": show["last"], "국장 테마": show["theme"]}),
                         hide_index=True, width="stretch",
                         column_config={"등락률": st.column_config.NumberColumn(format="%+.2f%%")})


# ================= 백테스트 =================
with t_bt:
    strat = st.segmented_control("검증할 전략", ["◆ 세력 흔적 (유지선·재점화)", "STEP 1 급등 스캔 조건"],
                                 default="◆ 세력 흔적 (유지선·재점화)", key="bt_strat") or "◆ 세력 흔적 (유지선·재점화)"
    if strat.startswith("◆"):
        st.markdown("**🟢 유지선 근처 / 🔥 재점화 신호 다음날 시가에 샀다면 1·5·10·20일 뒤 수익률은?** (현재 '내 기준' 적용)")
        c = st.columns(3)
        fb_n = c[0].slider("대상 종목수 (거래대금 상위)", 50, 1500, 300, 50, key="fb_n")
        fb_days = c[1].selectbox("검증 기간 (거래일)", [120, 250, 500], index=1, key="fb_days")
        fb_cost = c[2].number_input("왕복 비용 %", 0.0, 2.0, 0.3, 0.05, key="fb_cost") / 100
        if st.button("세력 흔적 백테스트 실행", type="primary"):
            univ = pick_universe(stocks, fb_n, min_mcap)
            bar = st.progress(0.0, text="과거 시세 수집 중…")
            hist, _ = store.get_many(univ, fb_days + 40, False,
                                     progress=lambda d, t: bar.progress(d / t, text=f"과거 시세 {d}/{t}"))
            bar.progress(1.0, text="신호 계산 중… (종목 수에 따라 수십 초)")
            S["fbt"] = F.force_backtest(hist, stocks["name"].to_dict(), rules(), fb_days, fb_cost)
            bar.empty()
        if "fbt" in S:
            summ, trades = S["fbt"]
            show = summ.copy()
            for col in ("승률", "평균", "최악 10%", "아무 날 매수 평균"):
                show[col] = (show[col] * 100).round(2)
            st.dataframe(show, hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(c, format="%.2f%%")
                                        for c in ("승률", "평균", "최악 10%", "아무 날 매수 평균")})
            r10 = summ[(summ["보유"] == "10일")]
            msgs = []
            for _, r in r10.iterrows():
                if r["신호 수"] < 30:
                    msgs.append(f"{r['신호']}: 신호 {r['신호 수']}건 — 표본 부족, 결론 보류")
                else:
                    edge = (r["평균"] - r["아무 날 매수 평균"]) * 100
                    msgs.append(f"{r['신호']}: 10일 평균 {r['평균'] * 100:+.2f}% (아무 날 대비 {edge:+.2f}%p) — "
                                + ("기준 유효 가능성" if edge > 0 and r["평균"] > 0 else "현재 기준으로는 우위 없음"))
            st.info("\n\n".join(msgs))
            if len(trades):
                t = trades.sort_values("신호일", ascending=False).copy()
                for col in ("1일", "5일", "10일", "20일"):
                    t[col] = (t[col] * 100).round(2)
                st.dataframe(t, hide_index=True, width="stretch")
            st.caption("한계: 현재 상장 종목만(생존편향), 일봉 기준(장중 진입가 아님), 시총은 현재 기준.")
    else:
        st.markdown("**급등 스캔 조건에 걸린 다음날 시가에 샀다면, 1·5·20거래일 뒤 수익률은?**")
        c = st.columns(4)
        b_ret5 = c[0].slider("5일 누적 하한 %", 5, 60, 15, key=f"b1_{mk}") / 100
        b_volx = c[1].slider("거래량 배수", 1.0, 5.0, 2.0, 0.1, key=f"b2_{mk}")
        b_up = c[2].slider("상승일 하한", 1, 5, 3, key=f"b3_{mk}")
        b_mcap = c[3].slider("시총 하한 (억)", 0, 10000, 1000, 100, key="b4")
        c = st.columns(4)
        b_n = c[0].slider("대상 종목수 (거래대금 상위)", 50, 2500, 300, 50)
        b_days = c[1].selectbox("검증 기간 (거래일)", [120, 250, 500], index=1, key=f"b5_{mk}")
        b_cost = c[2].number_input("왕복 비용 %", 0.0, 2.0, 0.3, 0.05, key=f"b6_{mk}") / 100
        b_cool = c[3].number_input("같은 종목 재신호 무시 (일)", 0, 20, 5, key=f"b7_{mk}")
        if st.button("백테스트 실행", type="primary", key=f"bt_{mk}"):
            univ = pick_universe(stocks, b_n, b_mcap)
            bar = st.progress(0.0, text="과거 시세 수집 중…")
            hist, errs = store.get_many(univ, b_days + 40, False,
                                        progress=lambda d, t: bar.progress(d / t, text=f"과거 시세 {d}/{t}"))
            bar.empty()
            S["bt"] = backtest.run(hist, stocks["name"].to_dict(), b_ret5, b_volx, b_up, b_days, b_cost, int(b_cool))
        if "bt" in S:
            summ, trades = S["bt"]
            st.info(backtest.verdict_text(summ))
            show = summ.copy()
            for col in show.columns:
                if col not in ("보유기간", "신호 수"):
                    show[col] = (show[col] * 100).round(2)
            st.dataframe(show, hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(c, format="%.2f%%")
                                        for c in show.columns if c not in ("보유기간", "신호 수")})
            if len(trades):
                s = trades["5일 수익률"].dropna() * 100
                edges = [-1000] + list(range(-30, 35, 5)) + [1000]
                labels = ["-30 이하"] + [f"{a}~{a + 5}" for a in range(-30, 30, 5)] + ["30 이상"]
                dist = pd.cut(s, bins=edges, labels=labels).value_counts().reindex(labels).fillna(0)
                st.markdown("**5일 수익률 분포 (%, 건수)**")
                st.bar_chart(pd.DataFrame({"건수": dist.values},
                                          index=pd.CategoricalIndex(labels, categories=labels, ordered=True)))
                t = trades.sort_values("신호일", ascending=False).copy()
                for col in ["5일누적", "1일 수익률", "5일 수익률", "20일 수익률"]:
                    t[col] = (t[col] * 100).round(2)
                t["거래량배수"] = t["거래량배수"].round(1)
                st.dataframe(t, hide_index=True, width="stretch")
                st.download_button("거래 내역 CSV", t.to_csv(index=False, encoding="utf-8-sig"), "백테스트.csv",
                                   key=f"btcsv_{mk}")
            st.caption("한계: 현재 상장 종목만 대상(생존편향)" + ", 시총은 현재 기준, 수급 조건 미포함.")

# ================= 사용법 =================
with t_help:
    g = APP_DIR / "guide.md"
    st.markdown(g.read_text(encoding="utf-8") if g.exists() else "guide.md 없음")

S["shown"] = list(dict.fromkeys(S.get("shown_run", [])))
