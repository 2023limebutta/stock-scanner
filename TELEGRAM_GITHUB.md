# 평일 아침 장전 리포트를 텔레그램으로 받기 (PC·앱 꺼져 있어도 됨)

GitHub가 평일 아침 08:17(한국시간)에 이 프로그램을 대신 돌려서, 08:31 예상체결가까지 반영한 리포트를 텔레그램으로 보냅니다.
필요한 것: 텔레그램, GitHub 계정(무료), 한투 앱키. 소요 약 30분.

---
## 1단계. 텔레그램 봇 만들기 (5분)
1. 텔레그램에서 **@BotFather** 검색 → 대화 시작 → `/newbot` 입력
2. 봇 이름 입력(아무거나, 예: `내 장전 알림`) → 아이디 입력(영문, 끝이 `bot`, 예: `hong_premarket_bot`)
3. BotFather가 주는 **긴 토큰**(예: `123456789:AA...`)을 복사해 둠 ← 비밀번호처럼 관리
4. 방금 만든 봇을 검색해서 들어가 **아무 메시지나 1개 보내기** (예: `안녕`)

## 2단계. chat id 확인 (PC 앱에서 1분)
1. PC에서 종목 검색기 실행 → 왼쪽 설정 → **📨 텔레그램 알림**
2. 봇 토큰 붙여넣고 Enter → **내 chat id 찾기 + 테스트 전송** 클릭
3. 텔레그램에 "✅ 연결 완료" 메시지가 오면 성공. 화면에 나온 **chat id 숫자**를 복사해 둠

## 3단계. GitHub에 올리기
(클라우드 앱용으로 이미 저장소를 만들었다면 같은 저장소 사용)
1. github.com → + → New repository → 이름 `stock-scanner` → **Private** → Create
2. "uploading an existing file" → 아래 파일 끌어다 놓기 → Commit changes
   - `.py` 파일 전부, `requirements.txt`, `rules.json`, `indices.csv`, `.gitignore`
   - **올리지 말 것**: `config.json`, `data` 폴더들, `.venv`
3. **예약 파일 만들기** (점으로 시작하는 폴더는 끌어놓기가 안 될 수 있어 직접 만듦)
   - 저장소 화면 → **Add file → Create new file**
   - 파일 이름 칸에 정확히 `.github/workflows/premarket.yml` 입력
   - 이 폴더의 `.github/workflows/premarket.yml`을 메모장으로 열어 내용 전체 복사 → 붙여넣기 → Commit changes

## 4단계. 비밀값(Secrets) 4개 넣기
저장소 → **Settings → Secrets and variables → Actions → New repository secret** 을 4번:

| Name (정확히) | Secret 값 |
|---|---|
| `KIS_APP_KEY` | 한투 앱키 |
| `KIS_APP_SECRET` | 한투 앱시크릿 |
| `TELEGRAM_BOT_TOKEN` | 1단계 봇 토큰 |
| `TELEGRAM_CHAT_ID` | 2단계 chat id 숫자 |

## 5단계. 바로 테스트
1. 저장소 → **Actions** 탭 → (처음이면 "I understand… enable" 클릭)
2. 왼쪽 **장전 리포트 (평일 08:3x 텔레그램)** → 오른쪽 **Run workflow** → force_run 칸에 `1` → Run
3. 3~6분 뒤 텔레그램에 리포트가 오면 끝. 실패하면 실행 기록을 눌러 빨간 단계의 로그를 캡처해서 보내 주세요.
   - 첫 실행에서 **한투 연결이 안 되면** GitHub 서버(미국)에서 한투 접속이 막힌 것 → 오라클 국내 서버 방식으로 전환 필요

이후 평일 아침마다 자동. 휴장일엔 안 보냄. 실패하면 텔레그램으로 "❌ 실패" 알림이 옴.

---
## 6단계. 정시에 받기 — cron-job.org (07:30 · 08:30 · 장중 수급)
GitHub 자체 예약은 30~60분씩 늦을 수 있습니다. cron-job.org(무료)가 정해진 시각에 GitHub를 '깨우게' 하면 1~2분 안에 옵니다.
GitHub 자체 예약(07:12·08:22)은 백업으로 남겨 두며, 같은 리포트는 두 번 보내지 않습니다.

### 6-1. GitHub 토큰 만들기 (cron-job.org가 GitHub를 깨울 때 쓰는 열쇠)
1. GitHub 오른쪽 위 프로필 사진 → **Settings** → 왼쪽 맨 아래 **Developer settings**
2. **Personal access tokens → Fine-grained tokens → Generate new token**
3. Token name: `cron-job` / Expiration: **1 year**(또는 No expiration)
4. Repository access: **Only select repositories** → `stock-scanner` 선택
5. Permissions → Repository permissions → **Contents: Read and write**
6. **Generate token** → `github_pat_...`로 시작하는 값 복사 (다시 안 보여줌)

### 6-2. cron-job.org 작업 만들기
1. **cron-job.org** 가입(이메일) → 로그인 → **CREATE CRONJOB**
2. 아래 표대로 작업을 만듭니다. 공통 설정:
   - **URL**: `https://api.github.com/repos/내GitHub아이디/stock-scanner/dispatches`
   - **Execution schedule**: Custom → 요일 월~금, 시·분은 표 참고, **Time zone: Asia/Seoul**
   - **ADVANCED 탭** → Request method **POST**
   - Headers 추가 3개:
     - `Authorization` : `Bearer 6-1에서 복사한 토큰`
     - `Accept` : `application/vnd.github+json`
     - `Content-Type` : `application/json`
   - **Request body**: 표의 내용 그대로

| 작업 이름 | 시각(월~금) | Request body |
|---|---|---|
| 장전 07:30 | 07:29 | `{"event_type":"premarket","client_payload":{"slot":"0730"}}` |
| 장전 08:30 | 08:28 | `{"event_type":"premarket","client_payload":{"slot":"0830"}}` |
| 장중 수급 1 (선택) | 10:05 | `{"event_type":"premarket","client_payload":{"slot":"flow"}}` |
| 장중 수급 2 (선택) | 11:25 | 위와 같음 |
| 장중 수급 3 (선택) | 13:25 | 위와 같음 |
| 장중 수급 4 (선택) | 14:35 | 위와 같음 |

3. 만든 작업 옆 **TEST RUN** → 응답 코드가 **204**면 성공 → 1~3분 뒤 텔레그램 확인
   - 401/403: 토큰이 틀렸거나 Contents 권한이 없음 / 404: URL의 아이디·저장소 이름 오타

### 오는 메시지
- **07:30 선별**: 8종목, 1차 매수가(현재가 근처)·2차(눌림)·돌파·손절·목표
- **08:30 업데이트**: 같은 종목의 예상체결가 + 시초 대응(갭이 크면 추격 금지 등)
- **장중 수급**: 선별 종목의 외국인·기관 추정 가집계와 프로그램 순매수 + 시장 전체 외국인·기관 순매수 상위 10
  - 외국인·기관 장중 수치는 거래소 '추정치'로 하루 몇 번만 바뀝니다(확정은 장 마감 후). 그래서 10분마다 받는 의미가 없어 하루 4번으로 잡았습니다.

---
## 알아둘 점
- **늦게 올 수 있음**: GitHub 예약 실행은 붐비면 지연되거나 드물게 건너뜁니다. 09:00 이후에 실행되면 "늦게 보냄" 표시가 붙습니다.
- 정시에 받으려면 6단계(cron-job.org)를 하세요.
- **무료 한도**: 비공개 저장소는 월 2,000분 무료. 하루 약 10분 × 22일 ≈ 220분.
- **기준 바꾸기**: PC 앱에서 기준을 바꾸면 `rules.json`이 갱신됨 → GitHub에 그 파일만 다시 올리면 다음 날부터 반영


## 업데이트: 대표 테마(주력 사업)
GitHub 저장소에 `themes_map.py`, `daily_report.py`, `analyzer.py` 를 새로 올리세요 (Add file → Upload files → 덮어쓰기).
앱에서 대표 테마를 고쳤다면 PC의 `theme_override.csv` 도 같이 올리면 아침 텔레그램에도 반영됩니다.


## 업데이트: 🎯 단타 모드 (07:30 단타 후보 · 08:30 갭 판단 · 장중 1분봉 매수/매도 알림)
1. GitHub에 올릴 파일: `sj2.py`, `daytrade.py`(새 파일), `daily_report.py`, `kis_client.py`, `us_market.py`, `demo.py`, `app.py`,
   `.github/workflows/premarket.yml`(연필 아이콘 → 전체 지우고 붙여넣기)
2. cron-job.org에 작업 1개 추가 — 기존 07:29 작업을 복사해서 이름·시각·본문만 바꾸면 됩니다
   - 이름: 장중 감시 / 시각: 월~금 08:57
   - 본문: `{"event_type":"premarket","client_payload":{"slot":"live"}}`
3. 장중 감시는 09:00~10:30(기본) 동안 1분마다 단타 후보의 1분봉을 보고 신호를 보냅니다.
   끝나는 시각을 바꾸려면 rules.json 에 `"dt": {"live_end": "1130"}` 처럼 넣으세요.
4. ⚠ GitHub Actions 사용 시간: 비공개 저장소는 월 2,000분 무료. 장중 감시가 하루 약 95분이라 월 2,000분을 넘을 수 있습니다.
   저장소를 공개(Settings → General → Danger Zone → Change visibility → Public)로 바꾸면 무제한입니다.
   API 키·텔레그램 토큰은 Secrets에 있어서 공개해도 보이지 않습니다. config.json 은 절대 올리지 마세요.

## 업데이트: 📰 장마감 시황 (15:40)
- 올릴 파일: `close_report.py`(새 파일), `daily_report.py`, `.github/workflows/premarket.yml`
- cron-job.org 작업 추가: 이름 '장마감 시황', 월~금 15:40, 본문 `{"event_type":"premarket","client_payload":{"slot":"close"}}`
- (선택) DART 공시 제목도 넣으려면 opendart.fss.or.kr 에서 무료 키 발급 → GitHub Secrets 에 `DART_KEY` 추가

## 업데이트: 🇺🇸 미장 리포트 (화~토 07:00)
- 새 파일: `fib.py`, `us_data.py`, `us_report.py`, `us_sectors.csv`, `us_etfs.csv` / 덮어쓰기: `daily_report.py`, `app.py`, `.github/workflows/premarket.yml`
- cron-job.org 작업 추가: '미장 리포트', 화~토 07:00, 본문 `{"event_type":"premarket","client_payload":{"slot":"us"}}`
- 섹터·종목 바꾸기: `us_sectors.csv` (etf, exch, sector, holdings=띄어쓰기로 구분한 티커)
