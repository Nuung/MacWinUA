"""실제 Chrome이 보내는 것과 같은 User-Agent와 요청 헤더 값을 만드는 라이브러리. 공개 이름은 `__all__`의 셋이다."""

from macwinua import _adapters
from macwinua._chrome import UAError
from macwinua._generator import HeaderGenerator

__all__ = ["HeaderGenerator", "UAError", "ua"]
# 버전은 `pyproject.toml` 한 곳에만 적는다. 여기서는 설치 정보에서 읽는다.
__version__ = _adapters.package_version()
# 바로 가져다 쓰는 기본 인스턴스다. 만들 때는 네트워크도 파일도 환경 변수도 건드리지 않는다.
ua = HeaderGenerator()
