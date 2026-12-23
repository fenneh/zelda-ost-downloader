# AGENTS.md

Guide for coding agents working in the `zelda-ost-downloader` repository.

## Dev commands

```bash
uv run --with pytest --with requests --with beautifulsoup4 pytest test_zelda_music_downloader.py -v
uvx ruff check .
uvx ruff format --check .
```

There is no `pyproject.toml`; runtime dependencies live in `requirements.txt` (`requests`, `beautifulsoup4`). CI (`.github/workflows/ci.yml`) runs those exact `ruff` and `pytest` commands on every push and pull request to `main`.

## Repository layout

```text
zelda_music_downloader.py       # Standalone Python scraper/downloader (Python 3.10+)
zelda_music_downloader.ps1      # Standalone Windows PowerShell equivalent
test_zelda_music_downloader.py  # Offline pytest unit suite for the Python script
requirements.txt                # Runtime deps (requests, beautifulsoup4)
.github/workflows/ci.yml        # Ruff check/format + pytest CI
.gitattributes                  # LF normalization (* text=auto)
```

## Critical invariants

1. **Atomic `.part` downloads (both scripts)**:
   - `download_file()` in `zelda_music_downloader.py` MUST stream into `<filename>.part` and call `part.replace(filepath)` only after the download completes, removing `.part` on `(requests.RequestException, OSError)`. Writing directly to `filepath` would leave truncated MP3s that subsequent runs skip.
   - `Download-File` in `zelda_music_downloader.ps1` MUST remove any stale `$FilePath.part`, download to `$partPath`, and `Move-Item -Force` on completion (deleting `$partPath` in `catch`). Keep `-TimeoutSec 300` generous because PowerShell's `-TimeoutSec` applies to the entire transfer, not per-read idle time.
2. **Retry & HTTP error rules**:
   - Only retry transient failures: network exceptions (`error.response is None`), HTTP `429`, and HTTP `>= 500`. Non-transient 4xx statuses (403, 404, etc.) MUST fail immediately without retrying.
   - `fetch_soup()` MUST send `USER_AGENT` and call `response.raise_for_status()`. Without a browser User-Agent or status check, blocked requests can silently appear as zero albums.
   - `main()` MUST exit via `SystemExit` when `get_album_urls()` fails, and log-and-continue when a single `process_album_page()` call fails.
3. **Link filtering & filename sanitization**:
   - `get_album_urls()` selects `<a href>` containing `/media/music/` while excluding the base URL (`https://zeldauniverse.net/media/music/`) and `/feed/` links.
   - `process_album_page()` only accepts `.mp3` links containing `zeldauniverse.s3.amazonaws.com` and URL-decodes the trailing filename with `unquote`.
   - `sanitize_filename()` strips `[<>:"/\\|?*]` so output paths stay valid on Windows and POSIX.
4. **Offline, fast tests**:
   - `test_zelda_music_downloader.py` mocks `requests.get` and `time.sleep` so tests never hit the network or sleep through backoff delays. Keep all new tests offline.
5. **Python / PowerShell parity**:
   - Keep core behaviour (target URLs, `.part` atomic rename, transient retry statuses, `zelda_music/<Album Name>/` output layout) aligned between `zelda_music_downloader.py` and `zelda_music_downloader.ps1`. Note that `zelda_music_downloader.ps1` currently does not retry HTML page fetches (`Get-AlbumUrls`, `Get-MP3Links`) and has no automated CI coverage.

## Style & conventions

- Python 3.10+ (`Path | str`, builtin generics `list[...]`, `tuple[...]`, `pathlib.Path` instead of `os.path`).
- Type-annotate all public functions in `zelda_music_downloader.py`.
- Use default `ruff` rules and formatting (`uvx ruff check .` and `uvx ruff format --check .`).
- Keep GitHub Actions in `.github/workflows/ci.yml` pinned to full commit SHAs with minimal `permissions`.
