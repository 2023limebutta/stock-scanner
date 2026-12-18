"""한국투자증권 Open API(KIS Developers) 조회 전용 클라이언트.

주문 기능은 없습니다. 시세·수급·재무 '조회'만 합니다.
엔드포인트/TR ID는 한국투자증권 공식 저장소(koreainvestment/open-trading-api) 기준.
"""
from __future__ import annotations

import hashlib
import json
import threading
import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

REAL_URL = "https://openapi.koreainvestment.com:9443"
DEMO_URL = "https://openapivts.koreainvestment.com:29443"


class KISError(Exception):
    pass


class RateLimiter:
    """여러 스레드가 같이 써도 초당 호출 수를 넘지 않게 막는 장치."""

    def __init__(self, per_sec: float):
        self.interval = 1.0 / per_sec
        self.lock = threading.Lock()
        self.next_t = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next_t)
            self.next_t = t + self.interval
        if t > now:
            time.sleep(t - now)


def _num(x, default=0.0):
    try:
        if x is None or x == "":
            return default
        return float(str(x).replace(",", ""))
    except ValueError:
        return default


class KISClient:
    def __init__(self, app_key: str, app_secret: str, env: str = "real",
                 data_dir: str | Path = "data"):
        if not app_key or not app_secret:
            raise KISError("앱키/앱시크리트가 비어 있습니다. 왼쪽 '설정'에서 입력하세요.")
        self.app_key = app_key.strip()
        self.app_secret = app_secret.strip()
        self.env = env
        self.base = REAL_URL if env == "real" else DEMO_URL
        # 공식 예제: 실전 0.05초 간격(초당 20건), 모의 0.5초 간격. 여유를 두고 조금 낮춤.
        self.limiter = RateLimiter(15 if env == "real" else 1.8)
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        key_id = hashlib.sha1(self.app_key.encode()).hexdigest()[:10]
        self.token_path = self.data_dir / f"token_{env}_{key_id}.json"
        self._token = None
        self._token_lock = threading.Lock()
        self.session = requests.Session()

    # ---------------- 토큰 ----------------
    def _load_token(self):
        if not self.token_path.exists():
            return None
        try:
            d = json.loads(self.token_path.read_text(encoding="utf-8"))
            exp = datetime.strptime(d["expired"], "%Y-%m-%d %H:%M:%S")
            if (exp - datetime.now()).total_seconds() > 600:
                return d["token"]
        except Exception:
            return None
        return None

    def _issue_token(self):
        r = self.session.post(
            self.base + "/oauth2/tokenP",
            json={"grant_type": "client_credentials",
                  "appkey": self.app_key, "appsecret": self.app_secret},
            timeout=15,
        )
        try:
            j = r.json()
        except ValueError:
            raise KISError(f"토큰 발급 실패 (HTTP {r.status_code})")
        if "access_token" not in j:
            msg = j.get("error_description") or j.get("msg1") or str(j)
            raise KISError(f"토큰 발급 실패: {msg}  (토큰은 1분에 1번만 발급됩니다. 1분 뒤 다시 시도)")
        self.token_path.write_text(json.dumps({
            "token": j["access_token"],
            "expired": j.get("access_token_token_expired", ""),
        }), encoding="utf-8")
        return j["access_token"]

    def token(self, force=False):
        with self._token_lock:
            if self._token and not force:
                return self._token
            tok = None if force else self._load_token()
            self._token = tok or self._issue_token()
            return self._token

    # ---------------- 공통 GET ----------------
    def get(self, path: str, tr_id: str, params: dict, tr_cont: str = "") -> dict:
        # 한투 서버 접속이 끊기면(접속 시간 초과) 한 번에 90초씩 붙잡혀 감시 전체가 멈춤 (2026-12-18 14:01)
        # → 접속 5초 제한 · 연속 3번 접속 실패하면 60초 동안은 바로 실패 처리(빨리 다음으로)
        if time.time() < getattr(self, "_down_until", 0):
            raise KISError("한투 서버 접속 안 됨 (잠시 뒤 자동 재시도)")
        last_err = ""
        for attempt in range(6):
            self.limiter.wait()
            headers = {
                "content-type": "application/json; charset=utf-8",
                "authorization": f"Bearer {self.token()}",
                "appkey": self.app_key,
                "appsecret": self.app_secret,
                "tr_id": tr_id,
                "tr_cont": tr_cont,
                "custtype": "P",
            }
            try:
                r = self.session.get(self.base + path, headers=headers, params=params, timeout=(5, 15))
                j = r.json()
                self._conn_fail = 0
            except (requests.ConnectionError, requests.Timeout) as e:
                last_err = "한투 서버 접속 시간 초과"
                self._conn_fail = getattr(self, "_conn_fail", 0) + 1
                if self._conn_fail >= 3:
                    self._down_until = time.time() + 60
                    raise KISError("한투 서버 접속 안 됨 (1분 뒤 자동 재시도)")
                time.sleep(1.0 * (attempt + 1))
                continue
            except (requests.RequestException, ValueError) as e:
                last_err = str(e)[:120]
                time.sleep(0.5 * (attempt + 1))
                continue
            if j.get("rt_cd") == "0":
                return j
            code, msg = j.get("msg_cd", ""), j.get("msg1", "")
            last_err = f"{code} {msg}"
            if code == "EGW00201" or "초당" in msg:  # 초당 호출 초과
                time.sleep(0.4 * (attempt + 1))
                continue
            if code in ("EGW00121", "EGW00123"):  # 토큰 무효/만료
                self.token(force=True)
                continue
            raise KISError(last_err)
        raise KISError(f"재시도 초과: {last_err}")

    # ---------------- 조회 API ----------------
    def weekly_chart(self, code: str, start: str, end: str) -> pd.DataFrame:
        """주봉 (최대 100주/호출)."""
        return self.daily_chart(code, start, end, period="W")

    def minute_chart(self, code: str, hhmmss: str) -> pd.DataFrame:
        """당일 1분봉 — hhmmss 이전 30개 (FHKST03010200)."""
        rows = []
        # 같은 종목은 하루 종일 같은 시장(통합 UN 또는 KRX J) 1분봉만 씀 — 섞이면 진입가·고가·저가가 어긋남 (2026-12-16)
        mm = getattr(self, "_min_mkt", None)
        if mm is None:
            mm = self._min_mkt = {}
        order = [mm[code]] if code in mm else self._mkts()
        for mk in order:
            try:
                j = self.get("/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice", "FHKST03010200",
                             {"FID_ETC_CLS_CODE": "", "FID_COND_MRKT_DIV_CODE": mk, "FID_INPUT_ISCD": code,
                              "FID_INPUT_HOUR_1": hhmmss, "FID_PW_DATA_INCU_YN": "Y"})
            except KISError:
                continue
            rows = [r for r in (j.get("output2") or []) if r.get("stck_cntg_hour") and _num(r.get("stck_prpr")) > 0]
            if rows:
                mm.setdefault(code, mk)
                break
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df = pd.DataFrame({
            "time": pd.to_datetime([r.get("stck_bsop_date", "") + r["stck_cntg_hour"] for r in rows],
                                   format="%Y%m%d%H%M%S", errors="coerce"),
            "open": [_num(r.get("stck_oprc")) for r in rows],
            "high": [_num(r.get("stck_hgpr")) for r in rows],
            "low": [_num(r.get("stck_lwpr")) for r in rows],
            "close": [_num(r.get("stck_prpr")) for r in rows],
            "volume": [_num(r.get("cntg_vol")) for r in rows],
        }).dropna(subset=["time"]).set_index("time").sort_index()
        return df[df["close"] > 0]

    def minute_today(self, code: str, until: str, frm: str = "090000") -> pd.DataFrame:
        """오늘 frm~until 1분봉 전체 (30분씩 거슬러 받음)."""
        parts, t = [], until
        for _ in range(16):
            d = self.minute_chart(code, t)
            if d.empty:
                break
            parts.append(d)
            first = d.index.min()
            if first.strftime("%H%M%S") <= frm:
                break
            t = (first - pd.Timedelta(minutes=1)).strftime("%H%M%S")
        if not parts:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df = pd.concat(parts)
        df = df[~df.index.duplicated(keep="last")].sort_index()
        return df[df.index.strftime("%H%M%S") >= frm]

    def daily_chart(self, code: str, start: str, end: str, period: str = "D") -> pd.DataFrame:
        """일봉(D)·주봉(W)·월봉(M). 한투가 안 되면 무료 예비 시세(fallback.py)로 대신."""
        try:
            return self._daily_chart(code, start, end, period)
        except KISError as e:
            if os.environ.get("NO_FALLBACK"):
                raise
            try:
                import fallback
                df = fallback.kr_chart(code, start, end, period)
                if len(df):
                    return df
            except Exception:
                pass
            raise e

    def _daily_chart(self, code: str, start: str, end: str, period: str = "D") -> pd.DataFrame:
        j = self.get(
            "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
            "FHKST03010100",
            {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code,
             "FID_INPUT_DATE_1": start, "FID_INPUT_DATE_2": end,
             "FID_PERIOD_DIV_CODE": period, "FID_ORG_ADJ_PRC": "0"},
        )
        rows = [r for r in (j.get("output2") or []) if r.get("stck_bsop_date")]
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "value"])
        df = pd.DataFrame({
            "date": pd.to_datetime([r["stck_bsop_date"] for r in rows], format="%Y%m%d"),
            "open": [_num(r.get("stck_oprc")) for r in rows],
            "high": [_num(r.get("stck_hgpr")) for r in rows],
            "low": [_num(r.get("stck_lwpr")) for r in rows],
            "close": [_num(r.get("stck_clpr")) for r in rows],
            "volume": [_num(r.get("acml_vol")) for r in rows],
            "value": [_num(r.get("acml_tr_pbmn")) for r in rows],
        }).set_index("date").sort_index()
        return df[df["close"] > 0]

    def _mkts(self):
        """현재가·분봉은 증권사 앱과 같은 '통합'(KRX+넥스트레이드, UN) 시세를 먼저 쓰고, 안 되면 KRX(J)."""
        first = os.environ.get("KIS_MARKET", "UN")
        return [first] + [m for m in ("UN", "J") if m != first]

    def price(self, code: str) -> dict:
        for mk in self._mkts():
            try:
                j = self.get("/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100",
                             {"FID_COND_MRKT_DIV_CODE": mk, "FID_INPUT_ISCD": code})
            except KISError:
                continue
            o = j.get("output") or {}
            if _num(o.get("stck_prpr")) > 0:
                o["_mkt"] = mk
                return o
        return {}

    def investor(self, code: str) -> pd.DataFrame:
        """최근 약 30거래일 투자자별(개인/외국인/기관) 순매수."""
        j = self.get("/uapi/domestic-stock/v1/quotations/inquire-investor", "FHKST01010900",
                     {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
        rows = [r for r in (j.get("output") or []) if r.get("stck_bsop_date")]
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame({
            "date": pd.to_datetime([r["stck_bsop_date"] for r in rows], format="%Y%m%d"),
            "close": [_num(r.get("stck_clpr")) for r in rows],
            "개인_수량": [_num(r.get("prsn_ntby_qty")) for r in rows],
            "외국인_수량": [_num(r.get("frgn_ntby_qty")) for r in rows],
            "기관_수량": [_num(r.get("orgn_ntby_qty")) for r in rows],
            # 거래대금 단위: 백만원
            "개인_금액": [_num(r.get("prsn_ntby_tr_pbmn")) for r in rows],
            "외국인_금액": [_num(r.get("frgn_ntby_tr_pbmn")) for r in rows],
            "기관_금액": [_num(r.get("orgn_ntby_tr_pbmn")) for r in rows],
        }).set_index("date").sort_index()
        # 장중에는 당일 행이 비어 있을 수 있어 수량이 전부 0인 행은 제외
        mask = (df[["개인_수량", "외국인_수량", "기관_수량"]].abs().sum(axis=1) > 0)
        return df[mask]

    def financial_ratio(self, code: str) -> pd.DataFrame:
        """연간 재무비율(매출증가율, 영업이익증가율, ROE, 부채비율 등)."""
        j = self.get("/uapi/domestic-stock/v1/finance/financial-ratio", "FHKST66430300",
                     {"FID_DIV_CLS_CODE": "0", "fid_cond_mrkt_div_code": "J",
                      "fid_input_iscd": code})
        rows = j.get("output") or []
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        for c in df.columns:
            if c != "stac_yymm":
                df[c] = df[c].map(_num)
        return df


def index_quote(client: KISClient, kind: str, code: str) -> dict:
    """지수·환율 현재값. kind: U=국내업종지수(0001 코스피 등), N=해외지수, X=환율."""
    if kind == "U":
        j = client.get("/uapi/domestic-stock/v1/quotations/inquire-index-price", "FHPUP02100000",
                       {"FID_COND_MRKT_DIV_CODE": "U", "FID_INPUT_ISCD": code})
        o = j.get("output") or {}
        return {"price": _num(o.get("bstp_nmix_prpr")), "chg": _num(o.get("bstp_nmix_prdy_ctrt"))}
    return {"price": 0.0, "chg": 0.0}


def expected_price(client: KISClient, code: str) -> dict:
    """장전·장마감 동시호가 예상체결가 (8:30~9:00 의미 있음)."""
    j = client.get("/uapi/domestic-stock/v1/quotations/inquire-asking-price-exp-ccn", "FHKST01010200",
                   {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
    o = j.get("output2") or {}
    return {"price": _num(o.get("antc_cnpr")), "chg": _num(o.get("antc_cntg_prdy_ctrt")),
            "vol": _num(o.get("antc_vol")), "base": _num(o.get("stck_sdpr"))}


def is_open_day(client: KISClient, day: str) -> bool | None:
    """국내 휴장일 조회(CTCA0903R). day: YYYYMMDD. 한투 권장: 하루 1회만 호출."""
    j = client.get("/uapi/domestic-stock/v1/quotations/chk-holiday", "CTCA0903R",
                   {"BASS_DT": day, "CTX_AREA_FK": "", "CTX_AREA_NK": ""})
    for r in j.get("output") or []:
        if r.get("bass_dt") == day:
            return r.get("opnd_yn") == "Y"
    return None


# ---------------- 장중 수급 ----------------
def flow_rank(client: KISClient, who: str = "1", market: str = "0000", top: int = 30) -> pd.DataFrame:
    """외국인(1)/기관(2) 가집계 순매수 금액 상위 종목. market: 0000 전체, 0001 코스피, 1001 코스닥."""
    j = client.get("/uapi/domestic-stock/v1/quotations/foreign-institution-total", "FHPTJ04400000",
                   {"FID_COND_MRKT_DIV_CODE": "V", "FID_COND_SCR_DIV_CODE": "16449", "FID_INPUT_ISCD": market,
                    "FID_DIV_CLS_CODE": "1", "FID_RANK_SORT_CLS_CODE": "0", "FID_ETC_CLS_CODE": who})
    rows = j.get("output") or []
    df = pd.DataFrame([{
        "code": r.get("mksc_shrn_iscd", ""), "name": r.get("hts_kor_isnm", ""),
        "price": _num(r.get("stck_prpr")), "chg": _num(r.get("prdy_ctrt")),
        "frgn": _num(r.get("frgn_ntby_tr_pbmn")), "orgn": _num(r.get("orgn_ntby_tr_pbmn")),  # 백만원
    } for r in rows])
    return df.head(top)


def investor_estimate(client: KISClient, code: str) -> dict:
    """종목별 외국인·기관 장중 추정 가집계(거래소 집계 시각마다 갱신)."""
    j = client.get("/uapi/domestic-stock/v1/quotations/investor-trend-estimate", "HHPTJ04160200",
                   {"MKSC_SHRN_ISCD": code})
    rows = [r for r in (j.get("output2") or []) if r.get("bsop_hour_gb")]
    if not rows:
        return {}
    r = max(rows, key=lambda x: x.get("bsop_hour_gb", ""))
    return {"slot": r.get("bsop_hour_gb"), "frgn": _num(r.get("frgn_fake_ntby_qty")),
            "orgn": _num(r.get("orgn_fake_ntby_qty")), "sum": _num(r.get("sum_fake_ntby_qty"))}


def program_flow(client: KISClient, code: str) -> dict:
    """종목별 프로그램 매매 순매수(당일 누적, 체결 기준 — 실시간에 가까움)."""
    j = client.get("/uapi/domestic-stock/v1/quotations/program-trade-by-stock", "FHPPG04650101",
                   {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code})
    rows = [r for r in (j.get("output") or []) if r.get("bsop_hour")]
    if not rows:
        return {}
    r = max(rows, key=lambda x: x.get("bsop_hour", ""))
    return {"time": r.get("bsop_hour"), "amt": _num(r.get("whol_smtn_ntby_tr_pbmn")),
            "qty": _num(r.get("whol_smtn_ntby_qty")), "price": _num(r.get("stck_prpr")),
            "chg": _num(r.get("prdy_ctrt"))}


def volume_rank(client: KISClient, market: str = "0000", by: str = "3") -> pd.DataFrame:
    """거래량 순위(FHPST01710000). by: 3 거래금액순, 1 거래증가율. 최대 30종목. 실시간."""
    j = client.get("/uapi/domestic-stock/v1/quotations/volume-rank", "FHPST01710000",
                   {"FID_COND_MRKT_DIV_CODE": "J", "FID_COND_SCR_DIV_CODE": "20171", "FID_INPUT_ISCD": market,
                    "FID_DIV_CLS_CODE": "1", "FID_BLNG_CLS_CODE": by, "FID_TRGT_CLS_CODE": "111111111",
                    "FID_TRGT_EXLS_CLS_CODE": "0000000000", "FID_INPUT_PRICE_1": "", "FID_INPUT_PRICE_2": "",
                    "FID_VOL_CNT": "", "FID_INPUT_DATE_1": ""})
    return pd.DataFrame([{
        "code": r.get("mksc_shrn_iscd", ""), "name": r.get("hts_kor_isnm", ""),
        "price": _num(r.get("stck_prpr")), "chg": _num(r.get("prdy_ctrt")),
        "value": _num(r.get("acml_tr_pbmn")),  # 원
        "avg_value": _num(r.get("avrg_tr_pbmn")),  # 원 · 평소(평균) 거래대금 → 오늘 몇 배 몰렸는지 계산용
    } for r in (j.get("output") or [])])


def fluct_rank(client: KISClient, market: str = "0000") -> pd.DataFrame:
    """등락률 상승 순위(FHPST01700000). 최대 30종목. 실시간."""
    j = client.get("/uapi/domestic-stock/v1/ranking/fluctuation", "FHPST01700000",
                   {"fid_cond_mrkt_div_code": "J", "fid_cond_scr_div_code": "20170", "fid_input_iscd": market,
                    "fid_rank_sort_cls_code": "0", "fid_input_cnt_1": "0", "fid_prc_cls_code": "0",
                    "fid_input_price_1": "", "fid_input_price_2": "", "fid_vol_cnt": "",
                    "fid_trgt_cls_code": "0", "fid_trgt_exls_cls_code": "0", "fid_div_cls_code": "0",
                    "fid_rsfl_rate1": "", "fid_rsfl_rate2": ""})
    return pd.DataFrame([{
        "code": r.get("stck_shrn_iscd", ""), "name": r.get("hts_kor_isnm", ""),
        "price": _num(r.get("stck_prpr")), "chg": _num(r.get("prdy_ctrt")),
        "value": _num(r.get("stck_prpr")) * _num(r.get("acml_vol")),
    } for r in (j.get("output") or [])])
