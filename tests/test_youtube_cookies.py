"""Устаревшие cookies браузера: скачивание повторяется без них. Вместо yt-dlp — подставной скрипт, без сети."""

import sys
import textwrap

import pytest

import youtube

FAKE_YTDLP = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    args = sys.argv[1:]
    with open(Path(__file__).with_suffix(".calls"), "a") as log:
        log.write(" ".join(args) + "\\n")
    if "--cookies-from-browser" in args:
        print("WARNING: [youtube] The provided YouTube account cookies are no longer valid.")
        print("ERROR: unable to download video data: HTTP Error 403: Forbidden")
        sys.exit(1)
    out = args[args.index("-o") + 1].replace("%(ext)s", "webm")
    Path(out).write_bytes(b"audio")
    print("[download] 100% of 1MiB")
    """
)


@pytest.fixture
def fake_ytdlp(tmp_path, monkeypatch):
    script = tmp_path / "yt_dlp_fake.py"
    script.write_text(FAKE_YTDLP)
    monkeypatch.setattr(youtube, "ytdlp_command", lambda: [sys.executable, str(script)])
    return script.with_suffix(".calls")


def test_stale_browser_cookies_retry_without_them(tmp_path, fake_ytdlp):
    res = youtube.download(
        "https://www.youtube.com/watch?v=uDRLW748j68",
        tmp_path / "lib",
        extra_args=["--cookies-from-browser", "firefox"],
    )
    assert res["audio"].is_file()
    assert res["cookies"] == "stale"
    calls = fake_ytdlp.read_text().splitlines()
    assert len(calls) == 2 and "--cookies-from-browser" not in calls[1]


def test_download_without_cookie_args_does_not_retry(tmp_path, fake_ytdlp):
    res = youtube.download("https://www.youtube.com/watch?v=uDRLW748j68", tmp_path / "lib", extra_args=["--no-mtime"])
    assert res["cookies"] == "as_configured"
    assert len(fake_ytdlp.read_text().splitlines()) == 1


def test_without_cookies_keeps_other_args():
    args = ["--cookies-from-browser", "firefox", "--no-mtime", "--cookies=c.txt", "--cookies", "c.txt", "-4"]
    assert youtube.without_cookies(args) == ["--no-mtime", "-4"]
