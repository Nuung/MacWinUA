"""Show the basic use of MacWinUA 1.0. The example uses only the standard library and never touches the network.

The default instance `macwinua.ua` asks for today's major online. This example uses a generator created with `offline=True`,
so the major comes only from the release schedule bundled with the package and today's date.

    uv run python examples/basic_usage.py
"""

import urllib.request

from macwinua import HeaderGenerator, UAError


def main() -> None:
    """Show the User-Agent, version choice, extra headers, error handling, and a standard library request object in turn."""
    generator = HeaderGenerator(offline=True)

    mac_user_agent = generator.user_agent("mac")
    print("mac:", mac_user_agent)
    print("win:", generator.user_agent("win"))

    # The major changes about every two weeks, so count from today's major instead of hard-coding a number.
    current = int(mac_user_agent.split("Chrome/")[1].split(".")[0])
    try:
        older = generator.get_headers("win", version=current - 2)
    except UAError:
        # Today's major changed between the two calls. Leave out the version and take today's major.
        older = generator.get_headers("win")
    print("Two majors back:", older["sec-ch-ua"])
    try:
        generator.get_headers("win", version=current + 1)
    except UAError as error:
        # The message can change, so check the exception type, not the message text.
        print("Rejected version:", type(error).__name__)

    headers = generator.get_headers("mac", extra_headers={"accept-language": "ko-KR,ko;q=0.9", "X-Request-Id": "42"})
    for name, value in headers.items():
        print(f"{name}: {value}")

    # urllib does not decode compressed responses and sends HTTP/1.1, so remove these two headers.
    # The example only builds the request object and does not send it.
    headers.pop("Accept-Encoding")
    headers.pop("Priority")
    request = urllib.request.Request("https://example.com/", headers=headers)
    print("Headers on the request:", len(request.header_items()))


if __name__ == "__main__":
    main()
