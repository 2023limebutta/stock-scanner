"""데모 모드: API 키 없이 화면과 동작을 확인하기 위한 '가짜' 데이터. 실제 종목·시세가 아닙니다."""
from __future__ import annotations

from datetime import date
import zlib

import numpy as np
import pandas as pd

THEMES = ["데모-반도체장비", "데모-2차전지", "데모-재생의학", "데모-조선", "데모-원전", "데모-AI", "데모-타이어"]


def demo_master(n=300):
    rng = np.random.default_rng(7)
    codes = [f"{900000 + i:06d}" for i in range(n)]
    stocks = pd.DataFrame({
        "name": [f"데모종목{i:03d}" for i in range(n)],
        "market": rng.choice(["KOSPI", "KOSDAQ"], n),
        "기준가": rng.integers(2000, 150000, n).astype(float),
        "전일거래량": rng.integers(50_000, 3_000_000, n).astype(float),
        "시가총액": (rng.integers(300, 5000, n) * rng.choice([1, 1, 1, 10], n)).astype(float),
        "시장경고": "00", "단기과열": "0", "관리종목": "N",
    }, index=pd.Index(codes, name="code"))
    stocks["전일거래대금(억)"] = stocks["기준가"] * stocks["전일거래량"] / 1e8
    rows = []
    for t_i, t in enumerate(THEMES):
        for c in rng.choice(codes, 12, replace=False):
            rows.append((f"{t_i:03d}", t, c))
    themes = pd.DataFrame(rows, columns=["theme_code", "theme", "code"]).drop_duplicates()
    return stocks, themes


def _seed(code):
    return zlib.crc32(str(code).encode())


class FakeClient:
    """KISClient와 같은 메서드 이름. 종목코드로 시드를 고정해 항상 같은 결과."""

    def __init__(self, themes=None, hot_themes=None):
        self.end = pd.Timestamp(date.today())
        if themes is None:
            _, themes = demo_master()
            hot_themes = THEMES[:3]
        self.themes = themes
        hot = self.themes[self.themes["theme"].isin(hot_themes or [])]["code"]
        self.hot = set(hot)

    def _series(self, code):
        seed = _seed(code)
        rng = np.random.default_rng(seed)
        idx = pd.bdate_range(end=self.end, periods=520)
        ret = rng.normal(0.0004, 0.025, len(idx))
        # 가끔 급등 구간 넣기
        for _ in range(3):
            k = rng.integers(30, len(idx) - 10)
            ret[k:k + 5] += rng.uniform(0.02, 0.06)
        if code in self.hot:
            ret[-5:] += 0.045
        n = len(idx)
        vmul = np.ones(n)
        # 거래대금 폭발 → 조용히 유지 → (일부) 재점화 패턴을 과거·최근에 심음
        events = [int(rng.integers(60, n - 40)) for _ in range(4)]
        if rng.random() < 0.35:
            events.append(n - int(rng.integers(3, 15)))
        for k in events:
            ret[k] += rng.uniform(0.08, 0.2)
            vmul[k] *= rng.uniform(6, 12)
            kind = rng.random()
            end = min(n, k + 12)
            if kind < 0.6:  # 유지·수렴
                ret[k + 1:end] = rng.normal(0.0, 0.008, end - k - 1)
                vmul[k + 1:end] *= 0.4
                if kind < 0.3 and end < n:
                    ret[end] += 0.07
                    vmul[end] *= 4
            else:  # 하방 거래량 동반 이탈
                if k + 3 < n:
                    ret[k + 3] -= 0.09
                    vmul[k + 3] *= 5
        base = 10000 if str(code).isdigit() else 100
        close = base * np.exp(np.cumsum(ret))
        open_ = close * (1 + rng.normal(0, 0.008, len(idx)))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.012, len(idx))))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.012, len(idx))))
        vol = rng.integers(800_000, 2_500_000, len(idx)).astype(float) * vmul
        if code in self.hot:
            vol[-5:] *= 3
        nd = 0 if base == 10000 else 2
        df = pd.DataFrame({"open": open_.round(nd), "high": high.round(nd), "low": low.round(nd),
                           "close": close.round(nd), "volume": vol}, index=idx)
        df["value"] = df["close"] * df["volume"]
        return df

    def daily_chart(self, code, start, end, period="D"):
        df = self._series(code)
        df = df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]
        if period == "M":
            g = df.resample("ME")
            df = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                               "close": g["close"].last(), "volume": g["volume"].sum(), "value": g["value"].sum()}).dropna()
        return df.tail(100)

    def weekly_chart(self, code, start, end):
        from sj2 import to_weekly
        return to_weekly(self._series(code)).tail(100)

    def minute_today(self, code, until="153000", frm="090000"):
        """데모 1분봉: 시초 급등 → 박스 → 눌림 → 재상승 패턴."""
        rng = np.random.default_rng(_seed(code) + 7)
        base = float(self._series(code)["close"].iloc[-1])
        day = pd.Timestamp(date.today())
        end = min(pd.Timestamp(f"{day:%Y-%m-%d} {until[:2]}:{until[2:4]}"), day + pd.Timedelta(hours=15, minutes=30))
        idx = pd.date_range(day + pd.Timedelta(hours=9), end, freq="1min")
        n = len(idx)
        drift = np.zeros(n)
        drift[:15] = 0.003
        drift[15:45] = rng.normal(0, 0.0008, 30)[: max(0, min(30, n - 15))] if n > 15 else []
        drift[45:55] = -0.0012
        drift[55:90] = 0.0012
        r = drift + rng.normal(0, 0.0015, n)
        c = base * (1 + rng.normal(0.01, 0.01)) * np.cumprod(1 + r)
        o = np.r_[c[0] / (1 + r[0]), c[:-1]]
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.001, n)))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.001, n)))
        v = rng.uniform(5e3, 2e4, n) * (1 + 3 * (np.arange(n) < 10))
        return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)

    def minute_chart(self, code, hhmmss):
        return self.minute_today(code, hhmmss).tail(30)

    def price(self, code):
        df = self._series(code)
        y = df.tail(250)
        last, prev = df["close"].iloc[-1], df["close"].iloc[-2]
        return {"stck_prpr": str(last), "prdy_ctrt": f"{(last / prev - 1) * 100:.2f}",
                "acml_tr_pbmn": str(df["value"].iloc[-1]), "hts_avls": "5000", "per": "15.2", "pbr": "1.3", "bstp_kor_isnm": "데모업종",
                "w52_hgpr": str(y["high"].max()), "w52_lwpr": str(y["low"].min()),
                "mrkt_warn_cls_code": "00", "invt_caful_yn": "N", "short_over_yn": "N",
                "mang_issu_cls_code": "N", "hts_frgn_ehrt": "12.3"}

    def investor(self, code):
        rng = np.random.default_rng(_seed(code) + 1)
        idx = pd.bdate_range(end=self.end, periods=30)
        bias = 1.5 if code in self.hot else 0
        f = rng.normal(bias, 2, 30) * 10000
        i = rng.normal(bias / 2, 2, 30) * 10000
        p = -(f + i)
        df = pd.DataFrame({"close": 10000, "개인_수량": p, "외국인_수량": f, "기관_수량": i,
                           "개인_금액": p / 1000, "외국인_금액": f / 1000, "기관_금액": i / 1000}, index=idx)
        return df

    def financial_ratio(self, code):
        rng = np.random.default_rng(_seed(code) + 2)
        return pd.DataFrame([{"stac_yymm": "202512", "grs": rng.normal(8, 15), "bsop_prfi_inrt": rng.normal(5, 30),
                              "roe_val": rng.normal(7, 8), "lblt_rate": abs(rng.normal(90, 60))}])


def demo_index_quote(client, kind, code):
    rng = np.random.default_rng()
    base = {"0001": 2600, "1001": 750, "2001": 350, ".DJI": 44000, "SPX": 6000, "COMP": 19500,
            "NDX": 21000, "SOX": 5200, "FX@KRW": 1390}.get(code, 1000)
    return {"price": base * (1 + rng.normal(0, 0.003)), "chg": rng.normal(0.2, 0.8)}


def demo_flow_rank(client, who="1", market="0000", top=30):
    rng = np.random.default_rng()
    st, _ = demo_master()
    codes = rng.choice(st.index, top, replace=False)
    amt = np.sort(rng.uniform(5, 300, top))[::-1] * 100
    return pd.DataFrame({"code": codes, "name": st.loc[codes, "name"].values,
                         "price": rng.integers(3000, 90000, top).astype(float), "chg": rng.normal(2, 3, top),
                         "frgn": amt if who == "1" else rng.normal(0, 3000, top),
                         "orgn": amt if who == "2" else rng.normal(0, 3000, top)})


def demo_investor_estimate(client, code):
    rng = np.random.default_rng()
    return {"slot": "3", "frgn": float(rng.normal(5000, 40000)), "orgn": float(rng.normal(2000, 30000)), "sum": 0.0}


def demo_program_flow(client, code):
    rng = np.random.default_rng()
    return {"time": "103000", "amt": float(rng.normal(300, 2000)), "qty": 0.0, "price": 0.0, "chg": 0.0}


def demo_live_rank(client, market="0000", kind="value"):
    rng = np.random.default_rng()
    st, _ = demo_master()
    codes = rng.choice(st.index, 30, replace=False)
    return pd.DataFrame({"code": codes, "name": st.loc[codes, "name"].values,
                         "price": rng.integers(2000, 150000, 30).astype(float),
                         "chg": np.abs(rng.normal(6, 6, 30)) if kind == "fluct" else rng.normal(3, 5, 30),
                         "value": rng.uniform(50, 3000, 30) * 1e8,
                         "avg_value": rng.uniform(30, 1500, 30) * 1e8})
