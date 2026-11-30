# MacWinUA

> 이 문서는 1.0 문서다. 0.5.250826을 쓰고 있다면 [0.5.250826 문서](https://github.com/Nuung/MacWinUA/tree/v0.5.250826)를 본다.

[![PyPI version](https://img.shields.io/pypi/v/macwinua.svg)](https://pypi.org/project/macwinua/)
[![Python Versions](https://img.shields.io/pypi/pyversions/macwinua.svg)](https://pypi.org/project/macwinua/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Coverage (Python 3.11)](https://img.shields.io/badge/test%20coverage-100%25-brightgreen.svg)](https://github.com/Nuung/MacWinUA/actions/workflows/ci.yaml)
[![CI Status](https://github.com/Nuung/MacWinUA/actions/workflows/ci.yaml/badge.svg)](https://github.com/Nuung/MacWinUA/actions/workflows/ci.yaml)

macOS와 Windows의 Chrome이 실제로 보내는 User-Agent와 요청 헤더를 만드는 라이브러리다.

- 오늘 사용자 다수가 쓰는 Chrome stable 메이저를 Google의 Version History API에 물어 정한다. 닿지 못하면 패키지에 넣어 둔 출시 일정으로 추정한다.
- 헤더의 이름, 순서, 값은 실제 Chrome의 요청을 받아 적은 기록과 Chromium 소스로 맞췄다.
- 표준 라이브러리만 쓴다. 설치되는 의존 패키지가 없다.

## 설치

```bash
pip install macwinua
uv add macwinua
```

Python 3.11 이상이 필요하다. Python 3.10에서는 pip가 0.5.250826을 고른다. 0.5 계열은 보안 수정을 포함해 더 내지 않는다.

Python 3.10과 3.11 이상을 함께 지원하는 프로젝트(예: `requires-python = ">=3.10"`, Poetry의 `python = "^3.10"`)를 lock 도구로 잠그면 도구마다 고르는 버전이 다르다.

- uv는 Python 버전으로 해를 갈라, 한 lock 파일 안에서 3.10에는 0.5.250826을, 3.11 이상에는 1.0을 잠근다. 같은 lock으로 깔아도 인터프리터에 따라 API가 다른 패키지가 깔린다.
- Poetry 1.8은 0.5.250826 하나를 잠가, 3.11 이상에서도 0.5를 깐다.

어느 쪽이든 `macwinua<1`로 고정해 모든 인터프리터에 0.5.250826을 깔고, 3.10을 뺄 때 1.0으로 옮긴다.

## 쓰는 법

공개 이름은 기본 인스턴스 `ua`, 클래스 `HeaderGenerator`, 예외 `UAError` 셋이다. 설치된 버전은 모듈 속성 `__version__`(문자열)으로 읽는다(경로에서 처음 찾은 배포 정보의 버전이고, 배포 정보가 없으면 `"0+unknown"`). 메서드는 `get_headers(platform, version, extra_headers)`와 `user_agent(platform, version)` 둘이다.

```python
from macwinua import ua

headers = ua.get_headers()
mac_headers = ua.get_headers("mac")
win_user_agent = ua.user_agent("win")
print(headers["User-Agent"])
```

- `platform`은 `"mac"`이나 `"win"`이다. 주지 않으면 부를 때마다 둘 가운데 하나를 무작위로 고른다. 한 세션의 요청이 같은 브라우저에서 온 것처럼 보여야 하면 `platform`을 정해 준다.
- `version`을 주지 않으면 오늘의 메이저를 쓴다.
- `get_headers`는 부를 때마다 새 `dict`를 돌려준다.

### 버전

`version`은 정수이고, 오늘의 메이저와 그 아래 둘만 받는다. 다음 메이저(오늘의 메이저보다 큰 값)는 아직 사용자 다수가 쓰지 않으므로 받지 않는다. 범위 밖이면 받을 수 있는 값을 적은 `UAError`가 난다. 메이저는 두 주쯤마다 바뀌므로 숫자를 박아 두지 말고 예시처럼 오늘의 메이저에서 계산해 쓴다.

```python
from macwinua import UAError, ua

user_agent = ua.user_agent("mac")
current = int(user_agent.split("Chrome/")[1].split(".")[0])
try:
    older = ua.get_headers("mac", version=current - 2)
except UAError:
    # 두 호출 사이에 오늘의 메이저가 바뀌었다. 버전을 주지 않고 오늘의 메이저로 받는다.
    older = ua.get_headers("mac")

try:
    ua.get_headers("mac", version=current + 1)
except UAError as error:
    print(type(error).__name__, error)
```

- `version`을 줘도 허용 범위를 보려면 오늘의 메이저가 필요해서, 온라인 첫 호출은 최대 2초를 기다릴 수 있다. 기다리지 않으려면 `offline=True`를 쓴다.
- 온라인 값과 오프라인 추정은 1 차이 날 수 있어서, 같은 `version=<메이저-2>`가 네트워크 상태에 따라 받아지기도 하고 `UAError`가 되기도 한다.
- 두 호출 사이에 오늘의 메이저가 바뀌면(UTC 날짜가 바뀌거나, 늦게 끝난 온라인 조회가 값을 바꾸면) 앞에서 구한 메이저로 계산한 `version`도 `UAError`가 된다. 그래서 예시는 계산한 버전을 주는 호출을 `except UAError`로 감싼다.

### 추가 헤더

`extra_headers`는 이름의 대소문자를 가리지 않고 얹는다. 같은 이름이 있으면 그 자리에서 내가 준 이름과 값으로 바뀌고, 새 이름은 끝에 붙는다.

```python
from macwinua import ua

headers = ua.get_headers(
    "win",
    extra_headers={"accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8", "X-Request-Id": "42", "Sec-Fetch-User": ""},
)
print(list(headers))
```

- 이름은 HTTP token 글자(RFC 9110)만 쓸 수 있고, 값에는 탭 말고 ASCII 제어 문자(줄바꿈, NUL, DEL 등)를 쓸 수 없다. 어기면 `UAError`다.
- 값이 빈 문자열이거나 공백뿐이면 그 헤더를 뺀다.
- 매핑이 아니거나 이름과 값이 문자열이 아니어도 `UAError`다.

### 오류

밖으로 나오는 예외는 잘못된 인자를 알리는 `UAError` 하나이고, `ValueError`의 하위 클래스다. 플랫폼, 버전의 타입, 추가 헤더는 API에 묻기 전에 검사한다. 오류 메시지는 한국어이고 바뀔 수 있으니, 문구가 아니라 예외 타입(`UAError`)으로 판단한다.

```python
from macwinua import UAError, ua

try:
    headers = ua.get_headers(extra_headers={"Bad Name": "1"})
except UAError:
    headers = ua.get_headers()
```

### 타입

공개 서명의 `platform`은 `Literal["mac", "win"] | None`이다. 이 별칭은 공개 이름이 아니므로, 문자열 변수를 넘길 때는 내 코드의 주석에 같은 `Literal`을 쓴다. 실행 중에 잘못된 값이 오면 `UAError`다. 패키지는 `py.typed`를 담고 있어 mypy 같은 타입 검사기가 서명을 읽는다.

```python
from typing import Literal

from macwinua import ua

platform: Literal["mac", "win"] = "win"
headers = ua.get_headers(platform)
```

## 헤더

`get_headers`는 다음 13개를 Chrome이 보내는 순서대로 낸다. 이름의 대소문자는 HTTP/1.1로 보낼 때의 꼴이다.

```text
sec-ch-ua
sec-ch-ua-mobile
sec-ch-ua-platform
Upgrade-Insecure-Requests
User-Agent
Accept
Sec-Fetch-Site
Sec-Fetch-Mode
Sec-Fetch-User
Sec-Fetch-Dest
Accept-Encoding
Accept-Language
Priority
```

- 이 헤더는 사용자가 주소창에 HTTPS 주소를 넣어 연 최상위 탐색의 값이다. 평문 http 대상과 XHR, fetch 요청에는 Chrome이 다른 값을 보낸다.
- `Accept-Language`는 `en-US,en;q=0.9`이다. 다른 언어가 필요하면 추가 헤더로 바꾼다.
- 헤더로는 TLS 지문(JA3, JA4)과 HTTP/2 지문을 바꿀 수 없다. 지문까지 Chrome과 맞춰야 하면 curl_cffi 같은 클라이언트에 이 헤더를 넘긴다.

### HTTP 클라이언트에 넘길 때

- `Accept-Encoding`은 실제 Chrome 값(`gzip, deflate, br, zstd`)이다. requests와 httpx로 보낼 때는, 두 클라이언트가 br과 zstd를 풀 패키지 없이는 응답을 풀지 못하므로 `Accept-Encoding`을 `gzip, deflate`로 덮어쓴다. br과 zstd까지 그대로 보내려면 클라이언트에 맞는 디코더를 설치한다.
  - br은 requests(urllib3)와 httpx 모두 `brotli`로 푼다.
  - zstd를 requests(urllib3)로 풀려면 Python 3.13 이하에서는 `urllib3[zstd]`(`backports.zstd`를 깐다)를 설치한다. Python 3.14 이상에서는 표준 라이브러리로 풀려 따로 설치하지 않는다. urllib3 2.6.0부터 2.8.0까지의 동작이다.
  - zstd를 httpx로 풀려면 Python 버전과 상관없이 `zstandard`(`httpx[zstd]`)를 설치한다.
- 표준 라이브러리 `urllib`은 응답 압축을 풀지 않으므로 `Accept-Encoding`을 뺀다.
- `Priority`는 Chrome이 HTTP/2로만 보내는 헤더라서, HTTP/1.1로 보내는 클라이언트(requests, `urllib`)에서는 `headers.pop("Priority")`로 뺀다.
- HTTP 클라이언트는 헤더 순서와 이름 꼴을 바꿀 수 있다. requests는 세션의 기본 헤더를 앞에 두므로 `Session.headers`를 통째로 이 헤더로 바꾼다(`session.headers = headers`). `urllib`은 이름을 `Sec-ch-ua`처럼 첫 글자만 대문자로 바꾼다.

```python
import urllib.request

from macwinua import ua

headers = ua.get_headers("win")
# urllib은 압축을 풀지 않고 HTTP/1.1로 보내므로 두 헤더를 뺀다.
headers.pop("Accept-Encoding")
headers.pop("Priority")
request = urllib.request.Request("https://example.com/", headers=headers)
```

## 오늘의 메이저를 정하는 법

기본은 온라인이다. 처음 메이저가 필요할 때 Version History API에 win64 stable의 배포 중 release를 묻고, 사용자 다수가 쓰는 메이저를 고른다. 얻은 값은 `cache_ttl`(기본 24시간) 동안 메모리와 캐시 파일에 두고 다시 묻지 않는다.

- 호출은 조회를 최대 2초만 기다린다. 넘기면 추정한 값을 내고, 조회는 뒤에서 끝까지 이어 가 끝나면 그 값을 쓴다. 그 조회가 도는 동안 오는 호출은 다시 기다리지 않고 추정한 값을 낸다.
- 호출 도중에 같은 스레드의 시그널 처리기나 로그 처리기가 같은 생성기를 다시 부르면, 다시 부른 호출은 기다리지 않고 기억해 둔 값이나 추정한 값을 바로 낸다. 뒤에서 도는 조회 스레드 안의 로그 처리기가 그 생성기를 부를 때도 같다.
- 이 기다림은 부른 스레드를 막으므로, 코루틴 안에서 부르면 그동안 이벤트 루프도 멈춘다. 코루틴 안에서는 `await asyncio.to_thread(ua.get_headers, "mac")`처럼 다른 스레드에서 부르거나, 이벤트 루프를 띄우기 전에 한 번 불러 둔다(`cache_ttl`이 지나거나, 조회가 실패하거나 마감을 넘기고 10분이 지나면 다시 기다릴 수 있다).
- 조회가 실패하면 10분 동안 API에 다시 묻지 않고 추정을 쓴다. 이 억제는 `cache_ttl=timedelta(0)`보다 앞선다. 한 프로세스 안에서 같은 캐시 파일을 쓰는 인스턴스끼리는 이 억제를 함께 쓴다. 마감을 넘긴 조회도 그때부터 같은 억제를 걸어, 그 조회가 도는 동안 새로 만든 인스턴스도 기다리지 않고 추정을 쓴다. 그 조회가 늦게라도 성공하면 억제를 푼다.
- API 응답은 1 MiB까지만 읽고, 리다이렉트는 따라가지 않으며, 메이저는 1부터 9999까지만 받는다. 그렇지 않은 응답은 실패로 본다.
- 오프라인이거나 API에 닿지 못하면 패키지에 넣어 둔 Chromium Dash 출시 일정으로 추정한다. 새 메이저는 stable 날짜에서 6일 뒤 다수가 된다고 보고, 일정표가 끝난 뒤는 두 주마다 하나씩 올려 센다.
- 내장 일정을 만든 날부터 180일 동안은, 온라인 값이 추정과 2 이상 다르면 그 값을 믿지 않고 추정을 쓴다.
- 오늘의 메이저는 UTC 날짜로 센다. 그래서 날짜로 정한 메이저는 한국 시각 오전 9시에 바뀐다.

### 오프라인

`HeaderGenerator(offline=True)`로 만들었거나 환경 변수 `MACWINUA_OFFLINE`이 켜져 있으면, 네트워크도 파일도 쓰지 않고(캐시 읽기도 하지 않음) 내장 일정과 오늘 날짜로만 정한다. 둘 가운데 하나라도 켜면 오프라인이다.

- `MACWINUA_OFFLINE`은 값이 `1`, `true`, `yes`, `on`일 때 켜진다. 대소문자와 앞뒤 공백은 가리지 않고, 그 밖의 값은 꺼진 것이다.
- 환경 변수는 메이저를 정할 때마다 읽으므로 import 뒤에 켜도 기본 `ua`에 먹는다. 다만 켜기 전에 시작한 조회는 끝나면 캐시 파일을 쓸 수 있다.
- 내 시험과 CI에서는 `MACWINUA_OFFLINE=1`을 켜 두면 네트워크 없이 날짜만으로 값이 정해진다.

```bash
MACWINUA_OFFLINE=1 python app.py
```

## 캐시

```python
from datetime import timedelta
from pathlib import Path

from macwinua import HeaderGenerator

offline = HeaderGenerator(offline=True)
shared = HeaderGenerator(cache_dir=Path.home() / ".my-app" / "cache", cache_ttl=timedelta(hours=6))
refresh = HeaderGenerator(cache_ttl=timedelta(0))
print(offline.user_agent("mac"))
```

`cache_dir`를 주지 않으면 운영체제의 사용자 캐시 디렉터리를 쓴다. 파일 이름은 `chrome-stable-major.json`이다.

- macOS: `~/Library/Caches/macwinua/`
- Windows: `%LOCALAPPDATA%\macwinua\Cache\` (`LOCALAPPDATA`가 없거나 상대 경로면 `~\AppData\Local\macwinua\Cache\`)
- 그 밖: `$XDG_CACHE_HOME/macwinua/` (`XDG_CACHE_HOME`이 없거나 상대 경로면 `~/.cache/macwinua/`)

규칙:

- `cache_dir`에는 파일이 아니라 디렉터리를 준다. 상대 경로를 주면 현재 디렉터리를 기준으로 그대로 쓴다. 빈 문자열이거나 문자열도 경로도 아니면 `UAError`다.
- 캐시 디렉터리를 새로 만들 때는 나만 쓸 수 있게(0700) 만든다(Windows에서는 CVE-2024-4030 수정이 든 Python, 곧 3.11.10 이상의 3.11과 3.12.4 이상에서만 이 권한이 걸린다). 캐시 파일은 4 KiB까지의 일반 파일만 읽고, POSIX에서는 링크를 따라가지 않는다(Windows에는 이 막음이 없다).
- 이미 있는 디렉터리는 그대로 쓴다. 라이브러리는 이미 있는 디렉터리의 소유자와 권한을 보지 않으므로, `/tmp`나 `/var/tmp` 아래처럼 남이 먼저 만들 수 있는 곳 말고 홈 아래 같은 나만 쓰는 곳을 준다.
- `cache_ttl`은 `timedelta`이고 기본 24시간이다. `timedelta(0)`이면 그 인스턴스는 부를 때마다 API에 묻는다. 음수이거나 `timedelta`가 아니면 `UAError`다.
- 0.5가 쓰던 `~/.macwinua/`는 1.0이 쓰지 않으므로 지워도 된다.

## 로그

라이브러리는 로거 이름 `macwinua`로 DEBUG 로그만 남긴다(한국어). WARNING 이상은 내지 않고 붙은 처리기는 `NullHandler`뿐이라, 따로 설정하지 않으면 아무것도 찍히지 않는다. 조회 실패의 까닭 같은 것을 보려면 `logging.basicConfig(level=logging.DEBUG)`처럼 처리기를 단다.

## fork 주의

- Python 3.12부터는 스레드가 살아 있는 프로세스에서 `os.fork()`를 부르면 `DeprecationWarning`이 난다. 온라인 조회는 뒤에서 스레드로 돈다.
- macOS에서는 스레드가 있던 프로세스를 fork한 자식이 `urllib`을 쓰면 시스템 프록시 조회에서 멈추거나 죽을 수 있다. 자식에서 조회하려면 `no_proxy` 같은 프록시 환경 변수를 두거나 `spawn`으로 프로세스를 띄운다.
- 라이브러리는 fork된 자식에서 자기 조회 상태를 새로 만들어, 부모의 락을 물려받아 멈추는 일은 없다.

## 0.5에서 1.0으로 옮기기

1.0은 옛 이름을 남겨 두는 호환 계층 없이 공개 표면을 줄였다. 1.0 칸의 코드는 그대로 돌릴 수 있고, `<메이저>`는 정수 메이저 자리다.

바뀐 점 전체는 [변경 기록](https://github.com/Nuung/MacWinUA/blob/main/CHANGELOG.md)에 있다.

| 0.5 | 1.0 | 설명 |
|---|---|---|
| `MacWinUA()` | `HeaderGenerator()` | `MacWinUA`는 `HeaderGenerator`의 별칭이었다. |
| `macwinua.get_chrome_headers()` | `ua.get_headers()` | 모듈 함수 대신 기본 인스턴스 `ua`의 메서드를 쓴다. |
| `ua.chrome` | `ua.user_agent()` | 플랫폼을 주지 않으면 mac과 win 가운데 하나를 고른다. 버전은 0.5처럼 최근 버전 가운데 무작위로 고르지 않고 늘 오늘의 메이저다. |
| `ua.random` | `ua.user_agent()` | `ua.chrome`과 같다. |
| `ua.mac` | `ua.user_agent("mac")` | 속성 대신 메서드다. |
| `ua.windows` | `ua.user_agent("win")` | 플랫폼 이름은 `"win"`이다. |
| `ua.latest` | `ua.user_agent()` | 버전을 주지 않으면 늘 오늘의 메이저다. |
| `ua.get_headers(chrome_version="<메이저>")` | `ua.get_headers(version=<메이저>)` | 정수만 받는다. 옛 키워드를 쓰면 `TypeError`, 문자열 버전(`get_headers("mac", "<메이저>")`)은 `UAError`다. |
| `ua.force_update()`, `macwinua.force_update()` | 대체 없음 | 24시간마다 저절로 다시 묻는다. 한 번 새로 받으려면 `HeaderGenerator(cache_ttl=timedelta(0))`으로 만든 인스턴스로 한 번 부른다. 새로 받은 값은 그 인스턴스와 캐시 파일에만 들어가서, 이미 값을 얻은 기본 `ua`는 최대 24시간 옛 값을 낼 수 있다. 조회가 실패하거나 마감을 넘긴 뒤 10분 동안은(마감을 넘긴 조회가 그사이 성공하면 그때까지) 같은 캐시 파일을 쓰는 새 인스턴스도 다시 묻지 않고, 첫 호출은 조회를 2초까지만 기다리고 넘기면 추정한 값을 낸다. |
| `HeaderGenerator(data_manager=DataManager())` | 대체 없음 | 버전 출처를 바꿔 끼우는 길은 없다. 네트워크를 쓰지 않으려면 `offline=True`를 쓴다. 캐시 위치만 옮기려고 `DataManager(cache_path=...)`를 줬다면 그 파일이 든 디렉터리를 `cache_dir`로 준다(옛 캐시 파일이 남아 있는 경로를 그대로 주면 그 자리에 디렉터리를 만들 수 없어 파일 캐시가 꺼진다). |
| `from macwinua.exceptions import UAError` | `from macwinua import UAError` | `UAError`는 이제 `ValueError`의 하위 클래스다. |
| `APIFetchError`, `CacheError`, `DataValidationError` | 대체 없음 | 안에서 잡혀 사용자에게 올라오지 않던 예외다. 1.0이 밖으로 내는 예외는 `UAError` 하나다. |
| `from macwinua.ua import HeaderGenerator`, `import macwinua.core`, `import macwinua.constants` | `from macwinua import HeaderGenerator` | 하위 모듈 경로만 없어졌다. 이름 `macwinua.ua`는 0.5처럼 기본 인스턴스로 남는다. 남은 하위 모듈은 밑줄로 시작하는 내부 모듈뿐이라, 공개 이름은 `macwinua`에서 가져온다. |
| `~/.macwinua/` | 운영체제별 캐시 디렉터리 | 위 「캐시」 절을 본다. 옛 디렉터리는 지워도 된다. |
| 캐시 유효 기간 7일 | 캐시 유효 기간 24시간 | 기본값이 바뀌었다. `cache_ttl`로 바꿀 수 있다. |
| 로거 이름 `macwinua.core` | 로거 이름 `macwinua` | 로그 설정은 새 이름에 건다. 1.0은 DEBUG 로그만 남긴다(위 「로그」 절). |
| `extra_headers`를 검사 없이 냄 | `extra_headers`를 검사함 | 이름이 HTTP token 글자가 아니거나 값에 ASCII 제어 문자가 있으면 `UAError`다(위 「추가 헤더」 절). |
| 헤더 7개 | 헤더 13개 | 이름, 순서, 값을 실제 Chrome의 최상위 탐색과 맞췄다(위 「헤더」 절). `Accept-Encoding`에 br, zstd가 들어가므로 requests, httpx는 이 헤더를 덮어쓰거나 디코더를 설치한다(위 「HTTP 클라이언트에 넘길 때」 절). |
| Python 3.10 이상 | Python 3.11 이상 | 3.10과 3.11 이상을 함께 잠그는 프로젝트는 `macwinua<1`로 고정한다(위 「설치」 절). |

## 버전 정책

- 1.x 동안 공개 이름 셋(`ua`, `HeaderGenerator`, `UAError`)과 메서드 둘(`get_headers`, `user_agent`), 모듈 속성 `__version__`은 그대로 둔다. 헤더 값은 실제 Chrome을 따라 바뀐다(같은 1.x 안에서도).
- Python 3.11 이상을 지원한다. 3.11 지원이 끝나는 2027-10 뒤 첫 릴리스에서 하한을 3.12로 올리고, 그때 타입 별칭과 제네릭을 PEP 695 문법으로 바꾼다. 그 뒤로도 CPython 지원 종료를 따른다.

## 개발

CI는 uv 0.13.10을 쓴다.

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

- 시험은 네트워크를 막고 `MACWINUA_OFFLINE=1`을 켠 채로 돈다. 실제 Version History API를 부르는 시험은 `uv run pytest -m live`로 따로 돌린다.
- coverage는 `uv run coverage run -m pytest`와 `uv run coverage report`로 잰다. 배지의 값은 Python 3.11에서 잰 값이다.
- 배포물은 `uv build --no-sources`로 만들고, `uv run python tools/check_dist.py dist`로 파일 목록과 실행 의존이 없음을 본다. 설치본은 배포물마다 `uv run --isolated --no-project --with <배포물> python -I tools/smoke_installed.py`로 써 본다. CI도 같은 검사를 한다.

## 처음 한 번

배포 워크플로를 처음 쓰기 전에 저장소 관리자가 한 번 해 둘 일이다. 워크플로 파일로는 할 수 없다.

1. PyPI와 TestPyPI의 프로젝트 설정에 Trusted Publisher를 등록한다. 소유자 `Nuung`, 저장소 `MacWinUA`, 워크플로 `publish.yaml`이고, environment 이름은 PyPI가 `pypi`, TestPyPI가 `testpypi`다.
2. GitHub 저장소 설정에 environment `pypi`와 `testpypi`를 만들고 보호 규칙을 건다. 둘 다 필수 검토자를 두고, `pypi`는 배포할 수 있는 ref를 `v*` 태그로만 제한한다.
3. 라벨 `testpypi-publish`를 만든다.
4. 옛 배포 워크플로가 쓰던 저장소 비밀 `PYPI_TOKEN`을 지우고, PyPI 계정 설정에서 그 토큰을 폐기한다.

손으로 실행(`workflow_dispatch`)하려면 워크플로 파일이 기본 브랜치에 있어야 한다. 그래서 이 워크플로를 기본 브랜치에 머지하기 전의 rc는 같은 저장소 PR에 `testpypi-publish` 라벨을 붙여 TestPyPI에 올린다.

## 릴리스 절차

1. 내장 출시 일정을 새로 받는다. 이 도구는 새 일정으로 추정한 메이저와 API의 다수 메이저를 찍고, 둘이 1 넘게 벌어지거나 API나 Dash 자료가 이상하면(Dash에 닿지 못함, 응답이 1 MiB를 넘음 등) 쓰지 않고 1로 끝난다.

   ```bash
   uv run python tools/update_release_data.py
   ```

2. 맥에서 실제 Chrome의 헤더를 다시 받아 적고 시험을 돌린다: `uv run python tools/capture_chrome_headers.py --out tests/data/ --mode headed`, `uv run pytest`. 이 도구는 HTTP/1.1 캡처만 받는다. HTTP/2 캡처는 결함 대장 `docs/review-1.0.0.md`의 「HTTP/2 캡처 명령」에 있는 NetLog 추출 명령으로 받아, 시험을 돌리기 전에 `tests/data/chrome-<버전>-mac-headed-h2.json`으로 둔다. 헤더 대조 시험은 `tests/data/`에 있는 창이 있는 Chrome의 캡처를 모두 그 캡처를 받은 날짜와 메이저로 견준다.
3. `uv version <새 버전>`으로 버전을 올린다. 사전 배포 표시가 없는 정식 판으로 처음 올릴 때는 `pyproject.toml`의 분류자도 `Development Status :: 5 - Production/Stable`로 올린다.
4. PR을 열어 CI를 통과시키고 머지한다.
5. `v<버전>` 태그를 push하면 배포 워크플로가 PyPI에 올린다. 저장해 둔 토큰 없이 Trusted Publishing으로 올리며, 올리는 작업은 GitHub environment `pypi`에서 돈다.

`v*` 태그는 rc 버전이라도 실제 PyPI에 올라간다. 시험 배포는 TestPyPI로만 한다(배포 워크플로를 손으로 실행하거나, 같은 저장소 PR에 `testpypi-publish` 라벨을 붙인다).

## 라이선스

MIT
