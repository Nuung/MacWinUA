# Changelog

This file lists the changes in each MacWinUA release. Throughout 1.x the public names stay the same, and header values follow real Chrome (see "Versioning policy" in the README).

## 1.0.1

### Fixed

- An API response nested several thousand levels deep, which still fits under the 1 MiB limit, crashed the whole process on Python 3.12 and 3.13 when threads have 1 MiB stacks, the default in Python's official Alpine images. The JSON parser recursed in C on the fetch thread and overflowed the stack. The library now reads a response only as UTF-8, and a response nested deeper than 32 levels counts as a failed fetch before it is parsed. The real response nests 6 levels.
- A peer that sends a byte every second never trips the 2-second socket timeout, so it can keep a fetch running for weeks. That peer can be a hostile proxy named in `https_proxy`, or a party that can answer for the API. The backoff after such an overdue fetch still ended after 10 minutes, and every new instance then started one more fetch that got stuck the same way, so a program that creates an instance per request piled up threads and sockets. The backoff now lasts until the overdue fetch ends. Meanwhile, instances on that cache file use the schedule estimate even when another process has written a fresh value to the cache file, which 1.0.0 picked up after 10 minutes. Fetches that started before the first one missed its deadline still each hold a thread while the peer keeps sending.

## 1.0.0

To migrate from 0.5.250826, see the table in "Migrating from 0.5 to 1.0" in the README. This section lists every change.

### Breaking changes

1.0 shrinks the public surface and has no compatibility layer that keeps the old names. The package has three public names: the default instance `ua`, the class `HeaderGenerator`, and the exception `UAError`. There are two methods: `get_headers` and `user_agent`.

- Removed `MacWinUA` from the package (an alias for `HeaderGenerator`) and the module functions `get_chrome_headers()` and `force_update()`. Use the methods `ua.get_headers()` and `ua.user_agent()` on the default instance.
- Removed the `HeaderGenerator` properties `ua.chrome`, `ua.random`, `ua.mac`, `ua.windows`, and `ua.latest`, and the method `ua.force_update()`. Get the User-Agent from a method, as in `ua.user_agent("mac")`. Forced refresh has no replacement. The library asks again every 24 hours on its own, and to refresh once, call an instance created with `HeaderGenerator(cache_ttl=timedelta(0))`. The new value goes only into that instance and the cache file, so the default `ua`, which already has a value, can return the old value for up to 24 hours. For 10 minutes after a fetch fails or misses the deadline (or until the overdue fetch succeeds, if that comes first), new instances that use the same cache file do not ask again either, and the first call waits at most 2 seconds for the fetch.
- Removed the constructor argument `data_manager` and the class `DataManager`. There is no way to plug in a different version source. To avoid the network, use `offline=True`. If you passed `DataManager(cache_path=...)` only to move the cache, pass the directory that contains that file as `cache_dir` (if you pass the path of the old cache file itself while that file still exists, the library cannot create a directory there and file caching is turned off).
- The string argument `chrome_version` of `get_headers` became the integer argument `version`. The old keyword raises `TypeError`.
- Removed the exceptions `APIFetchError`, `CacheError`, and `DataValidationError`. They were caught internally and never reached users. The only exception the library raises is `UAError`, which reports an invalid argument.
- Removed the submodules `macwinua.ua`, `macwinua.core`, `macwinua.constants`, and `macwinua.exceptions`. The only submodules left are internal ones whose names start with an underscore. The name `macwinua.ua` still refers to the default instance, as in 0.5. What is gone is the submodule path, as in `from macwinua.ua import HeaderGenerator`. `from macwinua.exceptions import UAError` raises `ImportError`, so change it to `from macwinua import UAError`.
- The base class of `UAError` changed from `Exception` to `ValueError`. `except UAError` still catches it, and `except ValueError` now catches it too.
- `extra_headers` is now validated. A value that is not a mapping, a name or value that is not a string, a name with characters outside HTTP tokens (space, colon, line break, and so on), or a value with ASCII control characters other than tab raises `UAError`. 0.5 sent them unchanged.
- `version` accepts only today's major and the two majors below it. Passing the next major, which rolls out early to a small share of users (early stable), raises `UAError`. 0.5 took the version at the top of the API list as the latest and accepted its major (159 on 2026-11-29).
- The logger name changed from `macwinua.core` to `macwinua`.
- 1.0 builds a new opener for every request to the Version History API, so it does not use an opener installed with `urllib.request.install_opener`. 0.5 asked with `urllib.request.urlopen`, which went through the installed opener. The library reads the proxy environment variables (`HTTPS_PROXY`, `no_proxy`, and so on) on every request and follows them, and if the fetch fails, it falls back to the schedule estimate without raising.
- The default cache TTL changed from 7 days to 24 hours. You can change it with `cache_ttl`.
- The cache location moved from `~/.macwinua/` to the operating system's user cache directory (`~/Library/Caches/macwinua/` on macOS). You can change it with `cache_dir`. 1.0 does not use `~/.macwinua/`, so you can delete it.
- The module attribute `__version__` is kept apart from the three public names and is read from the distribution metadata, not from a string in the code. It reads the first distribution metadata found on the import path (`sys.path`), so if you put the source tree on the path in an environment where a different version is installed, you get that installed version. It is `"0+unknown"` only when no distribution metadata is found.
- Dropped Python 3.10 support. Python 3.11 or later is required. When a project that supports both 3.10 and 3.11 or later is locked, uv locks 0.5.250826 for 3.10 and 1.0 for 3.11 and later in one lock file, so each interpreter gets a package with a different API, and Poetry 1.8 locks only 0.5.250826. Pin `macwinua<1` so every interpreter gets 0.5.250826, and migrate when you drop 3.10 (see "Installation" in the README).
- `get_headers` sends `Accept-Encoding: gzip, deflate, br, zstd`. 0.5 did not send this header, so the HTTP client's default went out. If you use requests or httpx without br and zstd decoders, they cannot decode responses that the server compressed with br or zstd, and you receive the compressed bytes unchanged. Overwrite `Accept-Encoding` with `gzip, deflate`, or install the decoders (see "Passing the headers to an HTTP client" in the README).

### Behavior changes

- The header set grew from 7 to 13 headers. Names, order, and values now match the request real Chrome sends for a top-level navigation to an HTTPS address, and the Chromium source.
  - The new headers are `Sec-Fetch-Site`, `Sec-Fetch-Mode`, `Sec-Fetch-User`, `Sec-Fetch-Dest`, `Accept-Encoding`, and `Priority`.
  - `Accept-Encoding` is the real Chrome value `gzip, deflate, br, zstd`. With requests and httpx, responses cannot be decoded when the packages for br and zstd are missing, so overwrite it with `gzip, deflate`, or install the decoders that fit your client and Python version. With the standard library `urllib`, remove this header (see "Passing the headers to an HTTP client" in the README).
  - Chrome sends `Priority` only over HTTP/2, so remove it for HTTP/1.1 clients.
  - The GREASE brand and the brand order in `sec-ch-ua` change with each major, following the same rules as Chromium. 0.5 used one fixed value.
  - The OS token in the macOS UA is only `Macintosh; Intel Mac OS X 10_15_7`, which is what Chrome actually sends. 0.5 also mixed in `Mac OS X 14_0`.
  - `Accept` now includes `image/jxl`.
- Random version selection is gone. Without `version`, 0.5 picked one of the three most recent versions at random. 1.0 always uses today's major.
- Without a platform, each call picks mac or win with equal odds. 0.5 picked from two mac OS tokens and one win token, so it chose mac 2/3 of the time. Within one session, set `platform`.
- A string version passed as a positional argument (`get_headers("mac", "<major>")`) raises `UAError`. 0.5 accepted it.
- Today's major is the major that most users run, decided from the rollout fractions of the win64 stable releases that the Version History API reports as being served. When the API is unreachable or the library is offline, it estimates the major from the Chromium Dash release schedule bundled with the package and today's date. 0.5 used the versions in the API list as they were, and on failure it used three outdated versions written in the code.
- Majors are counted by UTC date. A major decided by the date changes at 00:00 UTC (09:00 KST).
- The fetch runs in a background thread, and a call waits at most 2 seconds before it returns the schedule estimate. In 0.5 the first call asked the API on the user's code path, with a 10-second limit for each connect and read. After a fetch fails or misses the deadline, the library does not ask again for 10 minutes (if the overdue fetch succeeds in the meantime, the backoff is lifted then). Each instance waits on its own, so a fetch in one instance does not block other instances.
- The platform, the type of the version, and the extra headers are checked before the API is asked, and the range of the version is checked after today's major is known.
- The library reads at most 1 MiB of an API response, does not follow redirects, and accepts only majors from 1 to 9999. Network errors and unreadable responses do not leak into user code.
- The User-Agent of API requests contains the package version and the repository URL (`macwinua/<version> (+https://github.com/Nuung/MacWinUA)`).
- The cache file is replaced atomically: the library writes a temporary file and renames it. It reads the cache file only once. A cache that is corrupt, has wrong types, or has a timestamp in the future is ignored. The cache directory gets mode 0700 so only you can use it (on Windows only on Python with the CVE-2024-4030 fix: 3.11.10 or later in the 3.11 series, and 3.12.4 or later). The cache file is read only if it is a regular file of at most 4 KiB, and on POSIX links are not followed (Windows has no such protection).
- Offline mode: with `HeaderGenerator(offline=True)`, or with the environment variable `MACWINUA_OFFLINE` on (`1`, `true`, `yes`, `on`), the library uses neither the network nor files.
- The library logs only at DEBUG level, under the logger name `macwinua`. In an environment without handlers, 0.5 printed WARNING and ERROR to stderr.
- Extra headers replace a header of the same name in place, ignoring case, and new names go at the end. A value that is an empty string or only whitespace removes that header. 0.5 sent both headers when two names differed only in case, and sent empty values as they were.
- A forked child process rebuilds its fetch state, so it does not hang on a lock inherited from the parent.

### Packaging changes

- The build backend changed from Poetry to `uv_build`. There are still no runtime dependencies.
- `Requires-Python` changed from `>=3.10,<4.0` to `>=3.11`, with no upper bound. The classifiers cover Python 3.11 through 3.15.
- The metadata now follows PEP 639 (`Metadata-Version` 2.4). The license is given with `License-Expression: MIT` and `License-File`, and the old `License` field and the `License :: OSI Approved :: MIT License` classifier are gone. Old license checkers that cannot read `License-Expression` may report the license as UNKNOWN.
- `Author-email` changed from an address alone to a name with an address (`Name <address>`).
- Links are given as `Homepage`, `Repository`, and `Changelog` under `Project-URL` instead of the `Home-page` field.
- Added the type marker file `py.typed` (PEP 561). Type checkers such as mypy now read this package's signatures, so code that passed a `str` variable as `platform`, for example, can get new type errors (see "Types" in the README).
- Removed the 0.5 modules and an unused cache data file from the distributions.

### Development

- Moved the development tools from Poetry to uv (CI uses uv 0.13.10). Use `uv sync` and `uv run pytest`.
- Removed the pre-commit configuration. If you installed pre-commit following the old instructions, remove its git hook with `pre-commit uninstall`.
- The publish workflow uploads to PyPI with the repository secret `PYPI_TOKEN` while it exists and with Trusted Publishing otherwise. TestPyPI uploads use Trusted Publishing.

### Documentation and error messages

- Rewrote the README and the examples. Error messages name the rejected value and say what is allowed. Their wording may change, so check the exception type (`UAError`).

### Status of 0.5.x

On Python 3.10, pip picks 0.5.250826. The 0.5 series gets no more releases, including security fixes. The 0.5.250826 documentation is at <https://github.com/Nuung/MacWinUA/tree/v0.5.250826>.

## Before 0.5.250826

These releases came before this file existed, so they are not listed here.
