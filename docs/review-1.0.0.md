# MacWinUA 1.0.0 결함 대장

0.5.250826을 1.0.0으로 올리면서 찾은 결함과 그 처리를 한곳에 적는다. 결함은 고치거나 고치지 않는 이유를 적은 뒤에 닫고, 1.0.0을 내기 전에 열린 행이 없어야 한다.

## 기준

- 기준 커밋: `3762618`(0.5.250826). 발견 회차가 「초기」인 행의 「위치」 칸은 이 커밋의 파일과 줄 번호다.
- 확인일을 따로 적지 않은 근거는 2026-11-29에 확인했다.

### 심각도

| 심각도 | 뜻 |
|---|---|
| 치명 | 대량 차단을 부르는 틀린 헤더, 데이터 손상, 보안 문제 |
| 높음 | 기능이 틀리거나 사용자 코드로 예외가 새어 나감 |
| 중간 | 드문 조건에서 생기는 오동작, 문서와 동작이 다름 |
| 낮음 | 표현, 일관성, 유지보수 문제 |

처음 적은 심각도는 잠정값이고 검토 회차에서 바뀔 수 있다.

### 열의 뜻

| 열 | 뜻 |
|---|---|
| 번호 | `R-`과 숫자 세 자리. 한번 붙인 번호는 다시 쓰지 않는다. |
| 심각도 | 위 네 단계 가운데 하나 |
| 위치 | 기준 커밋의 `파일:줄`. 검토 회차에서 찾은 행은 그 회차의 기준 커밋(「검토 회차」 표)을 기준으로 하고, 「전체 검토」 행은 커밋 `09950c7`을 기준으로 한다. 파일이 없어서 생긴 결함은 있어야 할 자리를 적는다. |
| 설명 | 무엇이 틀렸는지 |
| 근거 | 틀렸다고 본 이유. 외부 사실은 URL을 적는다. |
| 처리 | 닫힌 행은 「고침: 커밋. 증거: 회귀 증거」 또는 「안 고침: 이유」. 열린 행은 「예정: 붙일 회귀 증거」. |
| 발견 회차 | 「초기」는 검토를 시작하기 전에 모은 후보다. 그 뒤는 검토 회차 번호를 적고, push 전에 한 전체 검토에서 찾은 행은 「전체 검토」를 적는다. 「변경분 확인」 절의 확인에서 찾은 행은 「변경분 확인 N」(그 절의 차례)을 적는다. TestPyPI에 올리기 전에 동시성과 리팩터링 후보를 점검하며 찾은 행은 「리팩터링 점검」을 적는다. 그 점검과 그 뒤 「변경분 확인」에서 찾은 행의 위치는 커밋 `7b7a7c0` 기준이고, 그 커밋에 없던 코드에서 생긴 결함은 결함을 들인 커밋을 적는다. |
| 상태 | 「열림」 또는 「닫힘」 |

회귀 증거는 세 가지다. 「증거:」 뒤에 백틱으로 감싸 적는다.

1. 시험 이름: `tests/test_*.py`에 있는 시험 함수. 그 시험의 이름(`test_r036_` 꼴)이나 docstring, 바로 위 주석(`R-036: ...` 꼴, 데코레이터 안의 주석 포함)에 행 번호가 있어야 한다. 매개변수화 시험은 대괄호 앞의 함수 이름으로 본다.
2. 문서 위치: 저장소 안의 파일 경로(줄 번호를 붙여도 됨)
3. 도구 규칙 코드: `ruff`와 규칙 코드. `pyproject.toml`에서 켜져 있어야 한다.

### 사용자가 확인한 결정 (2026-11-29)

- 작업 중에 만든 규칙 문서(`AGENTS.md`, `CLAUDE.md`, `SYSTEM_DESIGN.md`)와 `.gitignore` 변경을 작업 브랜치에 그대로 커밋한다.
- 오프라인 날짜 추정은 Chromium Dash 일정표를 쓴다. 일정표 끝 너머는 14일 주기로 외삽하고, stable 날짜 뒤 6일을 지연으로 둔다.
- `Accept-Encoding`은 실제 Chrome 값인 `gzip, deflate, br, zstd`를 낸다.
- 배포 워크플로는 빌드 산출물을 작업 출력으로 넘긴다. 수동 실행을 쓸 수 없을 때는 PR 라벨 트리거를 대안으로 둔다.
- TestPyPI 확인 뒤 버전을 `1.0.0`으로 정하고 `Development Status :: 5 - Production/Stable`로 올리는 커밋을 마지막에 둔다.
- 허용 버전은 현재 메이저와 그 앞 둘, 모두 세 개로 유지한다.
- 헤더 기준은 HTTPS와 HTTP/2의 최상위 탐색 요청이다. `Priority`를 포함해 13개를 낸다.
- 출시 일정 자료와 날짜 추정을 `ReleaseSchedule` 클래스 하나로 묶는다.

## 결함 표

| 번호 | 심각도 | 위치 | 설명 | 근거 | 처리 | 발견 회차 | 상태 |
|---|---|---|---|---|---|---|---|
| R-001 | 높음 | `macwinua/constants.py:15-16` | API가 실패할 때 쓰는 대체 버전이 139, 138, 137로 낡았다. | 설치된 Chrome은 158이다(로컬 확인). | 고침: `4091826`. 증거: `test_r001_r032_generator_default_major_follows_schedule` | 초기 | 닫힘 |
| R-002 | 높음 | `macwinua/constants.py:22` | mac 플랫폼 토큰에 `Mac OS X 14_0` 변형이 있다. 실제 Chrome은 `10_15_7`로 고정해 보낸다. | <https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils.cc>의 `GetUnifiedPlatform`, 캡처(아래 「Windows 근거」) | 고침: `e4a642e`, `d13af40`. 증거: `test_r002_generator_user_agent_matches_chromium_source`, `test_r002_platform_token_matches_chromium_unified_platform` | 초기 | 닫힘 |
| R-003 | 치명 | `macwinua/core.py:204` | `sec-ch-ua`의 GREASE 브랜드와 순서가 `"Not/A)Brand";v="99"`로 고정이다. 실제 값은 메이저마다 바뀐다. | 같은 파일의 `GetGreasedUserAgentBrandVersion`, `GetRandomOrder`, `GenerateBrandVersionList`, 캡처(아래 「Windows 근거」) | 고침: `f7718ad`. 증거: `test_r003_generator_sec_ch_ua_matches_captured_chrome`, `test_r003_sec_ch_ua_order_depends_on_major` | 초기 | 닫힘 |
| R-004 | 높음 | `macwinua/constants.py:30-38`, `macwinua/ua.py:118-124` | 탐색 요청의 `Sec-Fetch-*`, `Accept-Encoding`, `Priority`가 없고 헤더 순서가 실제 Chrome과 다르다. | 실제 Chrome 캡처(아래 「헤더 캡처」 절) | 고침: `c5bfe31`. 증거: `test_r004_r033_generator_headers_match_chrome_capture` | 초기 | 닫힘 |
| R-005 | 낮음 | `macwinua/macwinua_cache.json` | 쓰이지 않는 캐시 파일이 저장소와 배포물에 들어 있다. | 코드 읽기, 배포된 0.5.250826 wheel의 파일 목록(<https://pypi.org/pypi/macwinua/0.5.250826/json>) | 고침: `f3f650e`. 증거: `test_r005_package_has_no_legacy_modules_or_data` | 초기 | 닫힘 |
| R-006 | 중간 | `macwinua/core.py:140-171`, `README.md:252-253`, `README.md:293-301` | `APIFetchError`와 `CacheError`는 안에서 잡혀 사용자에게 올라오지 않는데 README는 잡으라고 안내한다. | 코드 읽기 | 고침: `893b3fb`, `b147d25`. 증거: `test_public_surface_matches_1_0_minimum`, `README.md:232-252` | 초기 | 닫힘 |
| R-007 | 낮음 | `macwinua/__init__.py:19` | `get_chrome_headers(*args, **kwargs)`가 매개변수와 반환 타입 정보를 잃는다. | 코드 읽기 | 고침: `9f1ab5f`, `6f229e1`, `893b3fb`. 증거: `test_r007_public_method_signatures_match_1_0_contract` | 초기 | 닫힘 |
| R-008 | 중간 | `pyproject.toml:22`, `.github/workflows/ci.yaml:14` | Python `^3.10`을 선언했지만 CI는 3.11부터 3.13만 돌려 3.10은 검증된 적이 없다. | 코드 읽기. 3.10은 2026-10에 지원이 끝났다(<https://devguide.python.org/versions/>). | 고침: `90a6337`, `da3444b`. 증거: `test_r008_python_support_declarations_agree`, `test_r008_ci_matrix_matches_python_classifiers` | 초기 | 닫힘 |
| R-009 | 낮음 | `macwinua/core.py:49-75` | `CacheManager.is_valid()`와 `load()`가 캐시 파일을 두 번 읽는다. 그 사이에 파일이 바뀔 수 있다. | 코드 읽기 | 고침: `6f229e1`. 증거: `test_r009_reads_cache_once` | 초기 | 닫힘 |
| R-010 | 중간 | `macwinua/core.py:77-91` | 캐시 쓰기가 원자적이지 않다. 여러 프로세스가 함께 쓰고 읽으면 깨진 JSON을 볼 수 있다. | 코드 읽기 | 고침: `6f229e1`. 증거: `test_r010_generator_keeps_previous_cache_file_when_replace_fails` | 초기 | 닫힘 |
| R-011 | 중간 | `macwinua/core.py:215` | `DataManager._lock`이 클래스 변수라 모든 인스턴스가 락 하나를 나눠 쓴다. | 코드 읽기 | 고침: `5bbe9ea`. 증거: `test_r011_r027_instances_do_not_block_each_other` | 초기 | 닫힘 |
| R-012 | 중간 | `macwinua/constants.py:11`, `macwinua/core.py:115` | 첫 호출이 사용자 코드 경로에서 네트워크를 최대 10초 기다린다. | 코드 읽기 | 고침: `5bbe9ea`. 증거: `test_r012_generator_first_call_does_not_wait_for_slow_api` | 초기 | 닫힘 |
| R-013 | 중간 | `macwinua/constants.py:9`, `macwinua/core.py:109` | 버전을 `win` 플랫폼의 `/versions`에서만 가져와 mac에도 쓴다. 배포 비율과 쪽 넘김을 보지 않는다. | <https://developer.chrome.com/docs/web-platform/versionhistory/reference>, 아래 「Version History API」 절 가장 큰 `fractionGroup`만 쓰는 가정과 `pinnable` 판단의 근거는 그 절의 「판정 순서와 손계산」에 있다. | 고침: `ee53374`. 증거: `test_r013_generator_queries_win64_stable_serving_releases` | 초기 | 닫힘 |
| R-014 | 낮음 | `macwinua/core.py:113` | API 요청의 User-Agent가 `MacWinUA/1.0.0`으로 고정이라 패키지 버전과 다르다. | 코드 읽기 | 고침: `3e400d0`. 증거: `test_r014_api_request_user_agent_has_package_version` | 초기 | 닫힘 |
| R-015 | 낮음 | `macwinua/core.py:36` | 캐시 위치가 홈 디렉터리의 `.macwinua`로 고정이고 공개 API로 바꿀 수 없다. | 코드 읽기 | 고침: `6f229e1`, `5b7b382`. 증거: `test_r015_generator_reuses_cache_across_instances`, `test_r015_generator_default_cache_dir_per_platform` | 초기 | 닫힘 |
| R-016 | 낮음 | `pyproject.toml:3`, `macwinua/__init__.py:39` | 버전 번호가 두 곳에 있어 어긋날 수 있다. | 코드 읽기 | 고침: `893b3fb`. 증거: `test_r016_version_matches_pyproject`, `test_r016_package_has_no_version_literal`, `test_r016_package_version_falls_back_when_not_installed` | 초기 | 닫힘 |
| R-017 | 낮음 | `pyproject.toml:26`, `pyproject.toml:31-35` | ruff 설정이 낡은 형식이다. 최상위 `select`를 쓰고 ruff를 `^0.1.6`으로 묶었다. | 코드 읽기 | 고침: `e99a0da`, `8b9f720`. 증거: `pyproject.toml`(tool.ruff.lint 절) | 초기 | 닫힘 |
| R-018 | 중간 | `SECURITY.md:3-13` | `SECURITY.md`가 템플릿 그대로이고 버전 표(5.1.x 등)가 실제와 다르다. | 코드 읽기 | 고침: `63e47ac`. 증거: `test_docs_state_required_facts[security-supported-versions-and-reporting-path]` | 초기 | 닫힘 |
| R-019 | 중간 | `examples/basic_usage.py:106`, `examples/basic_usage.py:136`, `examples/basic_usage.py:226` | 예시가 없어질 API와 requests, httpx를 쓰고 함수 안에서 import한다. | 코드 읽기, `AGENTS.md`의 import 규칙 | 고침: `044440a`. 증거: `test_documented_code_runs_offline_without_io[examples/basic_usage.py]` | 초기 | 닫힘 |
| R-020 | 낮음 | `macwinua/constants.py:6`, `macwinua/core.py:12`, `macwinua/ua.py:7` | `typing.List`, `Dict`, `Optional`, `Tuple`을 쓴다. | `SYSTEM_DESIGN.md` 1절 | 고침: `8b9f720`, `f3f650e`. 증거: `ruff UP006`, `ruff UP035`, `ruff UP045`, `ruff TID251` | 초기 | 닫힘 |
| R-021 | 낮음 | `macwinua/`, `tests/`, `examples/` | 주석과 docstring이 영어다. | `AGENTS.md`의 출력 언어 규칙 | 고침: `05a7db4`, `893b3fb`, `f3f650e`, `044440a`, `b66c7de`. 증거: `test_r021_comments_and_docstrings_are_korean` | 초기 | 닫힘 |
| R-022 | 높음 | `macwinua/core.py:121-132` | `/versions` 맨 위 메이저를 최신으로 잡아, 극소수에게만 나가는 조기 stable 메이저를 낸다. | Version History API 응답(아래 「Version History API」 절) 가장 큰 `fractionGroup`만 쓰는 가정과 `pinnable` 판단의 근거는 그 절의 「판정 순서와 손계산」에 있다. | 고침: `ee53374`. 증거: `test_r022_generator_ignores_early_stable_major`, `test_r022_dominant_major_ignores_early_stable` | 초기 | 닫힘 |
| R-023 | 높음 | `macwinua/core.py:115-137`, `macwinua/core.py:161-171` | `URLError`, `HTTPError`, `TimeoutError`, `JSONDecodeError`만 잡는다. 읽는 중의 `ConnectionResetError`, `http.client.IncompleteRead`, `UnicodeDecodeError`, JSON이 객체가 아닐 때의 `AttributeError`는 `get_headers`까지 샌다. | 코드 읽기 | 고침: `3e400d0`, `cfc5274`. 증거: `test_r023_r028_generator_never_raises_or_logs_above_debug_on_bad_api` | 초기 | 닫힘 |
| R-024 | 중간 | `macwinua/core.py:56-61` | 캐시의 `timestamp`가 숫자가 아니면 `TypeError`가 샌다. | 코드 읽기 | 고침: `6f229e1`. 증거: `test_r024_r025_r026_generator_ignores_bad_cache_file` | 초기 | 닫힘 |
| R-025 | 낮음 | `macwinua/core.py:56-58` | 시각이 미래인 캐시가 영원히 유효하다. | 코드 읽기 | 고침: `6f229e1`. 증거: `test_r024_r025_r026_generator_ignores_bad_cache_file` | 초기 | 닫힘 |
| R-026 | 낮음 | `macwinua/core.py:70-73`, `macwinua/ua.py:43-47` | 캐시 원소의 타입을 검사하지 않아 정수가 들어오면 버전 비교가 어긋난다. | 코드 읽기 | 고침: `6f229e1`. 증거: `test_r024_r025_r026_generator_ignores_bad_cache_file` | 초기 | 닫힘 |
| R-027 | 중간 | `macwinua/core.py:215`, `macwinua/core.py:238-246` | 네트워크를 기다리는 동안 클래스 공유 락을 잡아 모든 인스턴스가 막힌다. | 코드 읽기 | 고침: `5bbe9ea`. 증거: `test_r011_r027_instances_do_not_block_each_other` | 초기 | 닫힘 |
| R-028 | 낮음 | `macwinua/core.py:60`, `macwinua/core.py:159`, `macwinua/core.py:167`, `macwinua/core.py:170` | WARNING과 ERROR 로그가 처리기 없는 환경에서 stderr로 나간다. | 코드 읽기 | 고침: `3e400d0`, `01c32c9`. 증거: `test_r023_r028_generator_never_raises_or_logs_above_debug_on_bad_api` | 초기 | 닫힘 |
| R-029 | 중간 | `macwinua/ua.py:124-126` | `extra_headers` 병합이 대소문자를 가려 같은 헤더가 두 번 들어간다. | 코드 읽기 | 고침: `81befdb`. 증거: `test_r029_generator_extra_headers_replace_case_insensitively` | 초기 | 닫힘 |
| R-030 | 낮음 | `README.md:106`, `README.md:381`, `README.md:400` | README가 「singleton DataManager」를 쓴다고 하지만 인스턴스마다 새로 만든다(`macwinua/ua.py:25`). 벤치마크 수치도 근거가 없다. | 코드 읽기 | 고침: `b147d25`. 증거: `README.md` | 초기 | 닫힘 |
| R-031 | 낮음 | `macwinua/py.typed`(없음) | `py.typed`가 없어 사용자의 타입 검사기가 타입을 쓰지 못한다. | <https://peps.python.org/pep-0561/> | 고침: `7cd48c7`. 증거: `test_r031_package_has_py_typed_marker` | 초기 | 닫힘 |
| R-032 | 중간 | 설계 가정(대체값 계산) | 메이저가 4주마다 오른다고 가정했다. 2026-09의 Chrome 153부터 2주 주기이고 연말에는 간격이 늘어난다. | <https://developer.chrome.com/blog/chrome-two-week-release>, <https://chromiumdash.appspot.com/schedule> | 고침: `4091826`. 증거: `test_r001_r032_generator_default_major_follows_schedule` | 초기 | 닫힘 |
| R-033 | 중간 | `tests/test_ua.py:17-31` | 시험의 가짜 자료가 실제 출력과 모양이 달라 헤더 값 회귀를 잡지 못한다. | 코드 읽기 | 고침: `c5bfe31`, `893b3fb`. 증거: `test_r004_r033_generator_headers_match_chrome_capture` | 초기 | 닫힘 |
| R-034 | 낮음 | `macwinua/ua.py:113-114` | 맞는 `sec-ch-ua`가 없으면 빈 문자열 헤더를 낸다. | 코드 읽기 | 고침: `c5bfe31`, `81befdb`, `b38c957`. 증거: `test_r034_generator_never_emits_empty_header` | 초기 | 닫힘 |
| R-035 | 중간 | `.github/workflows/publish.yaml:3-5`, `.github/workflows/publish.yaml:13-16`, `.github/workflows/publish.yaml:25`, `.github/workflows/publish.yaml:29-31` | 장기 토큰으로 배포하고, `setup-python@v4`와 없어진 `--no-dev`를 쓰며, 빌드와 배포 작업이 나뉘어 있지 않다. | 코드 읽기, <https://docs.astral.sh/uv/guides/package/> | 고침: `da3444b`, `77c4749`, `3ad5e0e`. 증거: `test_r035_publish_jobs_are_hardened` | 초기 | 닫힘 |
| R-036 | 낮음 | `README.md:28-36`, `README.md:307-375` | README가 Poetry 설치와 개발 절차, Python 3.10 요구, pre-commit을 안내한다. | 코드 읽기 | 고침: `b147d25`. 증거: `test_docs_state_required_facts[uv-dev-commands]` | 초기 | 닫힘 |
| R-037 | 낮음 | `macwinua/_adapters.py:132`, `tools/update_release_data.py:92`(커밋 `b66c7de` 기준) | API나 Dash가 HTTP 오류나 리다이렉트로 답할 때 올라온 `HTTPError`의 응답을 닫지 않는다. Python 3.14부터 그 객체가 수집될 때 `ResourceWarning`이 나서, 경고를 오류로 바꾸는 시험이 3.14에서 실패했다. | 아래 「검증」 절의 다섯 버전 실행. `HTTPError`는 받은 응답을 쥔 `tempfile._TemporaryFileWrapper`이고, Python 3.14의 `tempfile`은 닫지 않은 채 수집되는 이 래퍼에 경고를 낸다(3.13까지는 내지 않음). | 고침: `d90bdd1`, `eb20f4f`. 증거: `test_r037_generator_closes_api_error_response`, `test_r037_fetch_closes_http_error_response_before_raising`, `test_r037_load_payload_closes_dash_error_response_before_raising` | 초기 | 닫힘 |
| R-038 | 낮음 | `macwinua/_adapters.py:131-134`(커밋 `88e27bd`가 바꾼 곳) | 커밋 `88e27bd`를 `structural:`로 적었지만 동작이 바뀌었다. API 요청을 `urllib.request.urlopen` 대신 부를 때마다 만든 opener로 보내서, `urllib.request.install_opener`로 깐 opener를 쓰지 않게 됐고 프록시 환경 변수를 읽는 때가 프로세스의 첫 요청에서 요청마다로 바뀌었다. | 커밋 `88e27bd`의 변경, 아래 「규칙 해석」의 커밋 분류 기준 | 안 고침: 이력은 다시 쓰지 않는다. 분류 예외를 아래 「규칙 해석」에 적었고, 사용자에게 알릴 호환 깨짐은 R-039에서 변경 기록에 적었다. | 1 | 닫힘 |
| R-039 | 낮음 | `CHANGELOG.md:9-26` | 변경 기록 「호환 깨짐」에 `urllib.request.install_opener`로 깐 opener를 1.0이 쓰지 않는다는 줄이 없다. 0.5는 `urllib.request.urlopen`으로 물어 그 opener를 거쳤다. | 코드 읽기(`macwinua/_adapters.py`의 `_fetch_page`, 기준 커밋 `3762618`의 `macwinua/core.py:115`) | 고침: `596cbc0`. 증거: `test_docs_state_required_facts[changelog-installed-opener-not-used]` | 1 | 닫힘 |
| R-040 | 낮음 | `README.md:200`, `CHANGELOG.md:46` | Windows에서 캐시 디렉터리의 0700이 Python 3.12.4 이상에서만 걸린다고 적었다. 같은 수정이 든 3.11.10 이상의 3.11에서도 걸린다. | Python 3.12.4와 3.11.10 변경 기록의 gh-118486 항목(<https://docs.python.org/release/3.12.4/whatsnew/changelog.html>, <https://docs.python.org/release/3.11.10/whatsnew/changelog.html>). Windows의 `os.mkdir`이 `mode=0o700`을 받아 새 디렉터리를 현재 사용자에게만 열게 한 수정이고 CVE-2024-4030을 고쳤다. | 고침: `5d277c9`. 증거: `test_docs_state_required_facts[windows-0700-python-README.md]`, `test_docs_state_required_facts[windows-0700-python-CHANGELOG.md]` | 1 | 닫힘 |
| R-041 | 낮음 | `tools/update_release_data.py:36-45` | 일정 도구가 모양이 틀린 Dash 자료(최상위가 목록, `mstones` 없음, 항목에 `stable_date`가 없거나 null)를 받으면 `KeyError`나 `TypeError`의 traceback을 내고 끝난다. 한국어 안내와 종료 코드 1을 내는 except 절이 이 오류를 잡지 않는다. | 코드 읽기, `--from-file`로 그런 자료를 준 실행 | 고침: `669c7ce`. 증거: `test_main_refuses_malformed_dash_payload`, `test_extract_schedule_rejects_malformed_payload` | 1 | 닫힘 |
| R-042 | 중간 | `tests/test_generator.py:176-197`, `README.md:271` | 릴리스 절차가 Chrome 헤더를 다시 받으라고 하지만 헤더 대조 시험은 158 캡처 파일 두 개와 날짜 2026-11-29에 묶여 있어, 새로 받은 캡처를 견주지 않는다. HTTP/2 캡처를 받는 법도 절차에 없다. | 코드 읽기. 날짜와 메이저가 맞지 않는 캡처를 `tests/data/`에 넣어도 고치기 전의 시험은 통과했다. | 고침: `ce28b2d`. 증거: `test_r004_r033_generator_headers_match_chrome_capture`, `test_docs_state_required_facts[release-h2-capture-command]` | 1 | 닫힘 |
| R-043 | 중간 | `README.md:186`, `README.md:199-200` | README 예시가 남이 먼저 만들 수 있는 `/var/tmp` 아래를 캐시 위치로 보인다. 라이브러리는 이미 있는 디렉터리의 소유자와 권한을 보지 않으므로, 남이 만든 디렉터리의 캐시 파일을 읽게 될 수 있다. | `macwinua/_adapters.py:240`의 `mkdir(mode=0o700, parents=True, exist_ok=True)`는 이미 있는 디렉터리를 그대로 쓴다. `/var/tmp`는 누구나 하위 디렉터리를 만들 수 있다. | 고침: `1966d16`. 증거: `test_docs_state_required_facts[cache-dir-owned-by-user]` | 1 | 닫힘 |
| R-044 | 낮음 | `tests/test_docs.py:235-240` | 문서 사실 시험의 `uv-dev-commands` 행이 README의 uv 버전을 글자 `0.13.10`으로 박아 두어 워크플로 값과 견주지 않는다. 워크플로의 uv를 올려도 README와 변경 기록이 옛 값을 적은 채 통과한다. | 코드 읽기 | 고침: `56c5eb1`. 증거: `test_docs_state_ci_uv_version_pinned_in_workflows` | 1 | 닫힘 |
| R-045 | 낮음 | `macwinua/_generator.py:60-65` | `HeaderGenerator.user_agent`의 docstring에 받는 버전 범위와 `UAError`를 내는 조건이 없다. `get_headers`의 docstring은 적는다. | 코드 읽기 | 고침: `1813f34`. 증거: `macwinua/_generator.py:60-68` | 1 | 닫힘 |
| R-046 | 낮음 | `README.md:30`, `README.md:244`, `CHANGELOG.md:11` | README와 변경 기록이 `__version__`을 공개 이름에 넣어 넷으로 적었다. 패키지의 공개 이름은 `ua`, `HeaderGenerator`, `UAError` 셋이다. | `macwinua/__init__.py:7`의 `__all__`, `test_public_surface_matches_1_0_minimum` | 고침: `bd3c1ac`. 증거: `test_docs_state_required_facts[public-names-README.md]`, `test_docs_state_required_facts[public-names-CHANGELOG.md]` | 1 | 닫힘 |
| R-047 | 중간 | `README.md:26`, `CHANGELOG.md:27` | README와 변경 기록이 uv, Poetry 같은 lock 도구로 3.10과 3.11 이상을 함께 지원하는 프로젝트는 1.0을 고를 수 없어 0.5.250826에 조용히 머문다고 적었다. uv는 Python 버전으로 해를 갈라 한 lock 안에서 3.10에는 0.5.250826을, 3.11 이상에는 1.0을 잠그므로, 같은 lock으로 깔아도 인터프리터마다 API가 다른 패키지가 깔린다. `macwinua<1`로 고정하라는 권고의 이유도 틀렸다. | uv 0.13.8로 `requires-python = ">=3.10"`인 빈 프로젝트를 가짜 wheel 둘(`Requires-Python`이 `>=3.10,<4.0`인 0.5.250826과 `>=3.11`인 1.0.0)로 `uv lock --offline --no-index --find-links <폴더>`했다. lock 파일에 `resolution-markers`가 둘 생기고 3.10 쪽에 0.5.250826, 3.11 이상 쪽에 1.0.0이 잠겼다. `macwinua<1`을 주면 0.5.250826 하나다. Poetry 1.8은 0.5.250826 하나를 잠근다. Poetry 2.x는 확인하지 못해 문서에 적지 않았다. | 고침: `6f3962c`. 증거: `test_docs_state_required_facts[mixed-python-lock]`, `CHANGELOG.md:27` | 2 | 닫힘 |
| R-048 | 낮음 | `README.md:52-54`, `README.md:63` | README 「버전」 예시가 한 번 구한 오늘의 메이저 `current`로 뒤에 `version=current - 2`를 불러, 두 호출 사이에 오늘의 메이저가 바뀌면 잡지 않은 `UAError`로 멈춘다. 메이저는 UTC 날짜가 바뀔 때와 늦게 끝난 온라인 조회가 값을 바꿀 때 바뀐다. README는 이 경우를 적지 않았다. | 예시를 첫 호출의 날짜가 2026-12-13(오늘의 메이저 158)이고 그 뒤가 2026-12-14(159)인 시계로 돌리면 `version=156`에서 `UAError`가 났다. | 고침: `25c422c`. 증거: `README.md:59-63`, `README.md:73`, `test_documented_code_runs_offline_without_io[README.md]`, `test_r048_readme_example_survives_major_change_between_calls` | 2 | 닫힘 |
| R-049 | 낮음 | `CHANGELOG.md:26`, `macwinua/_adapters.py:69-77` | 변경 기록이 `__version__`은 설치 정보가 없으면(소스 트리를 경로에 넣어 쓰는 경우) `"0+unknown"`이라고 적었다. `package_version`은 import한 소스의 정보가 아니라 경로에서 처음 찾은 `macwinua` 배포 정보를 읽으므로, 다른 버전이 깔린 환경에서 소스 트리를 경로에 넣어 쓰면 깔린 그 버전이 나온다. `0+unknown`은 배포 정보를 찾지 못할 때만이다. | 코드 읽기(`importlib.metadata.version("macwinua")`). 소스 트리만 경로에 두면 `0+unknown`이었고, 그 뒤에 0.5.250826의 배포 정보만 둔 디렉터리를 더하면 `0.5.250826`이었다. | 고침: `7074975`, `1953c00`. 증거: `CHANGELOG.md:26`, `README.md:35` | 2 | 닫힘 |
| R-050 | 낮음 | `CHANGELOG.md:44`, `macwinua/_generator.py:84` | 변경 기록이 인자 검사는 API에 묻기 전에 한다고 적었다. 플랫폼, 버전의 타입, 추가 헤더는 묻기 전에 보지만 버전의 범위는 오늘의 메이저를 구한 뒤에 본다. README는 바르게 적었다. `get_headers`의 docstring도 「이런 인자 검사는 오늘의 메이저를 API에 묻기 전에 한다」로 같게 틀렸다. | `macwinua/_generator.py:98-106`의 `_requested_major`는 범위를 `_current_major` 뒤에 본다. | 고침: `4df7994`, `1953c00`. 증거: `CHANGELOG.md:45`, `macwinua/_generator.py:84` | 2 | 닫힘 |
| R-051 | 낮음 | `tools/update_release_data.py:113`, `tools/update_release_data.py:129` | 일정 도구가 깊게 겹친 JSON인 Dash 자료를 받으면 JSON 해석기가 낸 `RecursionError`를 잡지 않아 traceback을 내고 끝난다. API 쪽 except 절(`tools/update_release_data.py:141`)은 이 오류를 잡는다. | `[`를 10만 번 겹친 파일을 `--from-file`로 준 실행 | 고침: `80f3007`. 증거: `test_main_refuses_deeply_nested_dash_payload` | 2 | 닫힘 |
| R-052 | 낮음 | `tests/test_workflows.py:24`, `tests/test_architecture.py:123-132` | 워크플로 검사가 확장자 `.yaml`인 파일만 읽어, `.yml` 워크플로가 허락하지 않은 액션을 써도 통과한다. 문장부호 검사가 워크플로와 `pyproject.toml`의 주석, 결함 대장을 보지 않는다. 지금 이 파일들에 위반은 없다. | GitHub Actions는 확장자 `.yml`과 `.yaml`을 모두 워크플로로 읽는다(<https://docs.github.com/en/actions/using-workflows/workflow-syntax-for-github-actions>). `actions/cache@v4`를 쓰는 `extra.yml`을 잠깐 넣어도 고치기 전의 검사는 통과했다. | 고침: `58393f5`. 증거: `test_workflows_use_only_checkout_and_setup_uv_pinned_by_sha`, `test_prose_has_no_forbidden_punctuation[workflow-comments]`, `test_prose_has_no_forbidden_punctuation[pyproject.toml-comments]`, `test_prose_has_no_forbidden_punctuation[docs/review-1.0.0.md]` | 2 | 닫힘 |
| R-053 | 낮음 | `tests/test_docs.py:232-403` | 문서 사실 시험 `test_docs_state_required_facts`의 37행 가운데 23행이, 결함 대장의 회귀 증거도 아니고 지원 정책, 개발과 릴리스 명령, 0.5 계열의 지위처럼 꼭 알려야 하는 사실도 아닌 문장 조각을 정규식으로 고정했다. 내용이 틀려도 문구가 맞으면 통과하고, 같은 뜻으로 고쳐 쓰면 실패한다. | 코드 읽기. 남긴 14행은 꼭 알려야 하는 사실을 보는 6행(R-018과 R-036의 증거가 이 안에 있다)과, 대장의 「증거:」가 쓰는 R-039, R-040, R-042, R-043, R-046, R-047의 행 8개다. | 고침: `c89d971`. 증거: `tests/test_docs.py:291-378` | 2 | 닫힘 |
| R-054 | 낮음 | `tests/test_repo_hygiene.py:40` | 위생 시험이 `.git`이 없어 건너뛰는 이유를 sdist에서 돌릴 때라고 적었다. sdist에는 `tests/`가 없어 그런 경우가 없다. `.git` 없이 시험이 도는 것은 GitHub 소스 묶음 같은 사본이다. | `tools/check_dist.py`의 sdist 기대 목록, 아래 「배포물」 절의 sdist 파일 | 고침: `a1ad93d`. 증거: `tests/test_repo_hygiene.py:40` | 2 | 닫힘 |
| R-055 | 낮음 | `README.md:271`, `pyproject.toml:78`, `docs/review-1.0.0.md:334` | README 개발 절과 `live` 표식 설명, 대장 「검증」 절이 `-m live` 시험이 Chromium Dash를 부른다고 적었다. `live` 시험 셋 가운데 둘은 Version History API만 부르고, 하나는 `live` 시험에 보호막이 걸리지 않는지만 보며 네트워크를 쓰지 않는다. | 코드 읽기(`tests/test_adapters.py:369-392`의 두 시험은 `fetch_serving_releases`만 부르고, `tests/test_test_guards.py:133-139`는 환경 변수와 소켓 함수만 본다) | 고침: `4234174`. 증거: `README.md:271`, `pyproject.toml:78`, `docs/review-1.0.0.md:379` | 3 | 닫힘 |
| R-056 | 낮음 | `examples/basic_usage.py:23-24`, `tests/io_probe.py:21-28` | 예시와 io 탐침의 `exercise`가 한 번 구한 오늘의 메이저 `current`로 뒤에 `version=current - 2`를 불러, 두 호출 사이에 오늘의 메이저가 바뀌면 잡지 않은 `UAError`로 멈춘다. R-048은 README 예시만 고쳤다. | 첫 호출의 날짜가 2026-12-13(오늘의 메이저 158)이고 그 뒤가 2026-12-14(159)인 시계로 예시의 `main`과 `exercise`를 돌리면 `version=156`에서 `UAError`가 났다. | 고침: `27ac358`. 증거: `test_r056_example_survives_major_change_between_calls`, `tests/io_probe.py:20-35` | 3 | 닫힘 |
| R-057 | 낮음 | `tests/test_check_dist.py:56` | 배포물 검사 시험의 주석이 sdist의 `pyproject.toml.orig`를 `--no-sources` 때문에 생긴다고 적었다. uv_build는 sdist에 다시 쓴 `pyproject.toml`을 넣으면서 다시 쓰기 전의 원본을 함께 넣고, `--no-sources`와는 상관없다. | `tools/check_dist.py:34`의 설명. 이 프로젝트에는 `[tool.uv.sources]`가 없고, uv 0.13.8에서 `--no-sources` 없이 만든 sdist에도 `pyproject.toml.orig`가 있었다. | 고침: `043112d`. 증거: `tests/test_check_dist.py:56-57` | 3 | 닫힘 |
| R-058 | 낮음 | `tests/test_review_ledger.py:73-78`, `tests/test_review_ledger.py:115-139` | 대장 시험이 닫힌 행의 증거 시험에 그 행 번호가 있는지 보지 않아, 증거 시험의 이름과 docstring, 바로 위 주석에 행 번호가 없는 행이 13개(R-006, R-036, R-039, R-040, R-041, R-042, R-043, R-044, R-046, R-047, R-048, R-051, R-052) 있었다. 시험 이름을 `tests/` 아래 모든 파일에서 모아, 수집되지 않는 탐침 파일의 함수도 증거로 받았다. | 고친 검사를 번호를 붙이기 전의 시험 파일에 돌리면 13행, 증거 20개에서 실패했다. `tests/guard_probe.py`의 `test_probe_swallows_guard_violation_in_thread`를 증거로 잠깐 적으면 고치기 전의 검사는 통과했다. | 고침: `b224909`. 증거: `test_closed_rows_cite_existing_regression_evidence` | 3 | 닫힘 |
| R-059 | 낮음 | `docs/review-1.0.0.md:274`, `docs/review-1.0.0.md:286` | 문서만 고치고 저장소의 시험을 바꾸지 않은 커밋 `25c422c`, `7074975`, `4df7994`는 「규칙 해석」의 커밋 분류 기준으로는 `structural:`인데 `behavioral:`로 남았고, 대장이 이를 기준의 예외라고 밝히지 않았다. | 아래 「규칙 해석」의 커밋 분류 기준(실패하는 시험을 먼저 본 TDD 단위가 아니면서 문서만 고치면 `structural:`) | 안 고침: 이력은 다시 쓰지 않는다. 세 커밋이 분류 예외라는 것을 아래 「규칙 해석」에 적었다. | 3 | 닫힘 |
| R-060 | 낮음 | `tests/test_docs.py:155-156`, `tests/test_docs.py:175-176` | 메이저 변경 시험 `test_r056_example_survives_major_change_between_calls`와 `test_r048_readme_example_survives_major_change_between_calls`가 패키지 내장 일정에 158과 159가 있다고 전제했다. 일정을 새로 받아 지난 마일스톤이 빠지면(169의 stable 날짜 2027-05-11 뒤) 두 시험이 전제 확인에서 실패해 릴리스 절차가 막힌다. | 사본의 내장 일정을 160부터 2주 간격 50개로 바꾸면 두 시험이 실패했다. 2026-12-13과 2026-12-14의 메이저가 둘 다 159였다. | 고침: `8525e43`. 증거: `test_r056_example_survives_major_change_between_calls`, `test_r048_readme_example_survives_major_change_between_calls` | 4 | 닫힘 |
| R-061 | 낮음 | `macwinua/_adapters.py:237`, `macwinua/_adapters.py:249` | 캐시 디렉터리 경로에 NUL이나 외톨이 대리 글자가 있으면, 캐시 쓰기(`_write_cache`)가 디렉터리를 만들 때 난 `ValueError`나 `UnicodeEncodeError`가 `except OSError`를 빠져나간다. 조회 스레드의 포괄 except가 이를 받아 API에서 얻은 메이저를 버리고 10분 동안 조회를 억제한다. docstring의 「예외 없이 까닭을 DEBUG 로그로 남긴다」와 다르다. 캐시 읽기는 같은 오류를 이미 잡았다. | 가짜 API가 158을 주는 동안 `cache_dir`에 NUL이 든 온라인 생성기가 일정 추정 157을 냈고 억제가 걸렸다. 외톨이 대리 글자(`\ud800`)가 든 경로도 같았다. Python은 NUL이 든 경로에 `ValueError`를, 파일 시스템 인코딩으로 바꿀 수 없는 글자에 `UnicodeEncodeError`를 낸다. | 고침: `b2d3397`. 증거: `test_r061_generator_keeps_api_major_when_cache_path_is_unusable`, `test_r061_write_cache_does_not_raise_for_unusable_path` | 4 | 닫힘 |
| R-062 | 낮음 | `pyproject.toml:69` | mypy 설정의 `files`에 `examples`가 없다. 지금의 예시 `examples/basic_usage.py`는 `tests/test_docs.py`가 import해서 그 import를 따라 검사되지만, 시험이 import하지 않는 예시 파일은 mypy strict를 거치지 않는다. | 사본에 시험이 import하지 않는 예시 파일을 타입 오류와 함께 넣어도 `uv run mypy`가 통과했다(소스 35개). | 고침: `54d01fb`. 증거: `pyproject.toml:69-72` | 4 | 닫힘 |
| R-063 | 낮음 | `tools/smoke_installed.py:34`, `tools/smoke_installed.py:46`, `.github/workflows/ci.yaml:98`, `.github/workflows/publish.yaml:77` | 설치본 스모크 도구의 docstring과 두 워크플로의 주석은 도구가 버전을 확인하고 어긋나면 1로 끝난다고 적었지만, 도구는 버전을 찍기만 했다. 배포 정보 없이 적재된 패키지가 내는 대체 버전 `0+unknown`을 찍고도 0으로 끝났다. 설치본에는 늘 배포 정보가 있어야 한다. | wheel을 새 가상 환경에 깔고 그 배포 정보(`dist-info`)를 지운 뒤 도구를 돌리면 「버전: 0+unknown」을 찍고 0으로 끝났다. | 고침: `9b6b477`. 증거: `test_r063_smoke_fails_when_package_has_no_distribution_info` | 5 | 닫힘 |
| R-064 | 낮음 | `tests/_io_audit.py:16-28` | 감사 훅이 지켜보는 사건에 `os.chmod`, `os.utime`, `os.truncate`, `os.symlink`, `os.link`, `os.rmdir`이 없어, 네트워크와 파일 쓰기가 없어야 하는 시험(`test_io_probe_makes_no_network_write_or_stderr`, `test_documented_code_runs_offline_without_io`)이 파일의 권한, 시각, 길이를 바꾸거나 링크를 만들거나 디렉터리를 지우는 회귀를 놓친다. 지금 패키지에 그런 동작은 없다. | 감사 훅을 건 프로세스에서 여섯 동작을 부르면 훅이 하나도 적지 않았고 동작이 그대로 일어났다. 사본의 `HeaderGenerator.user_agent`에 여섯 동작을 하나씩 넣어도 고치기 전의 두 시험은 통과했다. | 고침: `cdb5819`. 증거: `test_r064_io_audit_records_and_blocks_file_change` | 5 | 닫힘 |
| R-065 | 낮음 | `README.md:145` | README 「HTTP 클라이언트에 넘길 때」의 「requests와 httpx는 br, zstd를 풀 패키지가 없으면 응답을 풀지 못하므로 `Accept-Encoding`을 `gzip, deflate`로 덮어쓴다」는 클라이언트가 스스로 헤더를 덮어쓴다고 읽힌다. 덮어쓰는 것은 그 클라이언트로 보내는 사용자가 할 일이다. | 문장 읽기. 같은 안내를 적은 `CHANGELOG.md:33`은 requests와 httpx를 쓰는 사용자가 `gzip, deflate`로 덮어쓰거나 디코더를 설치한다고, 사용자가 할 일로 적었다. | 고침: `b27b32a`. 증거: `test_docs_state_required_facts[accept-encoding-override-by-user]` | 5 | 닫힘 |
| R-066 | 낮음 | `macwinua/_adapters.py:290`, `macwinua/_chrome.py:212-218`, `macwinua/_generator.py:56`, `tests/test_chrome.py:318-343` | 온라인 조회 `LiveMajorSource.current_major`가 날짜를 받지만 쓰지 않는다. `pick_major`와 생성기의 타입은 이 조회를 날짜를 받는 함수로 적었고 `pick_major`는 오늘 날짜를 넘겼다. 시험은 오늘 날짜로 물었는지를 고정했다. | 코드 읽기. `current_major`의 docstring이 날짜는 쓰지 않는다고 적었고 본문도 `today`를 읽지 않는다. | 고침: `2b87f4c`. 증거: `test_pick_major_uses_first_available_source` | 전체 검토 | 닫힘 |
| R-067 | 낮음 | `macwinua/_generator.py:38` | `HeaderGenerator` 생성자의 docstring이 `cache_dir`를 주지 않으면 사용자 캐시 디렉터리 아래 `macwinua`를 쓴다고만 적었다. Windows에서는 `macwinua/Cache`다. | `macwinua/_adapters.py:101`의 `default_cache_dir`, `README.md:205` | 고침: `d30b726`. 증거: `macwinua/_generator.py:38` | 전체 검토 | 닫힘 |
| R-068 | 낮음 | `.github/workflows/ci.yaml:21-24`, `.github/workflows/ci.yaml:54-57`, `.github/workflows/ci.yaml:87-90` | CI의 setup-uv 단계 셋에 `checksum`이 없다. 이 setup-uv(v10.4.0)가 아는 체크섬 목록에는 uv 0.13.9까지만 있어서, CI는 uv 0.13.10을 체크섬 확인 없이 받는다. 배포 워크플로의 setup-uv 단계 셋은 같은 uv의 SHA-256을 적고 강제한다. | setup-uv v10.4.0의 체크섬 목록(<https://github.com/astral-sh/setup-uv/blob/1db35dd8eee11c5894872e0b383ae6c406cf738d/src/download/checksum/known-checksums.ts>), `.github/workflows/publish.yaml:52-59` | 고침: `7ce4083`. 증거: `test_r035_publish_jobs_are_hardened[uv-checksum-required]` | 전체 검토 | 닫힘 |
| R-069 | 낮음 | `README.md:275`(「릴리스 절차」 앞, 없음) | README가 배포 워크플로를 처음 쓰기 전에 워크플로 밖에서 해 둘 일을 적지 않았다. PyPI와 TestPyPI의 Trusted Publisher 등록, environment `pypi`와 `testpypi`의 보호 규칙, 라벨 `testpypi-publish`, 옛 비밀 `PYPI_TOKEN`의 삭제와 토큰 폐기, 정식 1.0.0의 분류자 변경이 없고, 손으로 실행하려면 워크플로가 기본 브랜치에 있어야 한다는 것도 없다. | `.github/workflows/publish.yaml`의 `environment`, `--trusted-publishing always`, `testpypi-publish` 라벨 조건. 옛 워크플로는 저장소 비밀 `PYPI_TOKEN`을 썼다(기준 커밋 `3762618`의 `.github/workflows/publish.yaml:29`). <https://docs.pypi.org/trusted-publishers/>, <https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-workflow-runs/manually-running-a-workflow> | 고침: `f6bd5cb`. 증거: `README.md:275-285` | 전체 검토 | 닫힘 |
| R-070 | 중간 | `CHANGELOG.md:9-27`, `README.md:251` | 변경 기록 「호환 깨짐」에 `get_headers`가 `Accept-Encoding`으로 br과 zstd까지 알리게 된 것이 없다. 0.5는 이 헤더를 내지 않아 HTTP 클라이언트의 기본값이 나갔다. 1.0의 헤더를 requests나 httpx에 디코더 없이 넘기면 br이나 zstd로 압축된 응답 바이트를 풀지 않은 채 받는다. README 대응표 「헤더 7개」 행도 이 대응을 적지 않았다. | `macwinua/_chrome.py:81`, R-004(0.5의 헤더에 `Accept-Encoding`이 없음). urllib3 2.8.0의 `BaseHTTPResponse.CONTENT_DECODERS`는 `brotli`와 zstd 모듈이 없으면 br과 zstd를 넣지 않고, httpx 0.28.1의 `Response._get_content_decoder`는 모르는 `Content-Encoding`을 건너뛰어 본문을 그대로 낸다(uv 캐시에 있던 두 패키지의 소스 읽기). | 고침: `f6bd5cb`. 증거: `test_docs_state_required_facts[changelog-accept-encoding-breaking]`, `README.md:251` | 전체 검토 | 닫힘 |
| R-071 | 낮음 | `README.md:243`, `CHANGELOG.md:15` | README 대응표와 변경 기록의 `data_manager` 행이 대체가 없다고만 적었다. 0.5에서 `DataManager(cache_path=...)`로 캐시 위치만 옮긴 사용자가 1.0의 `cache_dir`에 무엇을 줄지 없다. `cache_dir`는 디렉터리를 받으므로 그 파일의 경로를 그대로 주면 파일 캐시가 꺼진다. | 기준 커밋 `3762618`의 `macwinua/core.py:217-224`(`DataManager`는 캐시 파일 경로를 받음), `macwinua/_adapters.py:337`. 이미 있는 파일의 경로를 캐시 디렉터리로 주면 `_write_cache`는 디렉터리를 만들지 못해 쓰지 않았고 `_read_cache`는 `None`이었다. | 고침: `f6bd5cb`. 증거: `README.md:243`, `CHANGELOG.md:15` | 전체 검토 | 닫힘 |
| R-072 | 낮음 | `README.md:147` | README가 zstd를 requests(urllib3)로 푸는 안내를 urllib3 2.6.2부터의 동작이라고 적었다. 그 안내는 2.6.0부터 맞다. | urllib3 변경 기록(<https://github.com/urllib3/urllib3/blob/main/CHANGES.rst>)의 2.6.0 항목에서 `zstd` extra가 `backports.zstd`로 바뀌었고, 표준 라이브러리 `compression.zstd`로 푸는 것은 2.5.0부터다. | 고침: `f6bd5cb`. 증거: `README.md:147` | 전체 검토 | 닫힘 |
| R-073 | 낮음 | `README.md:243`, `CHANGELOG.md:15` | 0.5의 캐시 파일 경로를 `cache_dir`로 주면 파일 캐시가 꺼진다는 안내가, 옛 캐시 파일이 그 경로에 남아 있을 때만 맞았다. 그 경로에 아무것도 없으면 그 자리에 디렉터리를 만들고 캐시가 그대로 쓰인다. | 직접 재현(빈 경로는 0700 디렉터리와 `chrome-stable-major.json`이 생기고, 옛 파일이 있으면 `FileExistsError`가 DEBUG 로그로만 남고 캐시가 꺼짐) | 고침: `a2b8cb9`. 증거: `README.md:243`, `CHANGELOG.md:15` | 변경분 확인 1 | 닫힘 |
| R-074 | 낮음 | `README.md:283` | README 「처음 한 번」 절의 다섯째 항목(정식 판에서 개발 단계 분류자를 올림)이 「워크플로 파일로는 할 수 없는 저장소 설정」이라는 절 첫머리와 맞지 않았다. | 절 첫머리 문장. 이 항목은 「릴리스 절차」 셋째 단계로 옮겼다. | 고침: `a2b8cb9`. 증거: `README.md:295` | 변경분 확인 1 | 닫힘 |
| R-075 | 낮음 | 커밋 `05b0a1d` | `structural:`로 적었지만 캡처 도구 기록 서버의 `poll_interval`을 0.5초에서 0.01초로 바꿔 `shutdown()`이 기다리는 시간이 달라졌다(기록 결과는 같음). | 표준 라이브러리 `socketserver`의 `serve_forever`와 `shutdown` | 안 고침: 이력은 다시 쓰지 않는다. 아래 「규칙 해석」에 적었다. | 변경분 확인 1 | 닫힘 |
| R-076 | 낮음 | 커밋 `f6bd5cb` | 커밋 제목의 두 주제(처음 배포 준비, 빠진 호환 깨짐)와 상관없는 urllib3 시작 판 고침(R-072)이 같은 커밋에 들어갔다. | AGENTS.md의 커밋 조건(한 논리 단위) | 안 고침: 이력은 다시 쓰지 않는다. 아래 「규칙 해석」에 적었다. | 변경분 확인 1 | 닫힘 |
| R-077 | 낮음 | `macwinua/_adapters.py:311-313` | 조회 스레드가 데몬이라 답하지 않는 API 앞에서도 프로세스가 끝난다는 것을 지키는 시험이 없었다. `daemon=True`를 `False`로 바꿔도 모든 시험이 통과했다. | 사본에서 `daemon=False`로 바꿔 전체 시험을 돌림 | 고침: `0760738`. 증거: `test_generator_does_not_keep_process_alive_for_hung_api` | 리팩터링 점검 | 닫힘 |
| R-078 | 중간 | `macwinua/_adapters.py:285`, `macwinua/_adapters.py:318`, `macwinua/_adapters.py:388` | 조회 락이 같은 스레드가 다시 쥐는 것을 허용하지 않고, 조회 스레드를 띄우지 못한 까닭을 락 안에서 로그로 남겼다. 락 안에 있는 스레드에서 시그널 처리기가 같은 생성기를 부르거나, DEBUG 로그 처리기가 같은 `ua`를 같은 스레드에서 부르거나 다른 스레드에 부르게 하고 기다리면 영원히 멈췄다. | 새 프로세스 재현: 시그널은 10번 중 10번, 로그 처리기는 매번 멈춤 | 고침: `65c6a03`, `24d40d1`. 증거: `test_generator_does_not_deadlock_when_log_handler_calls_again`, `test_generator_does_not_deadlock_when_signal_handler_calls_again` | 리팩터링 점검 | 닫힘 |
| R-079 | 중간 | `macwinua/_adapters.py:324-327`, `macwinua/_adapters.py:353` | 실패 억제는 조회가 실패로 끝나야 걸려서, 끝나지 않는 이름 조회에 묶인 조회가 도는 동안 같은 캐시를 쓰는 새 `HeaderGenerator`는 호출마다 마감 2초를 기다리고 조회 스레드를 하나씩 더 띄웠다. | 재현: 이름 조회를 묶은 채 새 인스턴스로 여섯 번 부르면 호출마다 2.0초, 조회 스레드 6개(Python 3.11, 3.13, 3.14 같음) | 고침: `c96e276`. 증거: `test_generator_new_instances_do_not_fetch_again_while_overdue_fetch_is_running`, `README.md:171` | 리팩터링 점검 | 닫힘 |
| R-080 | 낮음 | `README.md:169` | 온라인 호출이 최대 2초 기다린다는 안내는 있었지만, 코루틴 안에서 부르면 그동안 이벤트 루프가 멈춘다는 것과 피하는 법이 없었다. | 재현: 조회가 느릴 때 코루틴 안의 첫 호출이 이벤트 루프를 2.05초 멈춤 | 고침: `30e380c`. 증거: `README.md:170` | 리팩터링 점검 | 닫힘 |
| R-081 | 중간 | 커밋 `c96e276` | 마감을 넘긴 조회가 도는 중에 fork하면 자식이 그 조회가 건 억제를 물려받았다. 자식에는 그 조회가 없어 성공으로 풀리지 않으므로 최대 10분 동안 일정 추정만 썼다(`7b7a7c0`의 자식은 새로 조회했다). 같은 커밋이 fork 시험 둘에 넣은 억제 지우기가 이것을 가렸다. | 재현: 마감 0으로 게이트에 묶인 조회를 만든 뒤 fork 재설정을 부르면 다음 호출이 새로 조회하지 않고 `None`을 냄 | 고침: `39af182`. 증거: `test_after_fork_hook_resets_fetch_state`, `test_generator_survives_fork_during_fetch` | 변경분 확인 3 | 닫힘 |
| R-082 | 낮음 | 커밋 `c96e276` | 기다리던 호출이 마감으로 깬 뒤 락을 다시 잡기 전에 조회가 성공해 억제를 풀면, 그 뒤 마감 분기가 억제를 다시 걸어 같은 캐시를 쓰는 새 인스턴스가 10분 동안 일정 추정을 썼다. | 재현: 조회가 끝난 다음에 시간 초과를 알리는 완료 표시를 끼우면 성공 뒤의 새 인스턴스가 추정 157을 냄 | 고침: `39af182`. 증거: `test_generator_success_right_after_deadline_leaves_no_suppression` | 변경분 확인 3 | 닫힘 |
| R-083 | 낮음 | 커밋 `65c6a03` | 조회 락이 다시 들어오는 것을 허용한 뒤로, 조회 스레드가 시작하기를 기다리는 사이에 시그널 처리기가 같은 생성기를 부르면 진행 중 표시가 아직 비어 있어 조회를 하나 더 띄웠다. | 재현: 스레드를 띄우는 함수를 바꿔 끼워 그 순간에 다시 부르면 API 요청이 2번 감 | 고침: `39af182`, `739c86d`. 증거: `test_generator_call_again_while_fetch_thread_starts_does_not_wait` | 변경분 확인 3 | 닫힘 |
| R-084 | 낮음 | 커밋 `39af182` | 마감 분기가 그 캐시 열쇠에 억제 항목이 없을 때만 억제를 걸어서, 앞선 실패가 남긴 이미 지난 항목이 있으면 새로 걸지 않았다. 실패 뒤 10분이 지나 다시 띄운 조회가 답하지 않는 API에 묶이면, 그 조회가 도는 동안 같은 캐시를 쓰는 새 인스턴스마다 조회를 또 띄웠다(그 경우 R-079가 다시 생김). | 재현: 시계를 멈추고 다시 물어도 되는 시각이 지금인 억제 항목을 넣은 뒤 마감 0으로 게이트에 묶인 조회를 만들면, 새 인스턴스가 조회를 더 띄워 API 요청이 2번 감 | 고침: `9149aa5`. 증거: `test_generator_overdue_fetch_suppresses_even_with_expired_retry_entry` | 리팩터링 점검 | 닫힘 |
| R-085 | 낮음 | 커밋 `65c6a03`, `39af182` | 조회 스레드를 띄우는 동안 같은 스레드에서 다시 들어온 호출(시그널 처리기)이, 끝날 수 없는 조회를 2초 기다리고 마감 넘김으로 적었다. | 재현: 스레드를 띄우는 함수를 바꿔 끼워 그 순간에 다시 부르면 다시 들어온 호출이 2초를 기다림 | 고침: `739c86d`. 증거: `test_generator_call_again_while_fetch_thread_starts_does_not_wait` | 변경분 확인 4 | 닫힘 |
| R-086 | 낮음 | 커밋 `65c6a03`, `39af182` | 조회 기록을 만드는 동안 다시 들어온 호출이 조회를 하나 더 띄웠다. | 재현: 조회 기록을 만드는 함수를 바꿔 끼워 그 순간에 다시 부르면 API 요청이 2번 감 | 고침: `739c86d`. 증거: `test_generator_call_again_while_fetch_is_prepared_does_not_start_another` | 변경분 확인 4 | 닫힘 |
| R-087 | 낮음 | 커밋 `39af182` | fork 재설정이 나중에 다른 인스턴스의 실패가 덮어쓴 억제까지 지웠다. | 재현: 첫 조회가 건 억제를 다른 출처의 실패가 새로 건 뒤 fork 재설정을 부르면 그 실패 억제가 사라짐 | 고침: `9c3cb5a`. 증거: `test_after_fork_hook_keeps_failure_suppression_set_later_by_another_source` | 변경분 확인 4 | 닫힘 |
| R-088 | 낮음 | 커밋 `739c86d` | 재진입 가려내기가 락 구간 안에서만 셈해, 마감 뒤 둘째 락 구간과 기다리는 동안 다시 들어온 호출이 2초를 기다렸다. | 재현: 조회를 기다리는 사이에 같은 스레드에서 다시 부르면 2초 뒤에야 돌아옴 | 고침: `24d40d1`. 증거: `test_call_again_while_waiting_for_fetch_returns_at_once` | 리팩터링 점검 | 닫힘 |
| R-089 | 낮음 | 커밋 `39af182` | 조회 스레드를 띄우는 도중 `KeyboardInterrupt`가 나면 띄우지 못한 조회가 진행 중으로 남아, 그 인스턴스의 다음 호출들이 마감까지 기다렸다. | 재현: 스레드를 띄우는 함수가 `KeyboardInterrupt`를 내게 바꿔 끼운 뒤 다시 부르면 마감까지 기다림 | 고침: `98b6d3c`. 증거: `test_generator_recovers_after_interrupt_while_fetch_thread_starts` | 변경분 확인 5 | 닫힘 |
| R-090 | 중간 | `macwinua/_adapters.py:300`, `macwinua/_adapters.py:325` | Python 3.14에서는 `with`가 락을 얻은 바로 뒤, 구간에 들어가기 전에 시그널 처리기가 예외(`KeyboardInterrupt` 따위)를 내면 `__exit__`을 부르지 않는다(CPython gh-148874, 3.15에서 고쳐졌고 3.14는 아직). 그때 조회 락이 부른 스레드에 쥔 채 남아, 예외를 잡고 계속 도는 프로그램에서 다른 스레드의 호출과 조회 스레드가 그 락을 끝없이 기다렸다. | 재현: 3.14.7에서 공개 호출을 시그널 예외로 6초 동안 끊으면 43178번 중 1939번 락이 남음(3.13과 3.15는 0번). 락 없이 `with lock: pass`만 돌려도 같아 인터프리터의 원인이다. | 고침: `7cb7023`, `9905151`. 증거: `test_interrupt_right_after_taking_lock_does_not_leave_lock_held`, `test_releasing_left_lock_does_not_free_lock_held_by_another_thread` | 변경분 확인 7 | 닫힘 |
| R-091 | 낮음 | `macwinua/_adapters.py:339` | 조회 스레드가 남긴 DEBUG 로그를 받은 처리기가 같은 출처를 부르면, 그 호출이 조회 스레드 안에서 그 조회 자신을 마감까지 기다렸다. 그사이 조회가 마감을 넘겨, API가 바로 답해도 첫 호출이 2초 뒤에 일정 추정을 냈고 억제도 잠깐 걸렸다. 처음에는 알려진 한계로 두었으나 바깥 호출까지 늦어지는 것을 확인 7에서 봤다. | 재현: API가 50밀리초에 답해도 첫 호출이 2.06초 뒤 `None`, 고친 뒤 0.06초에 158 | 고침: `26100d2`. 증거: `test_generator_log_handler_in_fetch_thread_does_not_delay_first_answer` | 리팩터링 점검 | 닫힘 |
| R-092 | 낮음 | 커밋 `96a02ad` | 이 `structural:` 커밋이 「하는 일이 없다」며 fork 재설정에서 지운 표시 재생성은 하는 일이 있었다. fork를 부른 스레드가 이 출처의 호출 안에 있으면 그 표시가 자식의 주 스레드에 이어져, 시그널 처리기 안에서 fork하고 돌아오지 않는 자식(워커를 띄우는 서버 따위)은 모든 호출이 다시 들어온 호출로 여겨져 일정 추정만 냈다. | 재현: 조회를 기다리는 중에 fork한 자식에서 주 스레드의 호출 셋이 모두 `None`, 다른 스레드는 158. 지운 줄을 되살리면 158 | 고침: `81c4ef1`. 증거: `test_after_fork_hook_resets_reentry_mark_of_forking_thread` | 변경분 확인 7 | 닫힘 |
| R-093 | 낮음 | `README.md:169`, `README.md:243`, `CHANGELOG.md:14`, `CHANGELOG.md:44` | 억제를 적은 곳 셋이 실패 뒤 10분만 적고 마감을 넘긴 조회가 거는 억제를 빠뜨렸고, 코루틴 안내의 괄호도 실패나 마감 넘김 뒤 10분이 지나 다시 기다리는 경우를 빠뜨렸다. 같은 스레드에서 다시 부른 호출이 바로 답한다는 것은 docstring에만 있었다. | 문서와 `macwinua/_adapters.py`의 `current_major` docstring을 견줌 | 고침: `84adb05`, `0207806`. 증거: `README.md:170`, `README.md:171`, `README.md:244`, `CHANGELOG.md:14`, `CHANGELOG.md:44` | 변경분 확인 7 | 닫힘 |
| R-094 | 낮음 | 커밋 `24d40d1`, `39af182` | 락의 주석이 「시그널 처리기가 다시 불러도 멈추지 않게」 `RLock`을 쓴다고 적었지만, 그 경우는 이제 락 앞의 표시가 막아 `Lock`으로 바꿔도 모든 시험이 통과했다. 같은 주석의 「락을 쥔 채로 기다리지 않는다」는 스레드 시작을 기다리는 것과 기억값을 락 없이 읽는 길을 빠뜨렸고, `_RETRY_AT` 주석의 「인스턴스 락 안에서 읽고 쓴다」는 fork 재설정을 빠뜨렸다. | 사본에서 두 락을 `Lock`으로 바꿔도 404개 통과. 주석과 코드를 견줌 | 고침: `320a5c0`, `9905151`, `b63cb1d`. 증거: `macwinua/_adapters.py:291`, `macwinua/_adapters.py:44` | 변경분 확인 7 | 닫힘 |
| R-095 | 낮음 | 커밋 `24d40d1`, `9149aa5` | 다시 들어온 호출이 살아 있는 기억값만 돌려준다는 것과, 마감을 넘긴 조회가 다른 출처의 살아 있는 실패 억제를 덮지 않는다는 것을 지키는 시험이 없었다. 다시 들어온 호출이 늘 `None`을 내거나 지난 기억값을 내게 바꿔도, 덮지 않는 조건을 지워도 모든 시험이 통과했다. | 사본의 변이 시험(살아남은 변이 셋) | 고침: `e3d3fd7`, `8d50c95`. 증거: `test_call_again_while_waiting_for_fetch_returns_at_once`, `test_overdue_fetch_keeps_live_failure_suppression_of_another_source` | 변경분 확인 7 | 닫힘 |
| R-096 | 낮음 | `macwinua/_adapters.py:351` | 조회 스레드가 끝 무렵의 락 구간 안에 있을 때 인터프리터 종료가 시작되면 그 스레드는 락을 쥔 채 멈춘다. 그 뒤 종료 중에 도는 `__del__` 따위가 같은 출처를 부르면 그 락을 끝없이 기다린다. | 재현: 락 구간 안에 3초 지연을 일부러 넣은 사본에서 3.12와 3.14가 12초 상한 초과. 자연히 생기는 틈은 마이크로초 단위 | 안 고침: 막으려면 락 대기마다 시간 제한과 손으로 푸는 코드를 더해야 하는데, 틈이 아주 좁고 종료 중의 늦은 마무리 함수가 이 라이브러리를 부르는 일도 드물다. | 변경분 확인 7 | 닫힘 |
| R-097 | 낮음 | 커밋 `98b6d3c` | 스레드를 띄운 직후 진행 중으로 적기 전의 아주 좁은 틈에 중단되면, 띄운 조회는 진행 중으로 적히지 않은 채 돈다. 그 고아 조회가 끝날 때 그사이 다른 호출이 띄운 조회의 진행 중 표시를 지워, 조회가 한 번 더 뜰 수 있다. | 코드 읽기(`_start_fetch_locked`와 `_run_fetch`의 마무리) | 안 고침: 멈추지 않고 요청이 하나 더 갈 뿐이다. 막으려면 진행 중 표시를 조회마다 견주는 조건을 더해야 한다. | 리팩터링 점검 | 닫힘 |
| R-098 | 낮음 | 커밋 `26100d2` | 새 시험을 시그널 시험 앞에 끼우면서, 시그널 시험의 Windows 건너뛰기 표식(`skipif`)이 새 시험에 붙고 시그널 시험에서는 빠졌다. Windows에서는 SIGALRM이 없는 탐침이 실패하고, 새 시험은 돌지 않는다. CI가 리눅스에서만 돌아 시험으로 드러나지 않았다. | 두 시험의 데코레이터를 부모 커밋과 AST로 견줌 | 고침: `0bc8e8b`. 증거: `tests/test_generator.py:1824` | 변경분 확인 8 | 닫힘 |
| R-099 | 낮음 | 커밋 `81c4ef1`, `7cb7023` | 호출 안에서 fork한 자식이 그 호출로 돌아오면, 재설정이 새로 만든 표시 때문에 그 안에서 다시 들어온 호출이 처음 부른 호출처럼 돌았다. 그 호출이 끝나며 남은 락을 푸는 마무리가 바깥 호출이 마감 넘김을 적으며 정당하게 쥔 락까지 풀어, 바깥 호출에서 `RuntimeError`가 새어 나갔다. 남은 락을 푸는 일을 예외로 끝날 때로 좁혀 고쳤다. 그 호출이 예외로 끝나는 경우(fork, 돌아옴, 몇 바이트코드 안의 둘째 시그널, 예외가 모두 겹칠 때)는 그대로다. | 재현: 실제 `os.fork()` 탐침에서 3.11, 3.13, 3.14.7, 3.15.2 모두 자식의 바깥 호출이 `RuntimeError`를 냄(`0a0db15`는 `None`) | 고침: `9905151`. 증거: `test_call_again_inside_lock_after_fork_reset_does_not_break_outer_call` | 변경분 확인 8 | 닫힘 |
| R-100 | 낮음 | 커밋 `9905151` | R-099의 시험이 바깥 호출을 시험 스레드에서 그대로 불러, 락을 `Lock`으로 바꾸는 회귀가 오면 같은 스레드가 쥔 락을 다시 기다려 시험 실행기째 멈췄다. 시험에 시간 상한이 없어 CI도 끝나지 않는다. | 재현: 사본의 두 락을 `Lock`으로 바꾸면 그 시험이 끝나지 않음(바깥 `timeout`으로 끊음) | 고침: `45ebab7`. 증거: `tests/test_adapters.py:518` | 변경분 확인 9 | 닫힘 |
| R-101 | 낮음 | 커밋 `81c4ef1` | 호출 안에서 fork한 자식이 그 호출로 돌아오면, 그 안에서 다시 들어온 호출은 새로 만든 표시 때문에 다시 들어온 호출로 가려지지 않는다. 그 호출이 띄운 조회는 바깥 호출이 쥔 락을 기다리므로, API가 바로 답해도 그 호출은 마감까지 기다린 뒤 일정 추정을 낸다. | 재현: 마감 1초로 두면 다시 들어온 호출이 1.01초 뒤 `None` | 안 고침: 상한(마감 2초)이 있고 멈추지 않는다. 막으려면 자식이 돌아온 호출을 따로 가려내야 하는데, fork를 처리기 안에서 하고 그 호출로 돌아오는 경우에만 생긴다. `reset_after_fork` docstring에 적었다(`b63cb1d`). | 변경분 확인 9 | 닫힘 |
| R-102 | 낮음 | 커밋 `45ebab7` | R-100을 고친 시험이 락 회귀에서 그 시험만은 상한 안에 실패했지만, 영영 막힌 바깥 호출의 스레드가 새 락을 쥔 채 남았다. 바깥 호출이 띄운 조회 스레드도 그 락에 막혀, 뒤의 시험마다 정리 단계가 10초씩 기다리다 오류를 내 전체 시험이 끝나지 않았다. | 재현: 사본의 두 락을 `Lock`으로 바꾸면 전체 시험이 590초 상한에 걸림. 고친 뒤 7초에 실패 2건으로 끝남 | 고침: `40ac805`. 증거: `tests/test_adapters.py:507` | 변경분 확인 10 | 닫힘 |
| R-103 | 낮음 | 커밋 `b63cb1d` | `reset_after_fork` docstring이 자식이 돌아온 호출 안에서 다시 들어온 호출은 늘 마감까지 기다린다고 적었지만, 바깥 호출이 락 구간 안에 있을 때만 그렇다. 바깥 호출이 조회를 기다리는 중에 다시 들어오면 새 조회가 끝나 값을 받는다(R-092 시험이 158을 봄). | docstring과 `test_after_fork_hook_resets_reentry_mark_of_forking_thread`를 견줌 | 고침: `5b72c96`. 증거: `macwinua/_adapters.py:455` | 변경분 확인 10 | 닫힘 |

## 헤더 캡처

이 맥(macOS, arm64)에 설치된 Google Chrome 158.0.8127.89를 임시 프로필로 띄워 받았다. 받은 시각은 2026-11-28T18:46Z에서 18:47Z 사이(한국 시각 2026-11-29 03:46 무렵)다.

| 자료 | 받은 방법 |
|---|---|
| `tests/data/chrome-158.0.8127.89-mac-headed-http.json` | `uv run python tools/capture_chrome_headers.py --out tests/data/ --mode headed`. 창이 있는 Chrome이 `http://127.0.0.1:<포트>/`를 연다. |
| `tests/data/chrome-158.0.8127.89-mac-headless-http.json` | 같은 도구의 `--mode headless` |
| `tests/data/chrome-158.0.8127.89-mac-headed-h2.json` | 창이 있는 Chrome이 NetLog를 켜고 `https://versionhistory.googleapis.com/`을 한 번 연다(아래 「HTTP/2 캡처 명령」). |

Chrome은 127.0.0.1을 신뢰하는 출처로 본다. 그래서 평문 HTTP인데도 `br`, `zstd`, Client Hints, `Sec-Fetch-*`가 나왔고, HTTPS 캡처는 따로 하지 않았다. `Accept-Language`는 시스템 언어(한국어)를 따르므로 `--accept-lang=en-US,en`으로 맞췄다. `--lang`은 이 헤더를 바꾸지 않는다.

임시 `--user-data-dir`를 줘도 macOS의 Chrome은 `~/Library/Application Support/Google/Chrome/Crashpad/settings.dat`를 고친다. 캡처 도구가 사용자 쪽에서 바꾸는 파일은 이것 하나이고, 사용자의 프로필 폴더는 건드리지 않는다.

### HTTP/1.1, 창이 있는 Chrome (기준)

서버가 받은 순서와 대소문자 그대로다.

| 순서 | 이름 | 값 |
|---|---|---|
| 1 | `Host` | `127.0.0.1:<포트>` |
| 2 | `Connection` | `keep-alive` |
| 3 | `sec-ch-ua` | `"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"` |
| 4 | `sec-ch-ua-mobile` | `?0` |
| 5 | `sec-ch-ua-platform` | `"macOS"` |
| 6 | `Upgrade-Insecure-Requests` | `1` |
| 7 | `User-Agent` | `Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36` |
| 8 | `Accept` | `text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7` |
| 9 | `Sec-Fetch-Site` | `none` |
| 10 | `Sec-Fetch-Mode` | `navigate` |
| 11 | `Sec-Fetch-User` | `?1` |
| 12 | `Sec-Fetch-Dest` | `document` |
| 13 | `Accept-Encoding` | `gzip, deflate, br, zstd` |
| 14 | `Accept-Language` | `en-US,en;q=0.9` |

라이브러리가 낼 헤더는 3번부터 14번까지 12개에, HTTP/2 캡처의 `Priority: u=0, i`를 맨 뒤에 더한 13개다. `Host`와 `Connection`은 HTTP 클라이언트가 붙이므로 내지 않는다. 이름의 대소문자는 이 표를 따른다.

### headless 때문인 차이

headless 캡처는 헤더 이름과 순서가 기준과 같다. 값은 `User-Agent` 하나만 다르고, 제품 토큰이 `HeadlessChrome/158.0.0.0`이다. `sec-ch-ua`의 브랜드와 `Sec-Fetch-User: ?1`은 기준과 같았다. 그래서 기대값은 창이 있는 Chrome의 캡처에서만 얻는다.

### HTTP/1.1과 HTTP/2의 차이

HTTP/2 캡처는 NetLog의 `HTTP_TRANSACTION_HTTP2_SEND_REQUEST_HEADERS` 이벤트에서 `:authority`가 `versionhistory.googleapis.com`이고 `:path`가 `/`인 요청을 뽑았다. 쿠키와 인증 헤더는 없었다(`removed_headers`가 빈 목록).

- 두 캡처에 모두 있는 12개 헤더는 순서와 값이 같다. HTTP/2에서는 이름이 모두 소문자다.
- `priority: u=0, i`는 HTTP/2 캡처에만 있고 맨 뒤에 온다. Chrome은 이 헤더를 HTTP/2와 HTTP/3에서만 보낸다(Chromium `net/spdy/spdy_http_utils.cc`).
- HTTP/2에서는 요청 줄과 `Host` 대신 유사 헤더 `:method`, `:authority`, `:scheme`, `:path`가 맨 앞에 오고 `Connection`이 없다.
- HTTP/2 캡처에는 `accept`와 `sec-fetch-site` 사이에 헤더 11개가 더 있다: `sec-ch-ua-arch`, `sec-ch-ua-platform-version`, `sec-ch-ua-model`, `sec-ch-ua-bitness`, `sec-ch-ua-wow64`, `sec-ch-ua-full-version-list`, `x-browser-channel`, `x-browser-year`, `x-browser-validation`, `x-browser-copyright`, `x-sec-ch-ua-not-a-border`. 두 캡처는 프로토콜과 접속한 호스트가 함께 다르므로, 이 11개가 어느 쪽 때문인지는 이 자료만으로 가를 수 없다. Google이 가진 호스트에 가는 요청에만 붙는 것으로 보고 라이브러리는 내지 않는다(추정).

HTTP/2 자료에는 이 맥의 macOS 버전(`sec-ch-ua-platform-version`의 `"27.2.1"`)과 `x-browser-validation` 값이 받은 그대로 있다. 둘 다 UA와 macOS 버전이 같으면 누구에게나 같은 값이고 기기를 가리는 값이 아니어서 자리표시로 바꾸지 않았다. 새 프로필로 다시 캡처해 같은 값이 나오는 것을 확인했다.

### HTTP/2 캡처 명령

Chrome을 띄운 뒤 8초 기다렸다가 그 프로세스에만 SIGINT를 보내고, 4초 뒤에 NetLog를 읽었다. 원본 NetLog와 임시 프로필은 헤더를 뽑은 뒤 지웠고 저장소에 넣지 않았다. 첫 명령이 Chrome을 띄우고, 그 아래 스크립트가 NetLog 파일, 호스트 이름, 받은 시각, Chrome 인자를 차례로 받아 기록을 표준 출력에 쓴다. 지울 이름의 `x-client-data`는 캡처 뒤에 더했다. 받은 요청에는 이 헤더가 없어서 자료는 달라지지 않는다.

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --no-first-run --no-default-browser-check --disable-extensions \
  --user-data-dir="<임시 프로필>" --accept-lang=en-US,en \
  --log-net-log="<임시 파일>" --net-log-capture-mode=Default \
  --new-window "https://versionhistory.googleapis.com/"
```

```python
"""NetLog에서 한 호스트로 간 첫 HTTP/2 탐색 요청의 헤더를 뽑아 JSON으로 찍는다."""

import json
import sys

EVENT = "HTTP_TRANSACTION_HTTP2_SEND_REQUEST_HEADERS"
SECRET_NAMES = {"cookie", "authorization", "proxy-authorization", "x-client-data"}


def main(net_log_path: str, authority: str, captured_at: str, *arguments: str) -> None:
    with open(net_log_path, encoding="utf-8") as file:
        log = json.load(file)
    event_type = log["constants"]["logEventTypes"][EVENT]
    for event in log["events"]:
        if event["type"] != event_type:
            continue
        pairs = [header.split(": ", 1) for header in event["params"]["headers"]]
        names = dict(pairs)
        if names.get(":authority") == authority and names.get(":path") == "/":
            break
    else:
        raise SystemExit(f"{authority}로 간 HTTP/2 탐색 요청을 찾지 못함")
    record = {
        "chrome_version": log["constants"]["clientInfo"]["version"],
        "mode": "headed",
        "captured_at": captured_at,
        "arguments": list(arguments),
        "net_log_event": EVENT,
        "removed_headers": [name for name, _ in pairs if name in SECRET_NAMES],
        "headers": [[name, value] for name, value in pairs if name not in SECRET_NAMES],
    }
    sys.stdout.write(json.dumps(record, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
```

스위치 이름의 근거는 Chromium 158.0.8127.89의 <https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/net/base/switches.h>(`log-net-log`)와 <https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/services/network/public/cpp/network_switches.cc>(`net-log-capture-mode`)다. 이벤트의 `params.headers`는 「이름: 값」 문자열 목록이다(<https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/net/spdy/spdy_log_util.cc>).

### 허용 메이저의 탐색 Accept

허용하는 세 메이저(156, 157, 158)의 Chromium 태그 `156.0.8078.126`, `157.0.8103.81`, `158.0.8127.89`를 견줬다. 156과 157은 그 마일스톤의 뒤쪽 태그를 대표로 골랐다.

- `content/common/content_constants_internal.h`의 `kFrameAcceptHeaderValue`와 `kFrameAcceptHeaderValueWithJxl` 정의는 세 태그에서 같다(<https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/content/common/content_constants_internal.h>).
- `third_party/blink/common/features.cc`의 `kJXLImageFormat`은 세 태그 모두 `FEATURE_ENABLED_BY_DEFAULT`다.
- 그래서 세 메이저의 탐색 `Accept`는 위 표 8번 값 하나이고, 메이저별 값 표는 두지 않는다. 158은 캡처와도 같다.
- 남은 단서: 실행 중 기능 설정으로 JXL이 꺼진 사용자는 `image/jxl`이 없는 값을 보낼 수 있다. 확인하지 못했다.

### Windows 근거

Windows에서 받은 캡처는 없다. Windows 값은 Chromium 158.0.8127.89 소스에서 얻는다.

- R-002: `GetUnifiedPlatform`이 Windows에서 `Windows NT 10.0; Win64; x64`를, macOS에서 `Macintosh; Intel Mac OS X 10_15_7`을 돌려준다(<https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils.cc>). mac 값은 캡처와 같다.
- R-003: GREASE 브랜드와 순서의 씨앗은 메이저 번호뿐이고 플랫폼을 보지 않는다(같은 파일의 `GenerateBrandVersionList`, `GetGreasedUserAgentBrandVersion`, `GetRandomOrder`). 시험 벡터는 <https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/components/embedder_support/user_agent_utils_unittest.cc>에 있다. 158의 계산값 `"Chromium";v="158", "Not.A/Brand";v="24", "Google Chrome";v="158"`은 캡처와 같다. 156과 157은 계산값이고 실제 Chrome으로 확인하지 못했다.
- R-004: `sec-ch-ua-platform`은 Windows에서 `"Windows"`다(`GetPlatformForUAMetadata`와 <https://chromium.googlesource.com/chromium/src/+/refs/tags/158.0.8127.89/base/version_info/version_info.h>의 `GetOSType`). 헤더 이름과 순서는 mac 캡처를 그대로 쓰고 `User-Agent`와 `sec-ch-ua-platform`만 바꾼다. Windows에서 순서가 같다는 것은 캡처로 확인하지 못한 가정이다.

## Version History API

### 배포 중인 release

- 요청: `https://versionhistory.googleapis.com/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100`
- 시각: 2026-11-28T18:46Z(한국 시각 2026-11-29 03:46)
- 자료: `tests/data/versionhistory-win64-serving-2026-11-29.json`. release 8개이고 `nextPageToken`은 비어 있다.

| 버전 | `fraction` | `fractionGroup` | `pinnable` |
|---|---|---|---|
| 158.0.8127.37 | 0.495 | 156 | false |
| 158.0.8127.38 | 0.2475 | 156 | false |
| 158.0.8127.88 | 0.2475 | 156 | false |
| 158.0.8127.90 | 0.005 | 156 | false |
| 159.0.8154.33 | 0.005 | 156 | false |
| 159.0.8154.34 | 0 | 156 | false |
| 157.0.8103.81 | 0 | 156 | false |
| 158.0.8127.89 | 1 | 155 | true |

판정 순서와 손계산:

1. `pinnable`이 true인 release를 뺀다. 그룹 155의 `158.0.8127.89`(비율 1)가 빠진다. 비율은 같은 `fractionGroup` 안에서만 견줄 수 있어서, 이 행을 그룹 156과 더하면 같은 사용자를 두 번 세게 된다.
2. 남은 release가 여러 그룹이면 가장 큰 그룹 번호만 쓴다. 이 응답에서는 모두 그룹 156이다.
3. 메이저별로 비율을 더한다. 158은 0.495 + 0.2475 + 0.2475 + 0.005 = 0.995, 159는 0.005 + 0 = 0.005, 157은 0이다.
4. 합이 가장 큰 158이 현재 메이저다.

「`pinnable`이 false인 그룹이 일반 사용자에게 가는 배포」라는 해석은 API 문서에 적혀 있지 않다. 이 응답의 구조에 기댄 가정이다.

### R-022 시험에 쓰는 스냅샷

받은 스냅샷에 조기 stable이 들어 있다. 그룹 156에서 더 높은 메이저 159의 비율 합이 0.005이고, 응답에서 가장 높은 버전은 `159.0.8154.34`다. 맨 위 버전만 보면 159를, 비율로 보면 158을 고르게 되므로 이 스냅샷이 두 판정을 가른다. R-022 시험은 `tests/data/versionhistory-win64-serving-2026-11-29.json`을 그대로 쓰고, 손으로 옮긴 조기 stable 자료는 만들지 않았다.

### Chromium Dash 일정

- 요청: `https://chromiumdash.appspot.com/fetch_milestone_schedule?offset=-10&n=50`, 시각은 위와 같다.
- 자료: `tests/data/chromiumdash-schedule-2026-11-29.json`. 마일스톤 149부터 198까지 50개이고 `mstone`, `early_stable`, `stable_date`만 남겼다.
- stable 날짜: 157은 2026-11-03, 158은 2026-11-17, 159는 2026-12-08, 160은 2027-01-05, 161은 2027-01-19다.

## 규칙 해석

저장소 규칙을 글자 그대로 따를 수 없었던 곳과 그 이유를 적는다. 개발 도구 내부 경고를 무시하는 설정과, 결함 수정에서 API 수준 시험을 먼저 쓰지 못한 순서 예외가 여기에 온다.

- 커밋 분류: 패키지나 도구의 동작을 더하거나 바꾸면 `behavioral:`이다. 자료와 문서를 더하거나 지금 코드에서 통과하는 검사만 더하면 `structural:`이다. 이 대장처럼 문서와 그 형식 시험을 처음 함께 들인 커밋은 실패하는 시험을 먼저 본 TDD 단위라서 `behavioral:`로 두었다.
- `tools/capture_chrome_headers.py`에서 Chrome을 띄우는 부분(`capture`, `stop`, `main`)은 자동 시험이 Chrome을 띄우지 않으므로 실제 실행으로만 확인했다.
- `tools/update_release_data.py`가 실제 Chromium Dash에 닿는 일은 자동 시험이 네트워크를 쓰지 않으므로 실제 실행으로만 확인했다. 받는 경로의 실패 처리(연결 거부, HTTP 오류와 그 응답 닫기, 마지막 조각 없이 끊긴 chunked 응답, 1 MiB 상한)는 Dash 주소를 루프백의 가짜 API로 돌려 자동 시험이 본다. 파일에서 읽는 경로(`--from-file`)도 없는 파일까지 자동 시험이 본다.
- PEP 740 attestations는 1.0에 넣지 않는다. `uv publish`는 attestation을 만들지 않고 이미 만든 것을 올리기만 한다. 만들려면 세 번째 액션을 들이거나 `id-token: write` 권한이 있는 작업 안에 서명 도구를 설치해야 해서, 액션과 의존을 최소로 두는 방침과 부딪힌다. 1.0 뒤에 다시 본다.
- 버전 번호만 바꾸는 커밋(`1.0.0rc1`로 올린 커밋과 그 뒤의 버전 변경)은 배포물의 메타데이터를 바꾸므로 `behavioral:`로 둔다. 릴리스 메타데이터 변경이라 그 커밋을 위해 먼저 실패시킬 새 시험이 없다. 순서 예외다. 확인은 `__version__`이 `pyproject.toml`의 버전과 같은지 보는 `test_r016_version_matches_pyproject`가 맡고, 배포물을 설치해 보는 확인에서 버전을 출력해 한 번 더 본다.
- 커밋 `6259bc5`(`structural: 조회 스레드 안의 보호막 위반도 시험 실패로 잡음`)는 보호막을 바꾸기 전에 실패하는 탐침 시험을 먼저 본 시험 기반의 동작 변경이라 분류 기준으로는 `behavioral:`이다. 라이브러리 코드는 바꾸지 않아 `structural:`로 남았다. 이력은 다시 쓰지 않는다.
- 커밋 `3e400d0`(`behavioral: 네트워크와 응답 오류가 사용자 코드로 새지 않게 함`)은 오류 차단 말고도 API 요청의 User-Agent, 다음 쪽 따라가기, 내장 일정과 크게 다른 온라인 값 불신, release 항목 검사를 한 커밋에 담았다. 이력은 다시 쓰지 않는다.
- 커밋 `3dd617a`(`behavioral: 버전을 1.0.0rc1로 올림`)의 `uv.lock` 변경에는 버전 줄 말고도, 다시 잠그면서 dev 그룹 `coverage` 줄의 군더더기 표식(`python_full_version >= '3.11'`)이 빠진 정리가 끼어 있다. 잠금 파일의 뜻은 같다. 이력은 다시 쓰지 않는다.
- 커밋 `cb3b51e`(`behavioral: 일정 도구가 Dash 응답이 끊겨도 알리고 1로 끝남`)에는 바로 통과한 검사 하나(`test_main_fails_when_from_file_is_missing`)가 함께 들어 있다. 같은 except 절이 지키는 동작이라 한 단위로 두었다. 이력은 다시 쓰지 않는다.
- R-037의 일정 도구 쪽은 API 수준 시험(`test_update_release_data_fails_when_dash_is_unreachable[http-500]`)이 Python 3.14에서만 빨강이다. 기본 Python 3.11에서는 가장 작은 시험(`test_r037_load_payload_closes_dash_error_response_before_raising`)으로 빨강을 보고, 3.14에서 API 수준 시험의 빨강과 초록을 따로 봤다. 순서 예외다.
- 커밋 `88e27bd`(`structural: API 요청을 부를 때마다 만든 opener로 보냄`)는 동작을 바꿔 분류 기준으로는 `behavioral:`이다. `urllib.request.install_opener`로 깐 opener를 더는 쓰지 않고, 프록시 환경 변수를 프로세스의 첫 요청에서 한 번이 아니라 요청마다 읽는다. 이력은 다시 쓰지 않는다(R-038).
- 1회차의 문서 결함을 고친 커밋(`596cbc0`, `5d277c9`, `ce28b2d`, `1966d16`, `bd3c1ac`)은 그 사실을 보는 시험 행을 먼저 빨강으로 본 TDD 단위라서 `behavioral:`로 두었다. `ce28b2d`의 헤더 대조 시험은 지금 캡처로 바로 통과해서, 날짜와 메이저가 맞지 않는 캡처를 `tests/data/`에 잠깐 넣어 빨강을 보고 뺐다.
- 2회차의 문서 결함을 고친 커밋 넷은 `behavioral:`로 두었다. `6f3962c`는 그 사실을 보는 시험 행(`mixed-python-lock`)을 먼저 바꿔 빨강을 본 TDD 단위다. 그 커밋의 변경 기록 쪽과 `25c422c`, `7074975`, `4df7994`는 그 사실을 보는 시험이 없어, 저장소 밖에 둔 임시 확인으로 빨강을 보고 고친 뒤 초록을 봤다. 문구를 고정하는 시험 행을 다시 늘리지 않으려고 임시 확인은 저장소에 넣지 않았다(R-053). 임시 확인이 본 것은 차례로 다음과 같다.
  - `6f3962c`: 변경 기록 1.0.0 절이 「1.0을 고를 수 없어」를 지우고 uv와 Poetry 1.8의 결과를 적었는지
  - `25c422c`: 첫 호출 뒤에 날짜를 2026-12-13에서 2026-12-14로 넘기는 시계로 README 「버전」 예시가 끝까지 도는지
  - `7074975`: 소스 트리 뒤에 0.5.250826의 배포 정보를 둔 경로에서 `__version__`이 `0.5.250826`인 것과, 변경 기록이 그 사실을 적었는지
  - `4df7994`: 범위 밖 `version`만 오늘의 메이저를 구한 뒤 `UAError`가 되는 것과, 변경 기록이 그 순서를 적었는지
- 위 넷 가운데 `25c422c`, `7074975`, `4df7994`는 문서만 고치고 저장소의 시험을 바꾸지 않았다. 임시 확인은 저장소에 남지 않아 첫 줄의 「실패하는 시험을 먼저 본 TDD 단위」에 들지 않으므로, 분류 기준으로는 `structural:`이다. 분류 예외다. 이력은 다시 쓰지 않는다(R-059).
- 3회차의 결함을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `4234174`(R-055): 그 사실을 보는 시험이 없어, 저장소 밖에 둔 임시 확인으로 README와 `pyproject.toml`의 `live` 설명이 Chromium Dash를 적지 않고 Version History API를 적는지 보아 빨강을 보고 고친 뒤 초록을 봤다. 문서와 설정의 설명 글만 고쳐 분류 기준으로는 `structural:`인데 `behavioral:`로 두었다. 위 세 커밋과 같은 분류 예외다.
  - `27ac358`(R-056): 예시는 새 시험 `test_r056_example_survives_major_change_between_calls`로 빨강을 봤다. io 탐침은 import하면 감사 훅이 걸려 시험 프로세스에서 부를 수 없으므로, 같은 시계를 건 저장소 밖 임시 확인으로 `exercise`의 빨강과 초록을 봤다.
  - `b224909`(R-058): 고친 검사는 번호를 붙이기 전의 시험 파일에서 13행이 빨강이었다. 3회차 지적이 든 10행 말고 R-006, R-047, R-048도 빨강이었다. 세 행은 문서 위치 증거도 있지만 검사가 시험 증거마다 번호를 보기 때문이다. 시험 이름을 `tests/test_*.py`에서만 모으는 부분은 지금 대장으로 바로 통과해서, R-054의 증거를 탐침 파일의 함수 `test_probe_swallows_guard_violation_in_thread`로 잠깐 바꿔 고치기 전의 검사는 통과하고 고친 뒤의 검사는 실패하는 것을 보고 되돌렸다.
- 4회차의 결함을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `8525e43`(R-060): 지금 내장 일정으로 바로 통과하는 시험만 바꾼 `structural:` 커밋이다. 사본의 내장 일정을 160부터 2주 간격 50개로 바꾸면 고치기 전의 두 시험은 실패하고 고친 뒤의 두 시험은 통과하는 것을 보고 사본을 버렸다.
  - `b2d3397`(R-061): API 수준 시험 `test_r061_generator_keeps_api_major_when_cache_path_is_unusable`을 먼저 빨강(일정 추정 157)으로 보고, 가장 작은 시험 `test_r061_write_cache_does_not_raise_for_unusable_path`를 빨강으로 본 뒤 고쳤다.
  - `54d01fb`(R-062): 사본의 `examples/basic_usage.py`에 타입 오류를 넣으면 고치기 전의 mypy도 실패했다. `tests/test_docs.py`의 import를 따라 검사하기 때문이다. 그래서 시험이 import하지 않는 예시 파일을 타입 오류와 함께 사본에 더해, 고치기 전의 mypy는 통과하고 고친 뒤의 mypy는 실패하는 것을 보고 되돌렸다. `files`에 `examples`만 더하면 mypy가 같은 파일을 `basic_usage`와 `examples.basic_usage` 두 이름으로 찾았다며 멈추므로 `explicit_package_bases`를 함께 켰다.
- 5회차의 결함을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `9b6b477`(R-063): 새 시험 `test_r063_smoke_fails_when_package_has_no_distribution_info`를 먼저 빨강(「버전: 0+unknown」을 찍고 종료 코드 0)으로 본 뒤 고쳤다. 도구의 명령행이 그 API이고, 이 시험이 명령행을 돌려 재현하는 가장 작은 시험이라 시험을 하나만 두었다. 고친 뒤에는 배포 정보를 지운 가상 환경에서 도구가 1로 끝나고, 새로 만든 wheel과 sdist를 깐 환경에서는 0으로 끝나는 것도 봤다.
  - `cdb5819`(R-064): 패키지 코드는 바꾸지 않고 시험 기반의 감사 훅만 넓힌 `structural:` 커밋이다. 새 탐침 시험 `test_r064_io_audit_records_and_blocks_file_change`는 고치기 전의 훅에서 여섯 경우 모두 빨강(적힌 사건 없음)이었다. 넓힌 훅이 파일 쓰기가 없어야 하는 두 시험에 닿는지는, 사본의 `HeaderGenerator.user_agent`에 여섯 동작을 하나씩 넣어 고치기 전의 훅으로는 두 시험이 통과하고 고친 뒤의 훅으로는 실패하는 것을 보고 사본을 버렸다.
  - `b27b32a`(R-065): 그 사실을 보는 시험 행(`accept-encoding-override-by-user`)을 먼저 더해 빨강을 본 TDD 단위라서 `behavioral:`로 두었다. 이 행은 대장의 회귀 증거라서 문서 사실 시험에 남기는 행의 기준(R-053)에 든다.
- 커밋 `58393f5`는 지금 파일로 바로 통과하는 검사만 넓힌 `structural:` 커밋이다. 확장자가 `.yml`이고 `actions/cache@v4`를 쓰는 워크플로, 줄표가 든 워크플로 주석, 가운뎃점이 든 `pyproject.toml` 주석, 하이픈 둘을 이어 쓴 대장 글을 잠깐 넣어, 고치기 전의 검사는 모두 통과하고 고친 뒤의 검사는 네 곳에서 모두 실패하는 것을 보고 되돌렸다.
- 커밋 `cdb5819`(`structural: 감사 훅이 파일 속성과 링크 변경도 잡음`)는 빨강을 먼저 본 시험 기반 변경인데, `6259bc5`의 선례처럼 `structural:`로 남았다. 이력은 다시 쓰지 않는다.
- 커밋 `05b0a1d`(R-075)는 기록 결과는 같지만 서버의 종료 대기 시간을 바꿔 엄밀히는 동작 변경이고, 커밋 `f6bd5cb`(R-076)는 urllib3 판 고침을 다른 두 주제와 함께 담았다. 둘 다 이력은 다시 쓰지 않는다.
- `tests/test_adapters.py`의 `FORK_HOOK_PROBE`는 하위 프로세스에 넘기는 문자열 프로그램이다. `os.register_at_fork`를 바꾼 뒤에 `macwinua._adapters`를 import하는 순서가 이 시험의 핵심이라, 그 안의 import는 파일 맨 위 import 규칙의 대상이 아니다.
- 두 단위 이상을 담은 커밋이 있다. `840343f`, `0128392`, `b549243`은 시험 보강과 대장 글과 정리를 함께 담았고, `b38c957`과 `81befdb`는 제목에 동작 둘을 적었다. 이력은 다시 쓰지 않는다.
- push 전 전체 검토의 결함을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `2b87f4c`(R-066): 동작을 바꾸지 않는 `structural:` 커밋이고 앞뒤 시험 수가 같다(392개 통과). 사본의 `pick_major`가 다시 날짜를 넘기게 바꾸면 고친 시험이 `TypeError`로 실패하는 것을 보고 사본을 버렸다. 같은 커밋에서 모듈 전역의 `_choose_platform` 설명과 같은 말을 하던 `_requested_platform` 안의 주석을 지웠다.
  - `d30b726`(R-067): docstring 한 줄만 고친 `structural:` 커밋이라 빨강을 볼 시험이 없다.
  - `7ce4083`(R-068): 배포 워크플로만 보던 체크섬 검사를 CI까지 넓혀, CI의 세 단계에 `checksum`과 `require-checksums`가 없다는 빨강을 본 뒤 고쳤다. `require-checksums: "true"`도 배포 워크플로와 같게 CI에 넣었다. 체크섬이 한 값인지 보는 부분은 고친 뒤 바로 통과해서, 사본의 `ci.yaml` 한 단계의 체크섬을 바꿔 실패하는 것을 보고 사본을 버렸다.
  - `f6bd5cb`(R-069~R-072): 변경 기록 시험 행(`changelog-accept-encoding-breaking`)을 먼저 더해 빨강을 본 TDD 단위라서 `behavioral:`로 두었다. R-069, R-071, R-072와 README 대응표의 `Accept-Encoding` 안내는 그 사실을 보는 시험이 없어, 저장소 밖에 둔 임시 확인으로 빨강을 보고 고친 뒤 초록을 봤다. 문구를 고정하는 시험 행을 늘리지 않으려고 임시 확인은 저장소에 넣지 않았다(R-053).
- 리팩터링 점검의 결함을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `0760738`(R-077): 지금 코드에서 통과하는 검사만 더한 `structural:` 커밋이다. 사본에서 `daemon=False`로 바꾸면 새 프로세스가 10초 상한 안에 끝나지 않아 실패하는 것을 보고 사본을 버렸다.
  - `65c6a03`(R-078): 새 시험 둘을 먼저 빨강(상한 초과)으로 본 뒤 고쳤다. 락만 바꾼 사본에서는 로그 처리기 시험이, 로그만 옮긴 사본에서는 시그널 시험이 실패해 두 변경이 각각 필요함을 봤다. 둘 다 새 프로세스에서 공개 입구를 부르는 가장 작은 재현이라 시험을 더 두지 않았다. 그 앞의 `ec6cb34`는 새 프로세스 탐침을 돌리는 시험 도우미만 뺀 `structural:` 커밋이다.
  - `c96e276`(R-079): 새 시험을 먼저 빨강으로 본 뒤 고쳤다. 마감 0으로 진행 중 조회를 만들던 기존 시험 셋은 새 억제에 막히므로, 그 조회가 건 억제를 지운 뒤 원래 보던 것을 보게 고쳤다.
  - `30e380c`(R-080): README 한 줄만 더한 `structural:` 커밋이라 빨강을 볼 시험이 없다.
  - `39af182`(R-081~R-083): 새 시험 둘(R-082, R-083)을 먼저 빨강으로 보고, fork 시험 둘에서 억제 지우기를 빼 R-081의 빨강(`[None] == [158]`)을 본 뒤 고쳤다. 리눅스 전용 fork 시험은 이 맥에서 건너뛰므로, 같은 사실을 fork 없이 보는 재설정 시험으로 빨강을 봤다. 그 앞의 `3391bf0`은 조회 스레드가 캐시 열쇠를 조회 기록에서 읽게만 바꾼 `structural:` 커밋이고 앞뒤 시험 수가 같다(397개 통과).
  - `9149aa5`(R-084): 새 시험을 먼저 빨강(API 요청 2번)으로 본 뒤 고쳤다. 아직 지나지 않은 억제는 덮지 않는 조건을 그대로 두었다.
  - `739c86d`(R-085, R-086): 새 시험을 먼저 빨강으로 본 뒤 고쳤다.
  - `9c3cb5a`(R-087): 새 시험을 먼저 빨강으로 본 뒤 고쳤다.
  - `24d40d1`(R-088): 새 시험을 먼저 빨강으로 본 뒤 고쳤다.
  - `96a02ad`: fork 재설정에서 하는 일이 없다고 본 스레드별 표시 재생성을 지운 `structural:` 커밋이다. 그 줄은 하는 일이 있었고(R-092), 엄밀히는 동작 변경이었다. 이력은 다시 쓰지 않는다.
  - `98b6d3c`(R-089): 새 시험을 먼저 빨강으로 본 뒤 고쳤다.
  - `39af182`는 제목의 두 동작(R-081, R-082) 밖의 R-083 고침을 함께 담았고, `739c86d`는 한 원칙(같은 스레드에서 다시 들어온 호출)의 두 창(R-085, R-086)을 담았다. `3391bf0`은 앞 커밋이 낡게 둔 클래스 docstring을, `9c3cb5a`는 낡은 `_RETRY_AT` 주석을 함께 고쳤다. `6a9b55c`는 제목에 변경분 확인 결과를 적었지만 그 표의 행은 `0a0db15`에서 함께 적었다. 이력은 다시 쓰지 않는다.
- 리팩터링 전체 검토(변경분 확인 7)의 지적을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `2d9fe0b`: 같은 창(스레드를 띄우는 순간)에서 다시 부르던 R-083 시험을 R-085 시험에 합치고, 시그널 시험의 자명한 단언(되풀이가 한 번은 돈다)을 지운 `structural:` 커밋이다. 다시 들어온 호출의 표시를 끈 변이는 남은 R-085 시험 하나로도 실패한다. R-083의 증거를 그 시험으로 옮겼다.
  - `e3d3fd7`, `8d50c95`(R-095): 지금 코드에서 통과하는 검사만 더한 `structural:` 커밋이다. 사본에서 다시 들어온 호출이 늘 `None`을 내게, 또는 지난 기억값을 내게 바꾸면 앞의 시험이, 덮지 않는 조건을 지우면 뒤의 시험이 실패하는 것을 보고 사본을 버렸다.
  - `26100d2`(R-091), `7cb7023`(R-090), `81c4ef1`(R-092): 새 시험을 먼저 빨강으로 본 뒤 고쳤다(첫 호출이 추정 157, 다른 스레드의 호출이 돌아오지 못함, 재설정 뒤의 호출이 `None`). R-090은 인터프리터의 틈을 시험에서 맞출 수 없어, 락을 얻은 뒤 예외를 내는 감싸개로 같은 뒤 상태를 만든다. 3.14.7의 탐침으로도 고친 뒤 0번을 봤다. R-091은 조회 스레드가 그 표시를 켜, R-090이 기대는 불변식(이 표시가 꺼진 채 `current_major`의 `try`에 들어온 스레드는 그 락을 쥐고 있지 않다)도 지킨다.
  - `320a5c0`(R-094), `84adb05`(R-093): 주석과 문서만 고친 `structural:` 커밋이라 빨강을 볼 시험이 없다. `bfbbf11`은 마감을 넘긴 조회를 적고 억제를 거는 락 구간을 메서드로 뺀 `structural:` 커밋이고 앞뒤 시험 수가 같다(408개 통과).
- 변경분 확인 8의 지적을 고친 커밋은 다음과 같이 빨강을 봤다.
  - `0bc8e8b`(R-098): 시험의 표식만 제자리로 옮긴 `structural:` 커밋이다. 두 시험의 데코레이터를 AST로 찍어 `26100d2`의 부모와 같아진 것을 봤다.
  - `ac3ae00`: 지금 코드에서 통과하는 검사만 더한 `structural:` 커밋이다. 사본의 두 락을 `Lock`으로 바꾸면 실패한다(`release unlocked lock`). 이 검사는 `9905151`에서 예외로 끝나는 길로 옮겼고, 옮긴 뒤에도 같은 변이에서 실패한다.
  - `0207806`: README와 docstring의 문구만 고친 `structural:` 커밋이다(다시 부른 호출 안내를 같은 생성기로 좁힘, 마감 넘김 docstring의 뜻).
  - `9905151`(R-099): 새 시험을 먼저 빨강(`RuntimeError: cannot release un-acquired lock`)으로 본 뒤 고쳤다. R-090 시험은 그대로 통과한다. 락을 `Lock`으로 바꾼 사본에서는 이 시험이 같은 스레드의 두 번째 락 잡기에서 멈춘다.
  - `45ebab7`(R-100): 시험만 고친 `structural:` 커밋이다. 두 락을 `Lock`으로 바꾼 사본에서 고치기 전의 시험은 끝나지 않고, 고친 뒤의 시험은 5초 상한 안에 실패한다. `0207806` 코드에서는 여전히 `RuntimeError`로 실패한다.
  - `b63cb1d`(R-101): 주석과 docstring만 고친 `structural:` 커밋이라 빨강을 볼 시험이 없다.
  - `40ac805`(R-102): 시험만 고친 `structural:` 커밋이다. 두 락을 `Lock`으로 바꾼 사본에서 고치기 전에는 전체 시험이 끝나지 않고, 고친 뒤에는 7초에 실패 2건으로 끝난다. `0207806` 코드에서는 여전히 `RuntimeError`로 실패한다. `5b72c96`(R-103)은 docstring만 고쳤다.
  - `0084bd2`는 R-095의 증거 시험 둘의 docstring에 행 번호를 단 `structural:` 커밋이다. 여기부터 커밋 메시지는 영어로 쓴다(저장소를 영어로 옮기기로 함).
  - `0207806`은 서로 다른 문구 고침 둘(README의 다시 부른 호출 안내, `_mark_overdue` docstring)을 함께 담았다. 이력은 다시 쓰지 않는다.
  - `ecb35b8`: 다시 들어온 호출의 표시를 끈 사본에서 기다림 시험이 되부름(`RecursionError`) 대신 기다림 2번이라는 단언으로 실패하게 고친 `structural:` 커밋이다.

## 검토 회차

독립 검토를 한 차례 돌 때마다 한 행을 더한다.

- 「기준 커밋」은 그 회차의 리뷰어가 본 커밋이다.
- 「지적 수」는 「새 결함 수」, 「중복 수」, 「결함 아님 수」의 합이다. 중복은 결함 표에 이미 있는 행과 같은 지적이다. 같은 회차의 두 리뷰어가 같은 결함을 짚으면 하나만 새 결함으로 세고 나머지는 중복으로 센다.
- 「중단」은 「아니오」 또는 「예」다. 마지막으로 돈 회차에서 새 결함이 나왔는데 확인 회차를 더 돌지 않고 멈추면 그 회차에 「예」를 적는다. 그 결함을 고쳤는지는 각 행의 상태가 말한다.

| 회차 | 날짜 | 리뷰어 | 기준 커밋 | 지적 수 | 새 결함 수 | 중복 수 | 결함 아님 수 | 중단 |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-11-29 | Opus, Sonnet | `210e4cb` | 18 | 9 | 0 | 9 | 아니오 |
| 2 | 2026-11-29 | Opus, Sonnet | `1020ded` | 14 | 8 | 2 | 4 | 아니오 |
| 3 | 2026-11-29 | Opus, Sonnet | `1953c00` | 9 | 5 | 1 | 3 | 아니오 |
| 4 | 2026-11-29 | Opus, Sonnet | `7fe371b` | 6 | 3 | 1 | 2 | 아니오 |
| 5 | 2026-11-29 | Opus, Sonnet | `02f47bb` | 10 | 3 | 2 | 5 | 예 |

사용자가 검토를 5회차에서 멈추기로 정했고, 5회차의 새 결함 셋(R-063~R-065)은 고쳤으나 확인 회차는 돌리지 않았다. 그 뒤 push 전에 커밋 `09950c7`을 기준으로 저장소 전체를 한 번 더 검토했다. 이 검토는 회차로 세지 않고, 찾은 결함은 발견 회차가 「전체 검토」인 행(R-066~R-072)이다.

## 변경분 확인

마지막 검토 뒤에 바뀐 범위만 다시 확인한 기록이다. 검토 회차와 따로 센다.

| 차례 | 날짜 | 리뷰어 | 비교 범위 | 지적 수 | 새 결함 수 |
|---|---|---|---|---|---|
| 1 | 2026-11-29 | 새 code-reviewer 둘(Opus, Sonnet) | `09950c7..d658557` | 4 | 4 |
| 2 | 2026-11-29 | 새 code-reviewer 하나(Opus) | `d658557..a2b8cb9` | 0 | 0 |
| 3 | 2026-11-30 | 새 code-reviewer 둘(Opus, Sonnet), 리팩터링 점검 1차 | `7b7a7c0..dcfcf32` | 4 | 3 |
| 4 | 2026-11-30 | 새 code-reviewer 둘(Opus, Sonnet), 리팩터링 점검 2차 | `7b7a7c0..f73cc48` | 3 | 3 |
| 5 | 2026-11-30 | 새 code-reviewer 하나(Opus), 리팩터링 점검 3차 | `f73cc48..24d40d1` | 2 | 1 |
| 6 | 2026-11-30 | 새 code-reviewer 하나(Sonnet), 리팩터링 점검 4차 | `24d40d1..98b6d3c` | 0 | 0 |
| 7 | 2026-11-30 | 새 리뷰어 다섯(Fable 동시성, Opus 규칙과 의도, Sonnet 시험과 외부 자료), 리팩터링 전체 검토 | `7b7a7c0..0a0db15` | 21 | 6 |
| 8 | 2026-11-30 | 새 리뷰어 둘(Fable 동시성, Opus 규칙과 문서) | `0a0db15..84adb05` | 7 | 2 |
| 9 | 2026-11-30 | 새 code-reviewer 하나(Fable) | `84adb05..ecb35b8` | 4 | 2 |
| 10 | 2026-11-30 | 새 code-reviewer 하나(Opus) | `ecb35b8..b63cb1d` | 3 | 2 |
| 11 | 2026-11-30 | 새 code-reviewer 하나(Sonnet) | `b63cb1d..5b72c96` | 0 | 0 |

차례 3의 지적 넷 가운데 하나(조회 스레드에 두 길로 넘기던 캐시 열쇠와 클래스 docstring의 억제 설명)는 정리로 보아 `3391bf0`에서 했다. 차례 5의 지적 둘은 정리 하나(`96a02ad`, 그 정리가 결함이었음은 R-092)와, 리뷰어가 범위 밖의 참고로 적은 R-089다. R-089는 그 범위 앞의 `39af182`가 들였지만 대장에 없던 결함이라 새 결함으로 센다.

차례 8의 지적 일곱은 새 결함 둘(R-098, R-099, 두 리뷰어가 함께 짚은 R-098은 하나로 셈)과 결함이 아닌 다섯이다. 다섯은 `RLock`이 하는 일을 지키는 시험이 없음(`ac3ae00`), README의 다시 부른 호출 안내가 다른 생성기에는 맞지 않음과 마감 넘김 docstring의 뜻(`0207806`), 가드가 깨지면 되부름으로 실패하는 시험(`ecb35b8`), 마감을 라이브러리의 2초로 두는 시험(기존 시험과 같은 방식이고 루프백 조회는 몇 밀리초라 두었다)이다.

차례 10의 지적 셋은 새 결함 둘(R-102, R-103)과, `45ebab7`의 커밋 메시지가 새로 넣은 전제 단언을 말하지 않는다는 결함이 아닌 하나다.

차례 9의 지적 넷은 새 결함 둘(R-100, R-101)과 결함이 아닌 둘이다. 둘은 `0207806`이 문구 고침 둘을 함께 담은 것(아래 「규칙 해석」)과, 새 fork 시험이 다시 부른 때가 락 구간 안인지 보지 않는 것(`45ebab7`에서 단언을 더함)이다.

차례 7의 지적 스물하나는 새 결함 여섯(R-090, R-092~R-096), 대장에 이미 있던 한계가 적힌 것보다 나쁘다는 지적 하나(R-091), 그리고 결함이 아닌 열넷이다. 열넷은 같은 창을 보던 시험 둘과 자명한 단언(`2d9fe0b`에서 정리), 길어진 `current_major`(`bfbbf11`에서 마감 넘김 부분을 뺌), 아래 「규칙 해석」에 적은 커밋 분류 셋, 이 대장의 표기 넷(발견 회차, 셈법, 위치 기준, 산문으로 둔 한계), 바뀐 시험 실패 문구 하나, 의도한 동작 둘(유효 기간 0인 인스턴스의 마감 넘김 억제, 다시 쓴 fork 재설정 시험), 그리고 후속 후보 하나(상한 없이 부르는 재진입 시험)다. fork 순간의 첫 import가 자식을 멈출 수 있다는 지적은 CPython의 fork 일반 위험이고 README 「fork 주의」에 있어 세지 않았다.

차례 6 뒤에 알려진 한계로 산문에 적었던 둘은 결함 행으로 옮겼다. 하나는 고쳤고(R-091), 하나는 고치지 않았다(R-097).

## 검증

### 실행 당일 라이브 확인 (2026-11-29, 커밋 `559653e`)

- `uv run python tools/update_release_data.py`: Chromium Dash와 Version History API를 실제로 불러 내장 일정을 다시 썼고 바뀐 것이 없다(149부터 198까지 50개). 견준 값은 2026-11-29의 추정 메이저 158, API의 다수 메이저 158이다.
- `uv run pytest -m live`: 실제 Version History API를 부르는 시험 3개가 통과했다.
- Chrome 캡처는 다시 받지 않았다. 이 맥의 Chrome이 기준 자료와 같은 158.0.8127.89이고, 기준 자료도 같은 날 받은 것이다.
- 로컬 검증 묶음을 같은 커밋에서 다시 돌려 모두 통과했다(시험 393개 통과, 1개 건너뜀, coverage 100%, 배포물 검사와 설치본 스모크 통과).

로컬과 CI에서 돌린 검증의 결과를 적는다.

### 로컬 검증 (2026-11-29)

이 맥(macOS, arm64, uv 0.13.8)에서 커밋 `f6bd5cb`의 작업 트리로 로컬 검증 묶음 전체를 돌렸고 모두 통과했다. 이 커밋 뒤에는 이 대장만 바뀌었다. 묶음에서 바꾼 곳은 셋이다.

- 배포물은 저장소의 `dist/` 대신 임시 디렉터리에 만들었다(`uv build --offline --no-sources --out-dir <임시 디렉터리>`). 저장소에는 `dist/`가 남지 않았다.
- 묶음 안의 uv 명령은 모두 `UV_OFFLINE=1`을 켜고 내려받기 없이 돌렸다. 다섯 버전의 인터프리터와 개발 도구 wheel은 uv 캐시에 있던 것이다.
- 다섯 버전 반복은 `uv run --offline --locked --python <버전> coverage run -m pytest`로 돌리고, 버전마다 가상 환경을 저장소 밖에 따로 두었다(`UV_PROJECT_ENVIRONMENT`). 저장소의 `.venv`는 바꾸지 않았다.

처음 묶음을 돌렸을 때(R-037을 고치기 전) Python 3.14에서 시험 5개가 실패하고 3개가 오류로 끝났다. 닫지 않은 `HTTPError` 응답의 `ResourceWarning`이었고, R-037로 적고 고친 뒤 커밋 `eb20f4f`에서 처음부터 다시 돌려 모두 통과했다. 아래 숫자는 커밋 `f6bd5cb`에서 새로 잰 것이다.

| Python | 시험 | coverage 총계 |
|---|---|---|
| 3.11.18 | 393 통과, 1 건너뜀, 3 제외 | 100% |
| 3.12.11 | 393 통과, 1 건너뜀, 3 제외 | 100% |
| 3.13.18 | 393 통과, 1 건너뜀, 3 제외 | 100% |
| 3.14.7 | 393 통과, 1 건너뜀, 3 제외 | 100% |
| 3.15.2 | 393 통과, 1 건너뜀, 3 제외 | 100% |

- 건너뛴 하나는 스레드가 도는 프로세스의 fork 시험이다. 리눅스에서만 돈다. 제외한 셋은 `live` 시험이다. 둘은 실제 Version History API를 부르고, 하나는 `live` 시험에 보호막이 걸리지 않는지 본다.
- coverage(Python 3.11, 분기 포함): 문장 417, 분기 114, 빠진 곳 없음. README 배지의 100%와 같다.
- `uv lock --check`, `uv sync --locked`, `ruff format --check`, `ruff check`, `mypy`(소스 36개)가 통과했다.
- `SYSTEM_DESIGN.md`는 1절을 바꾼 커밋 `5c7920b` 뒤로 바뀌지 않았고, 2~4절의 SHA-256(`e7d60998d35421f659e05916c74e270e5e97702b1cc8151e7ba7e04d20b7f076`)은 이 파일을 처음 넣은 커밋 `0ef4181`과 같다.
- 커밋 검사: 기준 브랜치 뒤의 모든 커밋 제목이 `structural:`이나 `behavioral:`로 시작하고 한국어이며, 커밋 메시지에 가운뎃점, 줄표, 이어진 하이픈이 없다. 추적 파일과 커밋 메시지에 개인 작업 파일 이름이 없고(그 파일을 무시하게 하는 `.gitignore`의 한 줄과, 사용자가 쓴 규칙 문서 원문 `AGENTS.md`와 같은 내용의 `CLAUDE.md`는 예외다), `macwinua`, `examples`, `tools`에 0.5 공개 API를 쓰는 곳이 없다.
- 워크플로가 쓰는 액션은 `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1`(v7.0.1)과 `astral-sh/setup-uv@1db35dd8eee11c5894872e0b383ae6c406cf738d`(v10.4.0) 둘뿐이다.
- 옛 pre-commit 설정의 검사 여덟 개가 간 곳: `trailing-whitespace`와 `end-of-file-fixer`는 위생 검사(`tests/test_repo_hygiene.py`)와 ruff의 W 규칙이, `check-added-large-files`는 위생 검사의 500 KB 상한이 맡는다. `check-yaml`은 버렸다. GitHub가 push 때 워크플로 문법을 보고, 워크플로 시험이 필요한 줄을 본다. `ruff-check`, `ruff-format`, `mypy`, `pytest`는 `uv run` 명령과 CI가 맡는다.

#### 배포물

`tools/check_dist.py`가 기대 목록과 같다고 판정했다. 실행 의존(`Requires-Dist`)은 wheel과 sdist 모두 0개다.

| 배포물 | 크기(바이트) | 파일 |
|---|---|---|
| `macwinua-1.0.0rc1-py3-none-any.whl` | 30030 | `macwinua/` 아래 `__init__.py`, `_adapters.py`, `_chrome.py`, `_generator.py`, `_release_schedule.py`, `py.typed`, 그리고 `macwinua-1.0.0rc1.dist-info/` 아래 `METADATA`, `RECORD`, `WHEEL`, `licenses/LICENSE.md` (10개) |
| `macwinua-1.0.0rc1.tar.gz` | 33982 | `macwinua-1.0.0rc1/` 아래 `LICENSE.md`, `PKG-INFO`, `README.md`, `pyproject.toml`, `pyproject.toml.orig`, 그리고 위 패키지 파일 6개 (11개) |

배포물마다 새 환경에 설치해 `tools/smoke_installed.py`를 돌렸다. 둘 다 0으로 끝났고, 적재 위치는 저장소 밖(uv 캐시)이었으며, 버전은 `1.0.0rc1`, mac과 win User-Agent의 메이저는 158이었다.

#### lock 패키지

`uv.lock`의 패키지는 15개다. `macwinua` 말고는 모두 개발 의존 그룹(`coverage`, `mypy`, `pytest`, `ruff`)과 그 의존이다.

`ast-serialize`, `colorama`, `coverage`, `iniconfig`, `librt`, `macwinua`, `mypy`, `mypy-extensions`, `packaging`, `pathspec`, `pluggy`, `pygments`, `pytest`, `ruff`, `typing-extensions`

#### 0.5.250826과 새 wheel의 METADATA

0.5.250826은 PyPI에 올라간 wheel(SHA-256 `652ef05304fac40ebeed4bd8ca715d8f7d4b9afd01200ef963bebd97dbae83e9`)을, 1.0.0rc1은 위에서 만든 wheel을 견줬다. 작성자 주소는 여기에 옮기지 않는다.

| 필드 | 0.5.250826 | 1.0.0rc1 |
|---|---|---|
| `Metadata-Version` | 2.1 | 2.4 |
| `Summary` | 영어 한 문장 | 한국어 한 문장 |
| `Home-page` | 저장소 주소(끝에 `.git`) | 없음. `Project-URL`의 `Homepage`로 옮김 |
| `License` | `MIT` | 없음. `License-Expression: MIT`와 `License-File: LICENSE.md` |
| `Author` | `Nuung` | `Nuung` |
| `Author-email` | 주소만 | `Nuung <주소>` |
| `Requires-Python` | `>=3.10,<4.0` | `>=3.11` |
| 분류자 | `License :: OSI Approved :: MIT License`, Python 3.10부터 3.13 | 라이선스 분류자 없음, Python 3.11부터 3.15, `Typing :: Typed` |
| `Project-URL` | `Repository` | `Homepage`, `Repository`, `Changelog` |
| `Requires-Dist` | 없음 | 없음 |
| `WHEEL`의 `Generator` | `poetry-core 1.7.0` | `uv 0.13.10` |
| 패키지 파일 | `__init__.py`, `constants.py`, `core.py`, `exceptions.py`, `macwinua_cache.json`, `ua.py` | `__init__.py`, `_adapters.py`, `_chrome.py`, `_generator.py`, `_release_schedule.py`, `py.typed` |
| 라이선스 파일 자리 | `dist-info/LICENSE.md` | `dist-info/licenses/LICENSE.md` |
| wheel 크기(바이트) | 12869 | 30030 |

#### 결함 처리

결함 표의 행을 모두 닫았다. 커밋과 증거는 표의 「처리」 칸에 있다. 결함 행의 커밋 말고도, 같은 결함 곁의 경우를 막은 커밋이 있다.

- R-011과 R-027 곁: 같은 캐시를 쓰는 인스턴스끼리 조회 실패 억제를 함께 씀(`653e416`)
- R-012 곁: 마감을 넘긴 조회가 도는 동안 다음 호출이 다시 기다리지 않음(`dbfa885`)
- R-015 곁: 캐시 인자의 타입 검사(`ef5b667`), 빈 캐시 디렉터리 인자 거부(`96cdde0`)
- R-023 곁: 터무니없는 메이저, API 리다이렉트, 상대 `LOCALAPPDATA`를 받지 않음(`f664715`)
- R-024, R-025, R-026 곁: 캐시 파일은 4 KiB까지의 일반 파일만 읽고 링크를 따라가지 않으며 디렉터리는 사용자 전용(`8b4434b`, 경계 검사 `714471e`)
- R-034 곁: 추가 헤더 이름은 token 글자만, 값은 제어 문자 없이(`32a8b08`)
- 일정 도구: Dash 자료의 타입과 크기 검사(`c071b16`), Dash 연결 실패(`6fa7309`), 도중에 끊긴 Dash 응답(`cb3b51e`)
- 시험 기반: 수집 단계에서 막은 연결 시도를 삼켜도 실행 실패(`af9e7f4`), 배포물 파일 목록과 설치본 스모크 검사 도구(`ce4ac0d`), 배포 build 작업의 검사 순서 확인(`567265a`)
