# PC 없이 폰으로 보기 — Streamlit Community Cloud 배포 (무료)

PC 대신 Streamlit 회사 서버에서 이 프로그램이 돌아가고, 폰 브라우저로 주소만 열면 됩니다.

## 알아둘 것 (먼저 읽기)
- **무료 계정은 비공개 앱 1개까지** 가능합니다. 반드시 비공개(Private) 저장소로 올리세요.
- **12시간 동안 아무도 안 열면 앱이 잠듭니다.** 다시 열 때 "Yes, get this app back up!" 버튼을 누르면 1분 안팎으로 깨어납니다.
- 서버가 **미국**에 있습니다. 한투 API가 해외 IP를 막는지는 확인되지 않았습니다. 배포 후 '테마 순위 계산'이 되는지 먼저 확인하세요. 안 되면 아래 B안(국내 무료 서버)으로 가야 합니다.
- 서버가 재시작되면 받아 둔 시세 캐시가 지워져서, 테마 순위를 다시 계산해야 합니다(국내 수 분).
- **한투 키는 '주문'도 할 수 있는 키**입니다. 저장소에 키를 절대 올리지 말고, 아래 Secrets 칸에만 넣으세요. `config.json`은 업로드 금지(.gitignore에 이미 제외돼 있음).

## A안. Streamlit Community Cloud
1. **GitHub 가입**: github.com → Sign up
2. **비공개 저장소 만들기**: 우측 상단 + → New repository → 이름 `stock-scanner` → **Private** 선택 → Create
3. **파일 올리기**: 저장소 화면 → "uploading an existing file" → 이 폴더의 파일을 끌어다 놓기
   - 올릴 것: `*.py`, `requirements.txt`, `themes_us.csv`, `guide.md`, `.streamlit/config.toml`(폴더째), `.gitignore`
   - **올리지 말 것**: `config.json`, `data*` 폴더, `.venv` 폴더, `.bat` 파일(불필요)
   - 아래 Commit changes 클릭
4. **share.streamlit.io** 접속 → GitHub 계정으로 로그인 → **Create app** → "Deploy a public app from GitHub" 대신 저장소 선택:
   - Repository: `내아이디/stock-scanner`, Branch: `main`, Main file path: `app.py`
   - **Advanced settings** → Python 3.12 선택 → **Secrets** 칸에 아래 붙여넣기(따옴표 유지, 값만 바꾸기):
     ```
     mode = "kis"
     app_key = "한투 앱키"
     app_secret = "한투 앱시크릿"
     env = "real"
     dart_key = "DART 키(없으면 빈칸)"
     app_password = "폰에서 들어갈 때 쓸 비밀번호"
     ```
   - Deploy 클릭 → 3~5분 설치 후 `https://○○○.streamlit.app` 주소가 생김
5. **비공개 확인**: 앱 우측 상단 Share → "Only specific people can view this app" 상태인지 확인, 본인 이메일(구글 계정) 추가
6. **폰에서**: 그 주소를 열고 구글 로그인 → 비밀번호 입력('로그인 유지' 체크) → 주소가 바뀐 상태에서 브라우저 메뉴 "홈 화면에 추가"
   - 키는 Secrets에 영구 저장돼서 다시 넣을 일 없음. 구글 로그인은 폰 브라우저가 기억, 앱 비밀번호는 홈 화면 아이콘 주소가 기억

수정할 땐: GitHub 저장소에서 파일을 새로 올리면 앱이 자동으로 다시 배포됩니다.
키를 바꿀 땐: share.streamlit.io → 앱 ⋮ → Settings → Secrets.

## B안. 오라클 클라우드 무료 서버 (국내 IP, 24시간)
- 오라클 클라우드 Always Free(춘천/서울 리전) 가상서버에 같은 프로그램을 설치하고 Tailscale로 접속하는 방식
- 장점: 국내 IP, 잠들지 않음, 캐시 유지. 단점: 리눅스 명령어로 설치해야 해서 A안보다 어렵습니다.
- A안에서 한투 API가 막히면 이쪽 설치 안내를 따로 요청하세요.
