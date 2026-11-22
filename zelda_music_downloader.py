import re
import time
from pathlib import Path
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup

REQUEST_TIMEOUT = 30
MAX_RETRIES = 3
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
)


def create_directory(path: Path | str) -> None:
    Path(path).mkdir(parents=True, exist_ok=True)


def sanitize_filename(filename: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "", filename)


def download_file(url: str, filepath: Path, max_retries: int = MAX_RETRIES) -> bool:
    part = filepath.with_name(filepath.name + ".part")
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(url, stream=True, timeout=REQUEST_TIMEOUT)
            if response.status_code == 200:
                with open(part, "wb") as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                part.replace(filepath)
                return True
            if attempt == max_retries or not is_transient_status(response.status_code):
                return False
            print(
                f"Retrying {url} (attempt {attempt}/{max_retries}): "
                f"HTTP {response.status_code}"
            )
        except (requests.RequestException, OSError) as e:
            print(f"Error downloading {url} (attempt {attempt}/{max_retries}): {e!s}")
            part.unlink(missing_ok=True)
            if attempt == max_retries:
                return False
        time.sleep(2**attempt)
    return False


def is_transient_status(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def is_transient(error: requests.RequestException) -> bool:
    response = error.response
    if response is None:
        return True
    return is_transient_status(response.status_code)


def fetch_soup(url: str, max_retries: int = MAX_RETRIES) -> BeautifulSoup:
    attempt = 0
    while True:
        attempt += 1
        try:
            response = requests.get(
                url, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT}
            )
            response.raise_for_status()
            return BeautifulSoup(response.text, "html.parser")
        except requests.RequestException as e:
            if attempt >= max_retries or not is_transient(e):
                raise
            print(f"Retrying {url} (attempt {attempt}/{max_retries}): {e!s}")
            time.sleep(2**attempt)


def get_album_urls() -> list[str]:
    base_url = "https://zeldauniverse.net/media/music/"
    soup = fetch_soup(base_url)

    album_links = []
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if "/media/music/" in href and href != base_url and "/feed/" not in href:
            album_links.append(href)

    return album_links


def process_album_page(album_url: str) -> list[tuple[str, str]]:
    soup = fetch_soup(album_url)

    mp3_links = []
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if href.endswith(".mp3") and "zeldauniverse.s3.amazonaws.com" in href:
            mp3_links.append((href, unquote(href.split("/")[-1])))

    return mp3_links


def main() -> None:
    base_dir = Path("zelda_music")
    create_directory(base_dir)

    try:
        album_urls = get_album_urls()
    except requests.RequestException as e:
        raise SystemExit(f"Failed to fetch album list: {e!s}") from e
    print(f"Found {len(album_urls)} albums")

    for album_url in album_urls:
        album_name = album_url.rstrip("/").split("/")[-1].replace("-", " ").title()
        print(f"\nProcessing album: {album_name}")

        album_dir = base_dir / sanitize_filename(album_name)
        create_directory(album_dir)

        try:
            mp3_links = process_album_page(album_url)
        except requests.RequestException as e:
            print(f"Failed to fetch album page {album_url}: {e!s}")
            continue
        print(f"Found {len(mp3_links)} tracks")

        for mp3_url, filename in mp3_links:
            filepath = album_dir / sanitize_filename(filename)

            if not filepath.exists():
                print(f"Downloading: {filename}")
                if download_file(mp3_url, filepath):
                    print(f"Successfully downloaded: {filename}")
                else:
                    print(f"Failed to download: {filename}")
            else:
                print(f"Skipping existing file: {filename}")


if __name__ == "__main__":
    main()
