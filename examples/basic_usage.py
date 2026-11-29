"""MacWinUA 1.0의 기본 쓰임새를 보인다. 표준 라이브러리만 쓰고 네트워크에 닿지 않는다.

기본 인스턴스 `macwinua.ua`는 오늘의 메이저를 온라인으로 묻는다. 이 예시는 `offline=True`로 만든 생성기를 써서
패키지에 넣은 출시 일정과 오늘 날짜로만 메이저를 정한다.

    uv run python examples/basic_usage.py
"""

import urllib.request

from macwinua import HeaderGenerator, UAError


def main() -> None:
    """User-Agent, 버전 고르기, 추가 헤더, 오류 처리, 표준 라이브러리 요청 객체 만들기를 차례로 보인다."""
    generator = HeaderGenerator(offline=True)

    mac_user_agent = generator.user_agent("mac")
    print("mac:", mac_user_agent)
    print("win:", generator.user_agent("win"))

    # 메이저는 두 주쯤마다 바뀌므로 숫자를 박아 두지 않고 오늘의 메이저에서 센다.
    current = int(mac_user_agent.split("Chrome/")[1].split(".")[0])
    try:
        older = generator.get_headers("win", version=current - 2)
    except UAError:
        # 두 호출 사이에 오늘의 메이저가 바뀌었다. 버전을 주지 않고 오늘의 메이저로 받는다.
        older = generator.get_headers("win")
    print("두 메이저 전:", older["sec-ch-ua"])
    try:
        generator.get_headers("win", version=current + 1)
    except UAError as error:
        # 메시지는 바뀔 수 있으니 문구가 아니라 예외 타입으로 판단한다.
        print("받지 않는 버전:", type(error).__name__)

    headers = generator.get_headers("mac", extra_headers={"accept-language": "ko-KR,ko;q=0.9", "X-Request-Id": "42"})
    for name, value in headers.items():
        print(f"{name}: {value}")

    # urllib은 응답 압축을 풀지 않고 HTTP/1.1로 보내므로 두 헤더를 뺀다. 요청 객체만 만들고 보내지는 않는다.
    headers.pop("Accept-Encoding")
    headers.pop("Priority")
    request = urllib.request.Request("https://example.com/", headers=headers)
    print("요청에 실을 헤더 수:", len(request.header_items()))


if __name__ == "__main__":
    main()
