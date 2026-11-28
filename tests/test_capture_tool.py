"""Chrome 헤더 캡처 도구의 기록 서버와 기록 형식을 확인한다."""

import http.client

from tools import capture_chrome_headers as capture

# 순서와 대소문자를 일부러 섞었다. 서버는 받은 그대로 적어야 한다.
SENT_HEADERS = [
    ("Host", "127.0.0.1:1"),
    ("Connection", "keep-alive"),
    ("sec-ch-ua", '"Chromium";v="1", "Not A Brand";v="8"'),
    ("Upgrade-Insecure-Requests", "1"),
    ("User-Agent", "capture-test/1"),
    ("Accept", "text/html,*/*;q=0.8"),
    ("Sec-Fetch-Site", "none"),
    ("accept-language", "en-US,en;q=0.9"),
]


def send_request(port: int, path: str) -> None:
    """이름을 바꾸거나 헤더를 더하지 않는 http.client 저수준 호출로 요청을 보낸다."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        for name, value in SENT_HEADERS:
            connection.putheader(name, value)
        connection.endheaders()
        connection.getresponse().read()
    finally:
        connection.close()


def test_capture_records_request_line_headers_and_metadata_in_order() -> None:
    """기록 서버는 첫 `GET /`의 요청 줄과 헤더를 받은 순서대로 적고, 기록은 메타데이터를 앞에 둔다."""
    with capture.RecordingServer() as server:
        send_request(server.port, "/favicon.ico")
        send_request(server.port, "/")
        request = server.wait(timeout=5)

    assert request is not None, "기록 서버가 `GET /` 요청을 받아 적지 못함"
    record = capture.build_record(
        request,
        chrome_version="158.0.8127.89",
        mode="headed",
        arguments=["chrome", "--new-window"],
        captured_at="2026-11-29T00:00:00+00:00",
    )
    assert list(record.items()) == [
        ("chrome_version", "158.0.8127.89"),
        ("mode", "headed"),
        ("captured_at", "2026-11-29T00:00:00+00:00"),
        ("arguments", ["chrome", "--new-window"]),
        ("request_line", "GET / HTTP/1.1"),
        ("headers", [[name, value] for name, value in SENT_HEADERS]),
    ], f"기록의 키 순서나 값이 보낸 것과 다름: {record}"
