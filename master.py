"""종목/테마 마스터 파일 (한국투자증권 공개 다운로드).

- 코스피/코스닥 종목 마스터: 종목명, 시가총액(억), 전일거래량, 관리/경고 여부 등
- 테마 마스터: 테마코드-테마명-종목코드 (한투 HTS 테마 분류)
파싱 규격은 공식 저장소 stocks_info/*.py 와 동일.
"""
from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

URLS = {
    "kospi": "https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip",
    "kosdaq": "https://new.real.download.dws.co.kr/common/master/kosdaq_code.mst.zip",
    "theme": "https://new.real.download.dws.co.kr/common/master/theme_code.mst.zip",
}

KOSPI_W = [2, 1, 4, 4, 4, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 9, 5, 5, 1, 1, 1, 2, 1, 1, 1, 2, 2, 2, 3, 1, 3, 12, 12, 8, 15, 21, 2, 7, 1, 1, 1, 1, 1, 9, 9, 9, 5, 9, 8, 9, 3, 1, 1, 1]
KOSPI_C = ['그룹코드', '시가총액규모', '지수업종대분류', '지수업종중분류', '지수업종소분류', '제조업', '저유동성', '지배구조지수종목', 'KOSPI200섹터업종', 'KOSPI100', 'KOSPI50', 'KRX', 'ETP', 'ELW발행', 'KRX100', 'KRX자동차', 'KRX반도체', 'KRX바이오', 'KRX은행', 'SPAC', 'KRX에너지화학', 'KRX철강', '단기과열', 'KRX미디어통신', 'KRX건설', 'Non1', 'KRX증권', 'KRX선박', 'KRX섹터_보험', 'KRX섹터_운송', 'SRI', '기준가', '매매수량단위', '시간외수량단위', '거래정지', '정리매매', '관리종목', '시장경고', '경고예고', '불성실공시', '우회상장', '락구분', '액면변경', '증자구분', '증거금비율', '신용가능', '신용기간', '전일거래량', '액면가', '상장일자', '상장주수', '자본금', '결산월', '공모가', '우선주', '공매도과열', '이상급등', 'KRX300', 'KOSPI', '매출액', '영업이익', '경상이익', '당기순이익', 'ROE', '기준년월', '시가총액', '그룹사코드', '회사신용한도초과', '담보대출가능', '대주가능']
KOSDAQ_W = [2, 1, 4, 4, 4, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 9, 5, 5, 1, 1, 1, 2, 1, 1, 1, 2, 2, 2, 3, 1, 3, 12, 12, 8, 15, 21, 2, 7, 1, 1, 1, 1, 9, 9, 9, 5, 9, 8, 9, 3, 1, 1, 1]
KOSDAQ_C = ['그룹코드', '시가총액규모', '지수업종대분류', '지수업종중분류', '지수업종소분류', '벤처기업', '저유동성', 'KRX', 'ETP', 'KRX100', 'KRX자동차', 'KRX반도체', 'KRX바이오', 'KRX은행', 'SPAC', 'KRX에너지화학', 'KRX철강', '단기과열', 'KRX미디어통신', 'KRX건설', '투자주의환기', 'KRX증권', 'KRX선박', 'KRX섹터_보험', 'KRX섹터_운송', 'KOSDAQ150', '기준가', '매매수량단위', '시간외수량단위', '거래정지', '정리매매', '관리종목', '시장경고', '경고예고', '불성실공시', '우회상장', '락구분', '액면변경', '증자구분', '증거금비율', '신용가능', '신용기간', '전일거래량', '액면가', '상장일자', '상장주수', '자본금', '결산월', '공모가', '우선주', '공매도과열', '이상급등', 'KRX300', '매출액', '영업이익', '경상이익', '당기순이익', 'ROE', '기준년월', '시가총액', '그룹사코드', '회사신용한도초과', '담보대출가능', '대주가능']

KEEP = ["code", "name", "market", "기준가", "전일거래량", "시가총액", "거래정지", "정리매매",
        "관리종목", "시장경고", "단기과열", "불성실공시", "우선주", "SPAC", "ETP", "그룹코드",
        "매출액", "영업이익", "당기순이익", "ROE"]


def _download(url: str) -> bytes:
    try:
        r = requests.get(url, timeout=30)
    except requests.exceptions.SSLError:
        # 한투 공식 예제도 이 서버는 인증서 검증을 끄고 받습니다(공개 데이터 파일).
        import urllib3
        urllib3.disable_warnings()
        r = requests.get(url, timeout=30, verify=False)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        name = [n for n in z.namelist() if n.endswith(".mst")][0]
        return z.read(name)


def parse_stock_master(raw: bytes, market: str) -> pd.DataFrame:
    tail = 228 if market == "KOSPI" else 222
    widths, cols = (KOSPI_W, KOSPI_C) if market == "KOSPI" else (KOSDAQ_W, KOSDAQ_C)
    p1, p2 = [], []
    for row in raw.decode("cp949", errors="replace").splitlines(keepends=True):
        if not row.strip():
            continue
        head = row[: len(row) - tail]
        p1.append((head[0:9].rstrip(), head[21:].strip()))
        p2.append(row[-tail:].rstrip("\r\n"))
    df1 = pd.DataFrame(p1, columns=["code", "name"])
    df2 = pd.read_fwf(io.StringIO("\n".join(p2)), widths=widths, names=cols, dtype=str)
    df = pd.concat([df1, df2], axis=1)
    df["market"] = market
    for c in ["기준가", "전일거래량", "시가총액", "매출액", "영업이익", "당기순이익", "ROE"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df[KEEP]


def parse_theme_master(raw: bytes) -> pd.DataFrame:
    out = []
    for row in raw.decode("cp949", errors="replace").splitlines():
        if len(row) < 10:
            continue
        # 규격(바이트): 테마코드3 + 테마명40 + 종목코드6 + filler3.
        # 한글은 디코딩 후 글자 수가 달라지므로 공식 예제처럼 '뒤에서부터' 자른다.
        tcode = row[0:3]
        code = row[-9:].strip()[:6]
        tname = row[3:-9].strip()
        if code:
            out.append((tcode, tname, code))
    return pd.DataFrame(out, columns=["theme_code", "theme", "code"]).drop_duplicates()


def clean_universe(df: pd.DataFrame) -> pd.DataFrame:
    """보통주만 남김: 주권(ST), 우선주·스팩·ETF·거래정지·정리매매 제외."""
    d = df.copy()
    d = d[d["그룹코드"].fillna("") == "ST"]
    d = d[d["code"].str.len() == 6]
    d = d[d["code"].str.isdigit()]
    d = d[d["우선주"].fillna("0").isin(["0", ""])]
    d = d[d["SPAC"].fillna("N") != "Y"]
    d = d[d["거래정지"].fillna("N") != "Y"]
    d = d[d["정리매매"].fillna("N") != "Y"]
    d["전일거래대금(억)"] = d["기준가"] * d["전일거래량"] / 1e8
    return d.set_index("code")


def load_master(data_dir="data", force=False):
    """(종목 마스터, 테마 마스터) 반환. 하루 한 번만 다운로드."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"master_{date.today():%Y%m%d}.pkl"
    if path.exists() and not force:
        return pd.read_pickle(path)
    kospi = parse_stock_master(_download(URLS["kospi"]), "KOSPI")
    kosdaq = parse_stock_master(_download(URLS["kosdaq"]), "KOSDAQ")
    stocks = clean_universe(pd.concat([kospi, kosdaq], ignore_index=True))
    themes = parse_theme_master(_download(URLS["theme"]))
    themes = themes[themes["code"].isin(stocks.index)]
    for old in data_dir.glob("master_*.pkl"):
        old.unlink(missing_ok=True)
    pd.to_pickle((stocks, themes), path)
    return stocks, themes
