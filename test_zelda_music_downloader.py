import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from zelda_music_downloader import (
    create_directory,
    download_file,
    fetch_soup,
    get_album_urls,
    main,
    process_album_page,
    sanitize_filename,
)


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("normal_file.mp3", "normal_file.mp3"),
        ("file<with>bad:chars.mp3", "filewithbadchars.mp3"),
        ('file"with"quotes.mp3', "filewithquotes.mp3"),
        ("file/with/slashes.mp3", "filewithslashes.mp3"),
        ("file\\with\\backslashes.mp3", "filewithbackslashes.mp3"),
        ("file|with|pipes.mp3", "filewithpipes.mp3"),
        ("file?with?questions.mp3", "filewithquestions.mp3"),
        ("file*with*stars.mp3", "filewithstars.mp3"),
        ("file\x00with\nctrl\rchars.mp3", "filewithctrlchars.mp3"),
        ("", ""),
        ("already clean.mp3", "already clean.mp3"),
    ],
)
def test_sanitize_filename(filename, expected):
    assert sanitize_filename(filename) == expected


def test_create_directory_creates_new():
    with tempfile.TemporaryDirectory() as tmp:
        new_dir = Path(tmp) / "subdir"
        assert not new_dir.exists()
        create_directory(new_dir)
        assert new_dir.is_dir()


def test_create_directory_existing_is_noop():
    with tempfile.TemporaryDirectory() as tmp:
        create_directory(tmp)
        assert Path(tmp).is_dir()


def _mock_response(status_code=200, chunks=None):
    response = MagicMock()
    response.status_code = status_code
    response.iter_content.return_value = chunks or [b"data"]
    return response


def test_download_file_success():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with patch("zelda_music_downloader.requests.get") as mock_get:
            mock_get.return_value = _mock_response(200, [b"chunk1", b"chunk2"])
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is True
        assert filepath.read_bytes() == b"chunk1chunk2"


def test_download_file_non_200_returns_false():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with patch("zelda_music_downloader.requests.get") as mock_get:
            mock_get.return_value = _mock_response(404)
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert not filepath.exists()


def test_download_file_request_exception_returns_false():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with (
            patch(
                "zelda_music_downloader.requests.get",
                side_effect=requests.exceptions.ConnectionError("timeout"),
            ) as mock_get,
            patch("zelda_music_downloader.time.sleep"),
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert mock_get.call_count == 3


def test_download_file_cleans_up_partial_file_on_error():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        response = MagicMock()
        response.status_code = 200
        response.iter_content.side_effect = requests.exceptions.ChunkedEncodingError(
            "connection dropped"
        )
        with (
            patch("zelda_music_downloader.requests.get", return_value=response),
            patch("zelda_music_downloader.time.sleep"),
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert not filepath.exists()


def test_download_file_leaves_no_part_file_on_success():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with patch("zelda_music_downloader.requests.get") as mock_get:
            mock_get.return_value = _mock_response(200, [b"data"])
            download_file("http://example.com/track.mp3", filepath)
        assert not filepath.with_name("track.mp3.part").exists()


def test_download_file_failure_leaves_no_part_file():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        response = MagicMock()
        response.status_code = 200
        response.iter_content.side_effect = requests.exceptions.ChunkedEncodingError(
            "connection dropped"
        )
        with (
            patch("zelda_music_downloader.requests.get", return_value=response),
            patch("zelda_music_downloader.time.sleep"),
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert not filepath.with_name("track.mp3.part").exists()


def test_download_file_interrupted_download_is_not_treated_as_complete():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"

        def interrupted_chunks(*args, **kwargs):
            yield b"partial"
            raise KeyboardInterrupt

        response = MagicMock()
        response.status_code = 200
        response.iter_content.side_effect = interrupted_chunks
        with (
            patch("zelda_music_downloader.requests.get", return_value=response),
            pytest.raises(KeyboardInterrupt),
        ):
            download_file("http://example.com/track.mp3", filepath)
        assert not filepath.exists()
        assert not filepath.with_name("track.mp3.part").exists()
        response.close.assert_called_once()


@pytest.mark.parametrize("status_code", [200, 404])
def test_download_file_closes_streamed_response(status_code):
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        response = _mock_response(status_code, [b"data"])
        with patch("zelda_music_downloader.requests.get", return_value=response):
            download_file("http://example.com/track.mp3", filepath)
        response.close.assert_called_once()


def test_download_file_retries_and_succeeds():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with (
            patch(
                "zelda_music_downloader.requests.get",
                side_effect=[
                    requests.exceptions.ConnectionError("timeout"),
                    _mock_response(200, [b"data"]),
                ],
            ) as mock_get,
            patch("zelda_music_downloader.time.sleep") as mock_sleep,
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is True
        assert filepath.read_bytes() == b"data"
        assert mock_get.call_count == 2
        mock_sleep.assert_called_once_with(2)


def test_download_file_non_200_does_not_retry():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with patch("zelda_music_downloader.requests.get") as mock_get:
            mock_get.return_value = _mock_response(404)
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert mock_get.call_count == 1


@pytest.mark.parametrize("status_code", [429, 503])
def test_download_file_retries_transient_errors(status_code):
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with (
            patch(
                "zelda_music_downloader.requests.get",
                side_effect=[
                    _mock_response(status_code),
                    _mock_response(200, [b"data"]),
                ],
            ) as mock_get,
            patch("zelda_music_downloader.time.sleep") as mock_sleep,
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is True
        assert filepath.read_bytes() == b"data"
        assert mock_get.call_count == 2
        mock_sleep.assert_called_once_with(2)


def test_download_file_gives_up_after_max_transient_errors():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with (
            patch(
                "zelda_music_downloader.requests.get",
                return_value=_mock_response(503),
            ) as mock_get,
            patch("zelda_music_downloader.time.sleep"),
        ):
            result = download_file("http://example.com/track.mp3", filepath)
        assert result is False
        assert not filepath.exists()
        assert mock_get.call_count == 3


def test_download_file_skips_empty_chunks():
    with tempfile.TemporaryDirectory() as tmp:
        filepath = Path(tmp) / "track.mp3"
        with patch("zelda_music_downloader.requests.get") as mock_get:
            mock_get.return_value = _mock_response(200, [b"real", b"", b"data"])
            download_file("http://example.com/track.mp3", filepath)
        assert filepath.read_bytes() == b"realdata"


def _mock_html_response(html):
    response = MagicMock()
    response.text = html
    return response


def _mock_error_response(status_code=403):
    response = MagicMock()
    response.status_code = status_code
    response.raise_for_status.side_effect = requests.HTTPError(
        f"{status_code} Error", response=response
    )
    return response


_BASE_URL = "https://zeldauniverse.net/media/music/"


def test_fetch_soup_retries_connection_errors():
    with (
        patch(
            "zelda_music_downloader.requests.get",
            side_effect=[
                requests.exceptions.ConnectionError("reset"),
                _mock_html_response("<html></html>"),
            ],
        ) as mock_get,
        patch("zelda_music_downloader.time.sleep") as mock_sleep,
    ):
        fetch_soup(_BASE_URL)
    assert mock_get.call_count == 2
    mock_sleep.assert_called_once_with(2)


def test_fetch_soup_retries_server_errors():
    with (
        patch(
            "zelda_music_downloader.requests.get",
            side_effect=[
                _mock_error_response(503),
                _mock_html_response("<html></html>"),
            ],
        ) as mock_get,
        patch("zelda_music_downloader.time.sleep"),
    ):
        fetch_soup(_BASE_URL)
    assert mock_get.call_count == 2


def test_fetch_soup_does_not_retry_client_errors():
    with (
        patch(
            "zelda_music_downloader.requests.get",
            return_value=_mock_error_response(403),
        ) as mock_get,
        pytest.raises(requests.HTTPError),
    ):
        fetch_soup(_BASE_URL)
    assert mock_get.call_count == 1


def test_fetch_soup_raises_after_max_retries():
    with (
        patch(
            "zelda_music_downloader.requests.get",
            side_effect=requests.exceptions.Timeout("slow"),
        ) as mock_get,
        patch("zelda_music_downloader.time.sleep"),
        pytest.raises(requests.exceptions.Timeout),
    ):
        fetch_soup(_BASE_URL)
    assert mock_get.call_count == 3


_ALBUM_PAGE_HTML = """
<html><body>
  <a href="https://zeldauniverse.net/media/music/">Music</a>
  <a href="https://zeldauniverse.net/media/music/ocarina-of-time/">Ocarina of Time</a>
  <a href="https://zeldauniverse.net/media/music/majoras-mask/">Majora's Mask</a>
  <a href="https://zeldauniverse.net/media/music/feed/">Feed</a>
  <a href="https://zeldauniverse.net/about/">About</a>
</body></html>
"""


def test_get_album_urls_returns_album_links():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_ALBUM_PAGE_HTML)
        urls = get_album_urls()
    assert "https://zeldauniverse.net/media/music/ocarina-of-time/" in urls
    assert "https://zeldauniverse.net/media/music/majoras-mask/" in urls


def test_get_album_urls_excludes_base_url():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_ALBUM_PAGE_HTML)
        urls = get_album_urls()
    assert _BASE_URL not in urls


def test_get_album_urls_excludes_unrelated_links():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_ALBUM_PAGE_HTML)
        urls = get_album_urls()
    assert "https://zeldauniverse.net/about/" not in urls


def test_get_album_urls_excludes_feed():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_ALBUM_PAGE_HTML)
        urls = get_album_urls()
    assert "https://zeldauniverse.net/media/music/feed/" not in urls


def test_get_album_urls_raises_on_http_error():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_error_response(403)
        with pytest.raises(requests.HTTPError):
            get_album_urls()


def test_get_album_urls_deduplicates_resolves_relative_and_filters_hosts():
    html = """
    <html><body>
      <a href="/media/music/">Base relative</a>
      <a href="https://zeldauniverse.net/media/music/#content">Base fragment</a>
      <a href="https://zeldauniverse.net/media/music/ocarina-of-time/">OoT img</a>
      <a href="https://zeldauniverse.net/media/music/ocarina-of-time/#top">OoT dup</a>
      <a href="/media/music/wind-waker/">Wind Waker</a>
      <a href="https://evil.example.com/media/music/fake/">Spoofed</a>
      <a href="https://zeldauniverse.net/media/music/feed">Feed no slash</a>
    </body></html>
    """
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(html)
        urls = get_album_urls()
    assert urls == [
        "https://zeldauniverse.net/media/music/ocarina-of-time/",
        "https://zeldauniverse.net/media/music/wind-waker/",
    ]


_TRACK_PAGE_HTML = """
<html><body>
  <a href="https://zeldauniverse.s3.amazonaws.com/oot/01%20Title%20Theme.mp3">Title Theme</a>
  <a href="https://zeldauniverse.s3.amazonaws.com/oot/02%20Kokiri%20Forest.mp3">Kokiri Forest</a>
  <a href="https://other.example.com/music/track.mp3">External</a>
  <a href="https://zeldauniverse.net/media/music/ocarina-of-time/">Back</a>
</body></html>
"""


def test_process_album_page_returns_mp3_links():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_TRACK_PAGE_HTML)
        links = process_album_page(
            "https://zeldauniverse.net/media/music/ocarina-of-time/"
        )
    urls = [url for url, _ in links]
    assert "https://zeldauniverse.s3.amazonaws.com/oot/01%20Title%20Theme.mp3" in urls
    assert "https://zeldauniverse.s3.amazonaws.com/oot/02%20Kokiri%20Forest.mp3" in urls


def test_process_album_page_decodes_filenames():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_TRACK_PAGE_HTML)
        links = process_album_page(
            "https://zeldauniverse.net/media/music/ocarina-of-time/"
        )
    filenames = [name for _, name in links]
    assert "01 Title Theme.mp3" in filenames
    assert "02 Kokiri Forest.mp3" in filenames


def test_process_album_page_excludes_other_domains():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_TRACK_PAGE_HTML)
        links = process_album_page(
            "https://zeldauniverse.net/media/music/ocarina-of-time/"
        )
    urls = [url for url, _ in links]
    assert "https://other.example.com/music/track.mp3" not in urls


def test_process_album_page_excludes_non_mp3():
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(_TRACK_PAGE_HTML)
        links = process_album_page(
            "https://zeldauniverse.net/media/music/ocarina-of-time/"
        )
    urls = [url for url, _ in links]
    assert "https://zeldauniverse.net/media/music/ocarina-of-time/" not in urls


def test_process_album_page_raises_on_http_error():
    with (
        patch("zelda_music_downloader.requests.get") as mock_get,
        patch("zelda_music_downloader.time.sleep"),
    ):
        mock_get.return_value = _mock_error_response(503)
        with pytest.raises(requests.HTTPError):
            process_album_page("https://zeldauniverse.net/media/music/ocarina-of-time/")


def test_process_album_page_rejects_spoofed_hosts_and_deduplicates():
    html = """
    <html><body>
      <a href="https://zeldauniverse.s3.amazonaws.com/oot/01%20Title.mp3">Play</a>
      <a href="https://zeldauniverse.s3.amazonaws.com/oot/01%20Title.mp3">Download</a>
      <a href="https://zeldauniverse.s3.amazonaws.com/oot/02%20Bonus.MP3?v=1">Bonus</a>
      <a href="https://evil.example.com/zeldauniverse.s3.amazonaws.com/bad.mp3">Path spoof</a>
      <a href="https://zeldauniverse.s3.amazonaws.com.evil.example.com/bad.mp3">Host spoof</a>
    </body></html>
    """
    with patch("zelda_music_downloader.requests.get") as mock_get:
        mock_get.return_value = _mock_html_response(html)
        links = process_album_page(
            "https://zeldauniverse.net/media/music/ocarina-of-time/"
        )
    assert links == [
        (
            "https://zeldauniverse.s3.amazonaws.com/oot/01%20Title.mp3",
            "01 Title.mp3",
        ),
        (
            "https://zeldauniverse.s3.amazonaws.com/oot/02%20Bonus.MP3?v=1",
            "02 Bonus.MP3",
        ),
    ]


_ALBUM_URL = "https://zeldauniverse.net/media/music/ocarina-of-time/"
_MP3_URL = "https://zeldauniverse.s3.amazonaws.com/oot/01.mp3"
_MP3_FILENAME = "01 Title Theme.mp3"
_MP3_TRACK = [(_MP3_URL, _MP3_FILENAME)]


def test_main_downloads_new_track():
    with (
        patch("zelda_music_downloader.get_album_urls", return_value=[_ALBUM_URL]),
        patch("zelda_music_downloader.process_album_page", return_value=_MP3_TRACK),
        patch("zelda_music_downloader.create_directory"),
        patch("pathlib.Path.exists", return_value=False),
        patch("zelda_music_downloader.download_file", return_value=True) as mock_dl,
    ):
        main()
    mock_dl.assert_called_once()
    assert mock_dl.call_args[0][0] == _MP3_URL


def test_main_skips_existing_track():
    with (
        patch("zelda_music_downloader.get_album_urls", return_value=[_ALBUM_URL]),
        patch("zelda_music_downloader.process_album_page", return_value=_MP3_TRACK),
        patch("zelda_music_downloader.create_directory"),
        patch("pathlib.Path.exists", return_value=True),
        patch("zelda_music_downloader.download_file", return_value=True) as mock_dl,
    ):
        main()
    mock_dl.assert_not_called()


def test_main_exits_when_album_list_fetch_fails():
    with (
        patch(
            "zelda_music_downloader.get_album_urls",
            side_effect=requests.exceptions.HTTPError("403 Error"),
        ),
        patch("zelda_music_downloader.create_directory"),
        pytest.raises(SystemExit, match="Failed to fetch album list"),
    ):
        main()


def test_main_continues_when_album_page_fetch_fails():
    other_album = "https://zeldauniverse.net/media/music/majoras-mask/"
    with (
        patch(
            "zelda_music_downloader.get_album_urls",
            return_value=[other_album, _ALBUM_URL],
        ),
        patch(
            "zelda_music_downloader.process_album_page",
            side_effect=[requests.exceptions.ConnectionError("timeout"), _MP3_TRACK],
        ),
        patch("zelda_music_downloader.create_directory"),
        patch("pathlib.Path.exists", return_value=False),
        patch("zelda_music_downloader.download_file", return_value=True) as mock_dl,
    ):
        main()
    mock_dl.assert_called_once()
    assert mock_dl.call_args[0][0] == _MP3_URL


def test_main_creates_base_directory():
    with (
        patch("zelda_music_downloader.get_album_urls", return_value=[_ALBUM_URL]),
        patch("zelda_music_downloader.process_album_page", return_value=_MP3_TRACK),
        patch("zelda_music_downloader.create_directory") as mock_mkdir,
        patch("pathlib.Path.exists", return_value=False),
        patch("zelda_music_downloader.download_file", return_value=True),
    ):
        main()
    dirs_created = [str(call[0][0]) for call in mock_mkdir.call_args_list]
    assert "zelda_music" in dirs_created


def test_main_skips_empty_album_dir_when_fetch_fails_or_empty():
    empty_album = "https://zeldauniverse.net/media/music/empty-page/"
    failed_album = "https://zeldauniverse.net/media/music/broken-page/"
    with (
        patch(
            "zelda_music_downloader.get_album_urls",
            return_value=[failed_album, empty_album],
        ),
        patch(
            "zelda_music_downloader.process_album_page",
            side_effect=[requests.exceptions.ConnectionError("timeout"), []],
        ),
        patch("zelda_music_downloader.create_directory") as mock_mkdir,
        patch("zelda_music_downloader.download_file") as mock_dl,
    ):
        main()
    dirs_created = [str(call[0][0]) for call in mock_mkdir.call_args_list]
    assert dirs_created == ["zelda_music"]
    mock_dl.assert_not_called()


def test_main_skips_traversal_album_and_track_names():
    traversal_album = "https://zeldauniverse.net/media/music/..%2F/"
    bad_tracks = [
        (_MP3_URL, ".."),
        (_MP3_URL, "???"),
        (_MP3_URL, _MP3_FILENAME),
    ]
    with (
        patch(
            "zelda_music_downloader.get_album_urls",
            return_value=[traversal_album, _ALBUM_URL],
        ),
        patch("zelda_music_downloader.process_album_page", return_value=bad_tracks),
        patch("zelda_music_downloader.create_directory") as mock_mkdir,
        patch("pathlib.Path.exists", return_value=False),
        patch("zelda_music_downloader.download_file", return_value=True) as mock_dl,
    ):
        main()
    dirs_created = [str(call[0][0]) for call in mock_mkdir.call_args_list]
    assert dirs_created == ["zelda_music", str(Path("zelda_music") / "Ocarina Of Time")]
    mock_dl.assert_called_once()
    assert mock_dl.call_args[0][1] == (
        Path("zelda_music") / "Ocarina Of Time" / _MP3_FILENAME
    )


def test_main_unquotes_album_name():
    encoded_album = "https://zeldauniverse.net/media/music/link%27s-awakening/"
    with (
        patch("zelda_music_downloader.get_album_urls", return_value=[encoded_album]),
        patch("zelda_music_downloader.process_album_page", return_value=_MP3_TRACK),
        patch("zelda_music_downloader.create_directory") as mock_mkdir,
        patch("pathlib.Path.exists", return_value=False),
        patch("zelda_music_downloader.download_file", return_value=True),
    ):
        main()
    dirs_created = [str(call[0][0]) for call in mock_mkdir.call_args_list]
    assert str(Path("zelda_music") / "Link'S Awakening") in dirs_created
