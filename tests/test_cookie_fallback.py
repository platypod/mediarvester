"""YouTube is tried without cookies first; the owner's login only comes in
when YouTube asks for one (services/downloader.py COOKIE_FALLBACK_KINDS)."""

import pytest

import services.downloader as downloader_module
import services.poller as poller_module
from services.downloader import Downloader, _flat_extract_info, cookies_up_front

VIDEO = "https://www.youtube.com/watch?v=abc"


class FakeYDL:
    """`outcomes` is consumed one per YoutubeDL instance: "ok", or an error
    message yt-dlp would log before returning None (ignoreerrors)."""

    outcomes: list[str] = []
    calls: list[dict] = []

    def __init__(self, opts):
        self.opts = opts
        FakeYDL.calls.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=True):
        outcome = FakeYDL.outcomes.pop(0) if FakeYDL.outcomes else "ok"
        if outcome == "ok":
            return {"id": "abc", "title": "t", "extractor": "youtube"}
        if "logger" in self.opts:
            self.opts["logger"].error(outcome)
        return None


@pytest.fixture(autouse=True)
def _fakes(tmp_path, monkeypatch):
    FakeYDL.outcomes, FakeYDL.calls = [], []
    monkeypatch.setattr(downloader_module.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(downloader_module, "COOKIES_ROOT", str(tmp_path))
    monkeypatch.delenv("YT_DLP_COOKIES_PATH", raising=False)
    (tmp_path / "reivi.txt").write_text("# Netscape HTTP Cookie File\n")


def _run(url=VIDEO, owner="reivi"):
    scheduled = []
    d = Downloader()

    def schedule(coro):
        scheduled.append(coro.__qualname__.split(".")[-1])
        coro.close()

    d._schedule = schedule
    d._run(1, url, owner)
    return scheduled


def _used_cookies():
    return ["cookiefile" in c for c in FakeYDL.calls]


def test_cookies_are_not_sent_when_the_anonymous_attempt_works():
    assert "_on_success" in _run()
    assert _used_cookies() == [False]


def test_a_login_wall_retries_at_once_with_cookies():
    FakeYDL.outcomes = ["ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate"]
    assert "_on_success" in _run()
    assert _used_cookies() == [False, True]


def test_a_private_video_also_tries_the_owners_login():
    FakeYDL.outcomes = ["ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "same"]
    assert "_on_error" in _run()
    assert _used_cookies() == [False, True]


def test_other_failures_do_not_bring_cookies_in():
    FakeYDL.outcomes = ["ERROR: [youtube] abc: Requested format is not available"]
    assert "_on_error" in _run()
    assert _used_cookies() == [False]


def test_owner_without_cookies_makes_a_single_attempt():
    FakeYDL.outcomes = ["ERROR: [youtube] abc: Sign in to confirm your age"]
    assert "_on_error" in _run(owner="nobody")
    assert _used_cookies() == [False]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/p/xyz/",
        "https://x.com/someone/status/1",
        "https://www.youtube.com/playlist?list=PL1",
    ],
)
def test_other_sites_and_collections_use_cookies_up_front(url):
    assert cookies_up_front(url)
    _run(url)
    # The download itself (a collection is listed anonymously first).
    downloads = [c for c in FakeYDL.calls if "progress_hooks" in c]
    assert len(downloads) == 1 and "cookiefile" in downloads[0]


def test_single_youtube_video_is_not_cookies_up_front():
    assert not cookies_up_front(VIDEO)


def test_flat_lookup_is_anonymous_then_falls_back_when_empty():
    FakeYDL.outcomes = ["nothing"]
    assert _flat_extract_info(VIDEO, "reivi")["id"] == "abc"
    assert _used_cookies() == [False, True]


def test_flat_lookup_of_a_youtube_collection_is_anonymous_too():
    _flat_extract_info("https://www.youtube.com/playlist?list=PL1", "reivi")
    assert _used_cookies() == [False]


# --- poller ------------------------------------------------------------------


class _FakeSpan:
    def set_attribute(self, *a):
        pass


async def _async_noop(*a, **kw):
    return None


async def _poll(session, make_source, monkeypatch, results):
    source = await make_source(session, url="https://www.youtube.com/@Creator", owner="reivi")
    seen = []

    def fake_scan(url, include_shorts, cutoff_ts, cookies):
        seen.append(cookies is not None)
        return results.pop(0)

    monkeypatch.setattr(poller_module, "_label_source", _async_noop)
    monkeypatch.setattr(poller_module, "_new_entries_since", fake_scan)
    monkeypatch.setattr(poller_module.downloader, "enqueue", lambda *a, **kw: None)
    await poller_module._poll_source(source.id, _FakeSpan())
    await session.refresh(source)
    return seen, source


async def test_poll_scans_youtube_anonymously(session, make_source, monkeypatch):
    seen, source = await _poll(session, make_source, monkeypatch, [([], None)])
    assert seen == [False] and source.last_poll_error is None


async def test_poll_falls_back_to_cookies_when_the_anonymous_scan_fails(session, make_source, monkeypatch):
    seen, source = await _poll(session, make_source, monkeypatch, [([], "This playlist is private"), ([], None)])
    assert seen == [False, True] and source.last_poll_error is None


def test_a_bot_check_also_retries_with_cookies():
    FakeYDL.outcomes = ["ERROR: [youtube] abc: Sign in to confirm you're not a bot. Use --cookies-from-browser"]
    assert "_on_success" in _run()
    assert _used_cookies() == [False, True]
