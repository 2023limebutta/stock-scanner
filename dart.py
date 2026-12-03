"""DART(전자공시) 최근 공시 조회 - 선택 기능. opendart.fss.or.kr 에서 무료 키 발급."""
from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

BASE = "https://opendart.fss.or.kr/api"

NEG = ["유상증자", "전환사채", "신주인수권", "교환사채", "감자", "최대주주변경", "최대주주 변경",
       "소송", "횡령", "배임", "불성실공시", "관리종목", "상장폐지", "투자경고", "투자위험",
       "거래정지", "감사의견", "회생", "부도", "영업정지", "자기주식처분", "대량보유자 처분"]
POS = ["단일판매", "공급계약", "수주", "자기주식취득", "자기주식 취득", "무상증자", "특허",
       "기술이전", "라이선스", "현금배당", "영업(잠정)실적", "합병", "신규시설투자", "품목허가"]


class Dart:
    def __init__(self, api_key: str, data_dir="data"):
        self.key = (api_key or "").strip()
        self.path = Path(data_dir) / "dart_corpcode.pkl"
        self._map = None

    @property
    def enabled(self):
        return bool(self.key)

    def corp_map(self) -> dict:
        if self._map is not None:
            return self._map
        if self.path.exists():
            self._map = pd.read_pickle(self.path)
            return self._map
        r = requests.get(f"{BASE}/corpCode.xml", params={"crtfc_key": self.key}, timeout=60)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            xml = z.read(z.namelist()[0])
        m = {}
        for el in ET.fromstring(xml).iter("list"):
            sc = (el.findtext("stock_code") or "").strip()
            if sc:
                m[sc] = el.findtext("corp_code")
        pd.to_pickle(m, self.path)
        self._map = m
        return m

    def recent(self, stock_code: str, days: int = 90) -> pd.DataFrame:
        corp = self.corp_map().get(stock_code)
        if not corp:
            return pd.DataFrame()
        r = requests.get(f"{BASE}/list.json", params={
            "crtfc_key": self.key, "corp_code": corp,
            "bgn_de": (date.today() - timedelta(days=days)).strftime("%Y%m%d"),
            "end_de": date.today().strftime("%Y%m%d"), "page_count": 50,
        }, timeout=20)
        j = r.json()
        if j.get("status") not in ("000", "013"):  # 013 = 조회 결과 없음
            raise RuntimeError(f"DART 오류 {j.get('status')} {j.get('message')}")
        df = pd.DataFrame(j.get("list") or [])
        if df.empty:
            return df
        df = df[["rcept_dt", "report_nm", "rcept_no"]].rename(
            columns={"rcept_dt": "일자", "report_nm": "공시"})
        df["구분"] = df["공시"].map(classify)
        df["링크"] = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + df["rcept_no"]
        return df.drop(columns="rcept_no")


def classify(title: str) -> str:
    t = str(title)
    if any(k in t for k in NEG):
        return "주의"
    if any(k in t for k in POS):
        return "호재성"
    return ""
