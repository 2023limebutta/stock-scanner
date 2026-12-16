"""종목별 '대표 테마'(주력 사업) 정하기.

한투 테마 마스터에는 '2021년 신규상장', 지수 편입, 그룹사, 정치인 관련주처럼 사업과 무관한
분류가 섞여 있습니다. 여기서는
1) 사업과 무관한 테마를 걸러내고
2) 남은 한투 테마 이름을 아래 사전(대표 테마 ← 키워드)에 맞춰 '표'를 세어
3) 표가 가장 많은 대표 테마 1개를 그 종목의 주력 테마로 정합니다. (예: 클로봇 → 로봇, 에이피알 → 화장품)
4) 자동 결과가 틀리면 theme_override.csv(앱에서 수정 가능)가 항상 우선합니다.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

APP_DIR = Path(__file__).parent
OVERRIDE = APP_DIR / "theme_override.csv"

# 사업과 무관한 분류(이벤트·지수·지배구조·인물 등) — 이름에 아래가 들어가면 제외
NON_BUSINESS = re.compile(
    r"신규상장|신규주|상장|공모주|공모|\d{2,4}\s*년|하반기|상반기|스팩|SPAC|지수|편입|KRX|코스피\s?200|코스닥\s?150|"
    r"관리종목|우선주|배당|PBR|PER|밸류업|가치주|저평가|실적|흑자|턴어라운드|대주주|최대주주|지배구조|지주사|지주회사|"
    r"인수합병|M&A|매각|정치|대선|총선|지방선거|인맥|학연|지연|품절주|동전주|무상증자|자사주|액면분할|"
    r"외국인|기관|연기금|국민연금|공매도|그룹|재벌|계열|테마주\s*\(|관련인|친척|사돈|동문")

# 대표 테마 ← 한투 테마 이름에 들어 있으면 표를 주는 키워드. 위에 있을수록 동점일 때 우선.
MAIN = [
    ("테크", "로봇", ["로봇", "휴머노이드", "협동로봇", "로보틱스"]),
    ("뷰티", "화장품", ["화장품", "K-뷰티", "K뷰티", "뷰티", "코스메틱"]),
    ("뷰티", "미용기기", ["미용기기", "피부미용", "미용"]),
    ("반도체", "HBM·반도체장비", ["HBM", "반도체 장비", "반도체장비", "전공정", "후공정", "테스트", "프로브", "웨이퍼"]),
    ("반도체", "반도체 소재·부품", ["반도체 소재", "반도체소재", "반도체 부품", "포토레지스트", "특수가스", "CMP"]),
    ("반도체", "반도체", ["반도체", "시스템반도체", "팹리스", "파운드리", "메모리", "AI반도체", "온디바이스"]),
    ("에너지", "2차전지", ["2차전지", "이차전지", "배터리", "양극재", "음극재", "전해질", "전해액", "분리막", "리튬", "전고체", "LFP"]),
    ("에너지", "원자력", ["원자력", "원전", "SMR", "소형모듈"]),
    ("에너지", "전력설비", ["전력", "변압기", "전선", "케이블", "송배전", "전력기기", "초고압"]),
    ("에너지", "수소", ["수소", "연료전지"]),
    ("에너지", "태양광·풍력", ["태양광", "풍력", "신재생"]),
    ("에너지", "정유·가스", ["정유", "LNG", "LPG", "도시가스", "석유", "셰일"]),
    ("산업재", "조선", ["조선", "선박", "해양플랜트", "LNG선"]),
    ("산업재", "방산", ["방산", "방위산업", "K-방산", "무기", "탄약"]),
    ("산업재", "우주항공", ["우주", "항공우주", "위성", "발사체", "UAM", "도심항공"]),
    ("산업재", "드론", ["드론"]),
    ("산업재", "건설", ["건설", "시멘트", "레미콘", "재건", "인프라", "토목"]),
    ("산업재", "기계·공작기계", ["공작기계", "기계", "건설기계", "농기계"]),
    ("산업재", "철강·비철", ["철강", "비철", "알루미늄", "구리", "니켈", "아연", "희토류"]),
    ("산업재", "화학", ["화학", "석유화학", "PVC", "탄소섬유", "소재"]),
    ("자동차", "전기차·자율주행", ["전기차", "자율주행", "충전", "전장"]),
    ("자동차", "자동차·부품", ["자동차", "타이어", "차부품", "완성차"]),
    ("바이오", "의료기기", ["의료기기", "임플란트", "치과", "의료AI", "의료 AI", "덴탈"]),
    ("바이오", "진단", ["진단", "체외진단", "분자진단"]),
    ("바이오", "비만·당뇨치료제", ["비만", "GLP", "당뇨"]),
    ("바이오", "제약·바이오", ["제약", "바이오", "신약", "항암", "백신", "치료제", "CMO", "CDMO", "바이오시밀러",
                          "줄기세포", "유전자", "mRNA", "ADC", "마이크로바이옴", "치매", "알츠하이머"]),
    ("테크", "AI·소프트웨어", ["인공지능", "AI", "소프트웨어", "SaaS", "클라우드", "빅데이터", "챗봇", "LLM"]),
    ("테크", "데이터센터", ["데이터센터", "IDC", "냉각", "액침"]),
    ("테크", "보안", ["보안", "양자암호", "블록체인", "인증"]),
    ("테크", "양자", ["양자"]),
    ("테크", "디스플레이", ["디스플레이", "OLED", "LCD", "마이크로LED", "폴더블"]),
    ("테크", "스마트폰·IT부품", ["스마트폰", "카메라모듈", "PCB", "기판", "MLCC", "5G", "통신장비"]),
    ("테크", "통신", ["통신", "이동통신", "6G"]),
    ("테크", "게임", ["게임", "메타버스"]),
    ("테크", "인터넷·플랫폼", ["플랫폼", "인터넷", "포털", "웹툰", "핀테크", "전자결제", "간편결제"]),
    ("소비", "엔터·미디어", ["엔터", "K-POP", "케이팝", "음원", "드라마", "영화", "콘텐츠", "미디어", "광고"]),
    ("소비", "음식료", ["음식료", "식품", "라면", "K-푸드", "K푸드", "주류", "음료", "제과", "육계", "사료"]),
    ("소비", "유통·면세", ["유통", "편의점", "백화점", "면세", "홈쇼핑", "이커머스", "전자상거래"]),
    ("소비", "여행·레저·카지노", ["여행", "항공", "카지노", "레저", "호텔", "골프"]),
    ("소비", "의류·패션", ["의류", "패션", "섬유", "OEM"]),
    ("소비", "교육", ["교육", "에듀테크"]),
    ("소비", "반려동물", ["반려동물", "펫"]),
    ("금융", "증권", ["증권"]),
    ("금융", "은행·보험", ["은행", "보험", "금융지주"]),
    ("금융", "가상자산", ["가상화폐", "가상자산", "비트코인", "스테이블코인", "STO", "토큰"]),
    ("산업재", "해운·물류", ["해운", "물류", "택배", "컨테이너"]),
    ("에너지", "환경·폐기물", ["폐기물", "환경", "재활용", "탄소", "수처리"]),
    ("소비", "농업·비료", ["비료", "농업", "스마트팜", "종자"]),
    ("소비", "제지·포장", ["제지", "포장", "골판지"]),
]
_ORDER = {name: i for i, (_, name, _) in enumerate(MAIN)}
_CAT = {name: cat for cat, name, _ in MAIN}


def is_business(theme_name: str) -> bool:
    return not NON_BUSINESS.search(str(theme_name))


def main_of(sub_themes: list[str]) -> tuple[str | None, int]:
    """세부 테마 목록 → (대표 테마, 표 수). 사전에 안 걸리면 (None, 0)."""
    votes = {}
    for t in sub_themes:
        for _, name, kws in MAIN:
            if any(k.lower() in t.lower() for k in kws):
                votes[name] = votes.get(name, 0) + 1
                break  # 한 세부 테마는 가장 앞쪽(구체적인) 대표 테마 하나에만 투표
    if not votes:
        return None, 0
    best = max(votes.items(), key=lambda kv: (kv[1], -_ORDER[kv[0]]))
    return best


def load_overrides() -> dict:
    if not OVERRIDE.exists():
        return {}
    try:
        df = pd.read_csv(OVERRIDE, dtype=str).fillna("")
        return {r["code"].strip(): r["theme"].strip() for _, r in df.iterrows() if r.get("theme", "").strip()}
    except Exception:
        return {}


def save_override(code: str, name: str, theme: str):
    ov = {}
    if OVERRIDE.exists():
        try:
            ov = {r["code"]: (r.get("name", ""), r["theme"]) for _, r in
                  pd.read_csv(OVERRIDE, dtype=str).fillna("").iterrows()}
        except Exception:
            ov = {}
    if theme.strip():
        ov[code] = (name, theme.strip())
    else:
        ov.pop(code, None)
    pd.DataFrame([{"code": c, "name": n, "theme": t} for c, (n, t) in sorted(ov.items())]).to_csv(
        OVERRIDE, index=False, encoding="utf-8-sig")


def build_primary(raw: pd.DataFrame, stocks: pd.DataFrame | None = None) -> pd.DataFrame:
    """한투 테마(여러 개/종목) → 대표 테마(1개/종목). 반환: code, theme, theme_code, category, sub, source"""
    ov = load_overrides()
    raw = raw[raw["theme"].map(is_business)]
    subs = raw.groupby("code")["theme"].apply(lambda s: list(dict.fromkeys(s))).to_dict()
    codes = set(subs) | set(ov)
    rows = []
    for c in codes:
        sub = subs.get(c, [])
        if c in ov:
            th, src = ov[c], "수정"
        else:
            th, _ = main_of(sub)
            src = "자동"
            if th is None:
                if not sub:
                    continue
                th = sorted(sub, key=len)[0]  # 사전에 없으면 가장 짧은(대개 가장 일반적인) 한투 테마
        rows.append({"code": c, "theme": th, "category": _CAT.get(th, "기타"), "sub": ", ".join(sub[:8]),
                     "source": src})
    df = pd.DataFrame(rows, columns=["code", "theme", "category", "sub", "source"])
    if stocks is not None:
        df = df[df["code"].isin(stocks.index)]
    names = sorted(df["theme"].unique())
    tc = {t: f"M{i:03d}" for i, t in enumerate(names)}
    df["theme_code"] = df["theme"].map(tc)
    return df.reset_index(drop=True)


def all_main_names() -> list[str]:
    return [name for _, name, _ in MAIN]


def build_all(raw: pd.DataFrame) -> dict:
    """종목 → 속한 대표 테마 '전부'(세부 테마 하나하나를 대표 테마로 바꿔 모음).
    에스피소프트처럼 보안·AI에 동시에 걸친 종목의 '겹침'을 세려고 씀 (2026-12-16)."""
    raw = raw[raw["theme"].map(is_business)]
    out = {}
    for c, g in raw.groupby("code")["theme"]:
        ts = {main_of([t])[0] for t in g}
        ts.discard(None)
        if ts:
            out[c] = ts
    return out
