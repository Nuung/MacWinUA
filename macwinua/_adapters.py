"""패키지 밖 세계와 닿는 부분. Version History API에 물어 지금 배포 중인 Chrome release를 알아 온다."""

import datetime
import json
import logging
import urllib.request

from macwinua import _chrome

# 사용자가 로깅을 설정하지 않았을 때 라이브러리 로그가 stderr로 새지 않게, 아무것도 하지 않는 처리기를 달아 둔다.
logging.getLogger("macwinua").addHandler(logging.NullHandler())
# 시험이 가짜 서버로 돌릴 수 있게 부를 때마다 모듈 전역에서 찾는다.
API_BASE_URL = "https://versionhistory.googleapis.com"
# 배포가 끝나지 않은 win64 stable release만 묻는다. 데스크톱 stable은 플랫폼마다 같은 때 같은 비율로 풀리고,
# 라이브러리가 내는 Windows UA가 `Win64; x64`라서 win이 아니라 win64를 본다.
# https://developer.chrome.com/docs/web-platform/versionhistory/reference
_RELEASES_QUERY = "/v1/chrome/platforms/win64/channels/stable/versions/all/releases?filter=endtime=none&pageSize=100"
# 연결과 읽기가 각각 이 시간(초)을 넘기면 그만둔다.
_SOCKET_TIMEOUT_SECONDS = 2.0


def fetch_serving_releases() -> list[_chrome.ServingRelease]:
    """Version History API에서 지금 배포 중인 win64 stable release를 받아 온다."""
    with urllib.request.urlopen(API_BASE_URL + _RELEASES_QUERY, timeout=_SOCKET_TIMEOUT_SECONDS) as response:
        payload = json.load(response)
    return [_chrome.ServingRelease.from_api(entry) for entry in payload["releases"]]


class LiveMajorSource:
    """Version History API의 배포 비율로 오늘의 Chrome 메이저를 알려 주는 출처."""

    def current_major(self, today: datetime.date) -> int | None:
        """지금 가장 많은 사용자가 받는 메이저를 돌려준다. API가 지금 상태를 알려 주므로 날짜는 쓰지 않는다."""
        return _chrome.dominant_major(fetch_serving_releases())
