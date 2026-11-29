"""패키지 밖 세계와 닿는 부분. Version History API에 물어 지금 배포 중인 Chrome release를 알아 온다."""

import datetime
import http.client
import importlib.metadata
import json
import logging
import urllib.parse
import urllib.request
from typing import Any

from macwinua import _chrome

_LOGGER = logging.getLogger("macwinua")
# 사용자가 로깅을 설정하지 않았을 때 라이브러리 로그가 stderr로 새지 않게, 아무것도 하지 않는 처리기를 달아 둔다.
_LOGGER.addHandler(logging.NullHandler())
# 시험이 가짜 서버로 돌릴 수 있게 부를 때마다 모듈 전역에서 찾는다.
API_BASE_URL = "https://versionhistory.googleapis.com"
# 배포가 끝나지 않은 win64 stable release만 묻는다. 데스크톱 stable은 플랫폼마다 같은 때 같은 비율로 풀리고,
# 라이브러리가 내는 Windows UA가 `Win64; x64`라서 win이 아니라 win64를 본다.
# https://developer.chrome.com/docs/web-platform/versionhistory/reference
_RELEASES_QUERY = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"
# 연결과 읽기가 각각 이 시간(초)을 넘기면 그만둔다.
_SOCKET_TIMEOUT_SECONDS = 2.0
# API 요청의 User-Agent에 적어, API를 운영하는 쪽이 요청을 보낸 프로그램을 찾아볼 수 있게 한다.
_REPOSITORY_URL = "https://github.com/Nuung/MacWinUA"
# 응답이 여러 쪽으로 나뉘어 오면 이만큼까지만 따라간다. 2026-11-29에 잰 응답은 release 8개가 한 쪽에 다 들어 있었다.
_MAX_PAGES = 5
# 응답 본문은 한 쪽에 이 바이트 수까지만 읽는다. 2026-11-29에 잰 응답은 3 KiB쯤이었다.
_MAX_RESPONSE_BYTES = 1024 * 1024


def package_version() -> str:
    """설치된 이 패키지의 버전을 돌려준다. 버전은 `pyproject.toml` 한 곳에만 적고 여기서는 설치 정보에서 읽는다."""
    return importlib.metadata.version("macwinua")


def _fetch_page(page_token: str) -> dict[str, Any]:
    """배포 중 release 응답의 한 쪽을 받아 온다. 다음 쪽 표를 주면 그 쪽을 묻는다."""
    url = API_BASE_URL + _RELEASES_QUERY
    if page_token:
        url += "&pageToken=" + urllib.parse.quote(page_token, safe="")
    request = urllib.request.Request(url, headers={"User-Agent": f"macwinua/{package_version()} (+{_REPOSITORY_URL})"})
    with urllib.request.urlopen(request, timeout=_SOCKET_TIMEOUT_SECONDS) as response:
        # 상한보다 한 바이트 더 읽어 보아, 그만큼 읽히면 본문이 상한을 넘은 것이다.
        body = response.read(_MAX_RESPONSE_BYTES + 1)
    if len(body) > _MAX_RESPONSE_BYTES:
        raise ValueError(f"API 응답 본문이 상한 {_MAX_RESPONSE_BYTES}바이트를 넘는다")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError(f"API 응답이 JSON 객체가 아니다: {type(payload).__name__}")
    return payload


def fetch_serving_releases() -> list[_chrome.ServingRelease]:
    """Version History API에서 지금 배포 중인 win64 stable release를 받아 온다.

    응답에 다음 쪽 표가 있으면 따라가며 모으고, 다섯 쪽에서 멈춘다.
    연결이나 HTTP가 실패하면 `OSError`나 `http.client.HTTPException`을 낸다.
    응답이 너무 크거나 읽을 수 없으면 `ValueError`를, JSON이 너무 깊게 겹쳐 있으면 `RecursionError`를 낸다.
    """
    releases: list[_chrome.ServingRelease] = []
    page_token = ""
    for _ in range(_MAX_PAGES):
        payload = _fetch_page(page_token)
        entries = payload.get("releases")
        if not isinstance(entries, list):
            raise ValueError(f"API 응답의 releases가 목록이 아니다: {type(entries).__name__}")
        releases.extend(_chrome.ServingRelease.from_api(entry) for entry in entries)
        next_page_token = payload.get("nextPageToken")
        if not next_page_token:
            break
        if not isinstance(next_page_token, str):
            raise ValueError(f"API 응답의 nextPageToken이 문자열이 아니다: {type(next_page_token).__name__}")
        page_token = next_page_token
    return releases


class LiveMajorSource:
    """Version History API의 배포 비율로 오늘의 Chrome 메이저를 알려 주는 출처."""

    def current_major(self, today: datetime.date) -> int | None:
        """지금 가장 많은 사용자가 받는 메이저를 돌려준다. API가 지금 상태를 알려 주므로 날짜는 쓰지 않는다.

        API에 닿지 못하거나 응답을 읽을 수 없으면 예외를 내지 않고, 까닭을 DEBUG 로그로 남긴 뒤 `None`을 돌려준다.
        응답은 읽었지만 다수 메이저를 정할 수 없을 때도 같다. 정한 메이저도 DEBUG 로그로 남긴다.
        """
        try:
            releases = fetch_serving_releases()
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            _LOGGER.debug("Version History API에서 배포 중인 release를 받지 못했다: %r", error)
            return None
        major = _chrome.dominant_major(releases)
        if major is None:
            _LOGGER.debug("API 응답으로 다수 메이저를 정하지 못해 일정 추정에 맡긴다: release %d개", len(releases))
        else:
            _LOGGER.debug("Version History API의 배포 비율로 정한 메이저는 %d이다", major)
        return major
