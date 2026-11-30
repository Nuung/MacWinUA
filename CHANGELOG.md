# 변경 기록

MacWinUA의 릴리스마다 바뀐 점을 적는다. 1.x 동안 공개 이름은 그대로 두고, 헤더 값은 실제 Chrome을 따라 바뀐다(README의 「버전 정책」).

## 1.0.0

0.5.250826에서 옮기는 법은 README의 「0.5에서 1.0으로 옮기기」 대응표에 있다. 이 절은 바뀐 점을 모두 적는다.

### 호환 깨짐

옛 이름을 남겨 두는 호환 계층 없이 공개 표면을 줄였다. 공개 이름은 기본 인스턴스 `ua`, 클래스 `HeaderGenerator`, 예외 `UAError` 셋이고, 메서드는 `get_headers`와 `user_agent` 둘이다.

- 패키지의 `MacWinUA`(`HeaderGenerator`의 별칭), 모듈 함수 `get_chrome_headers()`와 `force_update()`를 없앴다. 기본 인스턴스의 메서드 `ua.get_headers()`와 `ua.user_agent()`를 쓴다.
- `HeaderGenerator`의 속성 `ua.chrome`, `ua.random`, `ua.mac`, `ua.windows`, `ua.latest`와 메서드 `ua.force_update()`를 없앴다. User-Agent는 `ua.user_agent("mac")`처럼 메서드로 얻는다. 강제 갱신은 대체가 없다. 24시간마다 저절로 다시 묻고, 한 번 새로 받으려면 `HeaderGenerator(cache_ttl=timedelta(0))`으로 만든 인스턴스로 부른다. 새로 받은 값은 그 인스턴스와 캐시 파일에만 들어가서, 이미 값을 얻은 기본 `ua`는 최대 24시간 옛 값을 낼 수 있다. 조회가 실패하거나 마감을 넘긴 뒤 10분 동안은(마감을 넘긴 조회가 그사이 성공하면 그때까지) 같은 캐시 파일을 쓰는 새 인스턴스도 다시 묻지 않고, 첫 호출은 조회를 2초까지만 기다린다.
- 생성자 인자 `data_manager`와 클래스 `DataManager`를 없앴다. 버전 출처를 바꿔 끼우는 길은 없고, 네트워크를 쓰지 않으려면 `offline=True`를 쓴다. 캐시 위치만 옮기려고 `DataManager(cache_path=...)`를 줬다면 그 파일이 든 디렉터리를 `cache_dir`로 준다(옛 캐시 파일이 남아 있는 경로를 그대로 주면 그 자리에 디렉터리를 만들 수 없어 파일 캐시가 꺼진다).
- `get_headers`의 문자열 인자 `chrome_version`은 정수 인자 `version`이 됐다. 옛 키워드를 쓰면 `TypeError`다.
- 예외 `APIFetchError`, `CacheError`, `DataValidationError`를 없앴다. 안에서 잡혀 사용자에게 올라오지 않던 예외다. 밖으로 나오는 예외는 잘못된 인자를 알리는 `UAError` 하나다.
- 하위 모듈 `macwinua.ua`, `macwinua.core`, `macwinua.constants`, `macwinua.exceptions`를 없앴다. 남은 하위 모듈은 밑줄로 시작하는 내부 모듈뿐이다. 이름 `macwinua.ua`는 0.5처럼 기본 인스턴스로 남고, 없어진 것은 `from macwinua.ua import HeaderGenerator` 같은 하위 모듈 경로다. `from macwinua.exceptions import UAError`는 `ImportError`이므로 `from macwinua import UAError`로 바꾼다.
- `UAError`의 부모가 `Exception`에서 `ValueError`로 바뀌었다. `except UAError`는 그대로 잡고, 이제 `except ValueError`도 이 예외를 잡는다.
- `extra_headers`를 검사한다. 매핑이 아니거나, 이름이나 값이 문자열이 아니거나, 이름에 HTTP token 밖의 글자(공백, 콜론, 줄바꿈 등)가 있거나, 값에 탭 말고 ASCII 제어 문자가 있으면 `UAError`다. 0.5는 그대로 냈다.
- `version`은 오늘의 메이저와 그 아래 둘만 받는다. 극소수에게만 먼저 배포되는 다음 메이저(조기 stable)를 주면 `UAError`다. 0.5는 API 목록 맨 위의 버전을 최신으로 보아 그 메이저를 받았다(2026-11-29에는 159).
- 로거 이름이 `macwinua.core`에서 `macwinua`로 바뀌었다.
- Version History API에 물을 때마다 opener를 새로 만들므로, `urllib.request.install_opener`로 깐 opener를 1.0은 쓰지 않는다. 0.5는 `urllib.request.urlopen`으로 물어 깔아 둔 opener를 거쳤다. 프록시 환경 변수(`HTTPS_PROXY`, `no_proxy` 등)는 물을 때마다 읽어 따르고, 조회가 실패하면 예외 없이 내장 일정의 추정으로 돌아간다.
- 캐시 유효 기간의 기본값이 7일에서 24시간으로 바뀌었다. `cache_ttl`로 바꿀 수 있다.
- 캐시 위치가 `~/.macwinua/`에서 운영체제별 사용자 캐시 디렉터리로 바뀌었다(macOS는 `~/Library/Caches/macwinua/`). 위치는 `cache_dir`로 바꿀 수 있고, 1.0은 `~/.macwinua/`를 쓰지 않으므로 지워도 된다.
- 모듈 속성 `__version__`은 공개 이름 셋과 따로 두고, 코드에 적은 글자가 아니라 배포 정보에서 읽는다. import 경로(`sys.path`)에서 처음 찾은 배포 정보를 읽으므로, 다른 버전이 깔린 환경에서 소스 트리를 경로에 넣어 쓰면 깔린 그 버전이 나온다. 배포 정보를 찾지 못할 때만 `"0+unknown"`이다.
- Python 3.10 지원을 끝냈다. Python 3.11 이상이 필요하다. 3.10과 3.11 이상을 함께 지원하는 프로젝트를 잠그면, uv는 한 lock 안에서 3.10에 0.5.250826을, 3.11 이상에 1.0을 잠가 인터프리터마다 API가 다른 패키지가 깔리고, Poetry 1.8은 0.5.250826 하나를 잠근다. `macwinua<1`로 고정해 모든 인터프리터에 0.5.250826을 깔고 3.10을 뺄 때 옮긴다(README의 「설치」).
- `get_headers`가 `Accept-Encoding: gzip, deflate, br, zstd`를 낸다. 0.5는 이 헤더를 내지 않아 HTTP 클라이언트의 기본값이 나갔다. requests나 httpx를 br과 zstd 디코더 없이 쓰면, 서버가 br이나 zstd로 압축한 응답을 풀지 못해 압축된 바이트를 그대로 받는다. `Accept-Encoding`을 `gzip, deflate`로 덮어쓰거나 디코더를 설치한다(README의 「HTTP 클라이언트에 넘길 때」).

### 동작 변화

- 헤더가 7개에서 13개로 바뀌었다. 이름, 순서, 값을 실제 Chrome이 HTTPS 주소의 최상위 탐색에 보내는 요청과 Chromium 소스에 맞췄다.
  - 새로 내는 헤더는 `Sec-Fetch-Site`, `Sec-Fetch-Mode`, `Sec-Fetch-User`, `Sec-Fetch-Dest`, `Accept-Encoding`, `Priority`다.
  - `Accept-Encoding`은 실제 Chrome 값 `gzip, deflate, br, zstd`다. requests와 httpx를 쓰면 br과 zstd를 풀 패키지가 없을 때 응답을 풀지 못하므로 `gzip, deflate`로 덮어쓰거나, 클라이언트와 Python 버전에 맞는 디코더를 설치한다. 표준 라이브러리 `urllib`은 이 헤더를 뺀다(README의 「HTTP 클라이언트에 넘길 때」).
  - `Priority`는 Chrome이 HTTP/2로만 보내는 헤더라서, HTTP/1.1 클라이언트에서는 뺀다.
  - `sec-ch-ua`의 GREASE 브랜드와 순서는 Chromium과 같은 규칙으로 메이저마다 바뀐다. 0.5는 한 값으로 고정했다.
  - macOS UA의 OS 토큰은 Chrome이 실제로 보내는 `Macintosh; Intel Mac OS X 10_15_7` 하나다. 0.5는 `Mac OS X 14_0`도 섞었다.
  - `Accept`에 `image/jxl`이 들어갔다.
- 버전 무작위 선택을 없앴다. 0.5는 `version`을 주지 않으면 최근 세 버전 가운데 하나를 무작위로 골랐다. 1.0은 늘 오늘의 메이저를 쓴다.
- 플랫폼을 주지 않으면 부를 때마다 mac과 win을 반반으로 고른다. 0.5는 mac의 OS 토큰 둘과 win 하나 가운데서 골라 mac이 2/3였다. 한 세션에서는 `platform`을 정해 준다.
- 위치 인자로 준 문자열 버전(`get_headers("mac", "<메이저>")`)은 `UAError`다. 0.5는 받았다.
- 오늘의 메이저는 Version History API에서 win64 stable로 배포 중인 release의 비율을 보고, 사용자 다수가 쓰는 메이저로 정한다. 닿지 못하거나 오프라인이면 패키지에 넣은 Chromium Dash 출시 일정과 오늘 날짜로 추정한다. 0.5는 API 목록의 버전을 그대로 쓰고, 실패하면 코드에 적어 둔 낡은 세 버전을 썼다.
- 메이저는 UTC 날짜로 센다. 날짜로 정한 메이저는 한국 시각 오전 9시에 바뀐다.
- 조회는 뒤의 스레드에서 돌고, 호출은 최대 2초만 기다린 뒤 추정한 값을 낸다. 0.5는 첫 호출이 사용자 코드 경로에서 API를 불렀고, 연결과 읽기마다 10초 제한을 두었다. 조회가 실패하거나 마감을 넘기면 10분 동안 다시 묻지 않는다(마감을 넘긴 조회가 그사이 성공하면 그때 푼다). 인스턴스마다 따로 기다리므로 한 인스턴스의 조회가 다른 인스턴스를 막지 않는다.
- 플랫폼, 버전의 타입, 추가 헤더는 API에 묻기 전에 검사하고, 버전의 범위는 오늘의 메이저를 구한 뒤에 검사한다.
- API 응답은 1 MiB까지만 읽고, 리다이렉트는 따라가지 않으며, 메이저는 1부터 9999까지만 받는다. 네트워크 오류나 읽을 수 없는 응답은 사용자 코드로 새지 않는다.
- API 요청의 User-Agent는 패키지 버전과 저장소 주소를 담는다(`macwinua/<버전> (+https://github.com/Nuung/MacWinUA)`).
- 캐시 파일은 임시 파일에 쓴 뒤 이름을 바꿔 원자적으로 바꾸고, 한 번만 읽는다. 깨졌거나 타입이 틀리거나 시각이 미래인 캐시는 무시한다. 캐시 디렉터리는 나만 쓸 수 있게(0700) 만들고(Windows에서는 CVE-2024-4030 수정이 든 Python, 곧 3.11.10 이상의 3.11과 3.12.4 이상에서만), 캐시 파일은 4 KiB까지의 일반 파일만 읽으며 POSIX에서는 링크를 따라가지 않는다(Windows에는 이 막음이 없다).
- 오프라인: `HeaderGenerator(offline=True)`이거나 환경 변수 `MACWINUA_OFFLINE`이 켜져 있으면(`1`, `true`, `yes`, `on`) 네트워크도 파일도 쓰지 않는다.
- 로그는 로거 이름 `macwinua`로 DEBUG만 남긴다. 0.5는 처리기가 없는 환경에서 WARNING과 ERROR를 stderr에 찍었다.
- 추가 헤더는 이름의 대소문자를 가리지 않고 같은 이름의 헤더를 그 자리에서 바꾸고, 새 이름은 끝에 붙인다. 값이 빈 문자열이거나 공백뿐이면 그 헤더를 뺀다. 0.5는 대소문자만 다른 이름을 둘 다 냈고 빈 값도 그대로 냈다.
- fork된 자식 프로세스는 조회 상태를 새로 만들어, 부모의 락을 물려받아 멈추지 않는다.

### 패키징 변화

- 빌드 백엔드를 Poetry에서 `uv_build`로 바꿨다. 런타임 의존은 그대로 없다.
- `Requires-Python`이 `>=3.10,<4.0`에서 상한 없는 `>=3.11`로 바뀌었다. 분류자는 Python 3.11부터 3.15까지다.
- 메타데이터가 PEP 639 꼴이 됐다(`Metadata-Version` 2.4). 라이선스는 `License-Expression: MIT`와 `License-File`로 적고, 옛 `License` 필드와 `License :: OSI Approved :: MIT License` 분류자는 없다. `License-Expression`을 읽지 못하는 옛 라이선스 검사 도구는 라이선스를 UNKNOWN으로 볼 수 있다.
- `Author-email`이 주소만 적던 꼴에서 이름과 주소를 함께 적는 꼴(`이름 <주소>`)로 바뀌었다.
- 링크는 `Home-page` 필드 대신 `Project-URL`의 `Homepage`, `Repository`, `Changelog`로 적는다.
- 타입 표시 파일 `py.typed`를 넣었다(PEP 561). mypy 같은 타입 검사기가 이제 이 패키지의 서명을 읽으므로, 예를 들어 `platform`에 `str` 변수를 넘기던 코드에서 새 타입 오류가 날 수 있다(README의 「타입」).
- 배포물에서 0.5의 모듈과 쓰이지 않던 캐시 자료 파일을 뺐다.

### 개발자

- 개발 도구를 Poetry에서 uv로 옮겼다(CI는 uv 0.13.10을 쓴다). `uv sync`, `uv run pytest`를 쓴다.
- pre-commit 설정을 없앴다. 옛 안내대로 pre-commit을 깔았다면 `pre-commit uninstall`로 git 훅을 지운다.
- 배포는 저장해 둔 토큰 대신 Trusted Publishing으로 한다.

### 문서와 오류 메시지

- README, 예시, 주석, docstring, 오류 메시지를 한국어로 썼다. 오류 메시지 문구는 바뀔 수 있으니 문구가 아니라 예외 타입으로 판단한다.

### 0.5.x 지위

Python 3.10에서는 pip가 0.5.250826을 고른다. 0.5 계열은 보안 수정을 포함해 더 내지 않는다. 0.5.250826의 문서는 <https://github.com/Nuung/MacWinUA/tree/v0.5.250826>에 있다.

## 0.5.250826 이전

이 파일을 두기 전의 릴리스라서 따로 적지 않았다.
