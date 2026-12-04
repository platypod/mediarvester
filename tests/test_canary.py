"""services/canary.py -- probe outcomes, cookie handling, and what reads them."""

import httpx
import pytest
from fastapi import FastAPI

from api.settings import router as settings_router
from services import canary
from services.service_status import compute_service_status

LOGIN = (
    "# Netscape HTTP Cookie File\n"
    ".youtube.com\tTRUE\t/\tTRUE\t0\tLOGIN_INFO\tx\n"
    ".youtube.com\tTRUE\t/\tTRUE\t0\tSAPISID\ty\n"
)


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL; `behaviour` decides what a probe sees."""

    behaviour = "data"
    seen_opts: list[dict] = []

    def __init__(self, opts):
        self.opts = opts
        FakeYDL.seen_opts.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    side_effect = None

    def extract_info(self, url, download=True):
        with_cookies = "cookiefile" in self.opts
        if FakeYDL.side_effect and with_cookies:
            FakeYDL.side_effect()
        if FakeYDL.behaviour == "refresh" and with_cookies:
            # YouTube refreshed a session cookie; still a login.
            with open(self.opts["cookiefile"], "a") as f:
                f.write(".youtube.com\tTRUE\t/\tTRUE\t0\t__Secure-1PSIDTS\tfresh\n")
        if FakeYDL.behaviour in ("data", "refresh"):
            for hook in self.opts["progress_hooks"]:
                hook({"status": "downloading", "downloaded_bytes": canary.CANARY_PROBE_BYTES})
        elif FakeYDL.behaviour == "403":
            raise Exception("ERROR: unable to download video data: HTTP Error 403: Forbidden")
        elif FakeYDL.behaviour == "rotate":
            # yt-dlp saves the jar back to the cookies file on exit.
            with open(self.opts["cookiefile"], "w") as f:
                f.write("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSAPISID\ty\n")
            for hook in self.opts["progress_hooks"]:
                hook({"status": "downloading", "downloaded_bytes": canary.CANARY_PROBE_BYTES})
        elif FakeYDL.behaviour == "silent":
            self.opts["logger"].error("ERROR: Requested format is not available")
        return {}


@pytest.fixture(autouse=True)
def _fake_ytdlp(monkeypatch):
    FakeYDL.behaviour = "data"
    FakeYDL.seen_opts = []
    monkeypatch.setattr(canary.yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(canary, "CANARY_URLS", ["https://www.youtube.com/watch?v=aqz-KE-bpKQ"])
    canary._results.clear()
    yield
    canary._results.clear()


def test_probe_stops_once_data_flows(tmp_path):
    result = canary.probe("u", None, str(tmp_path))
    assert result.ok and result.bytes == canary.CANARY_PROBE_BYTES


def test_probe_classifies_a_403(tmp_path):
    FakeYDL.behaviour = "403"
    result = canary.probe("u", None, str(tmp_path))
    assert not result.ok and result.kind == "forbidden"


def test_probe_uses_logged_error_when_ytdlp_swallows_it(tmp_path):
    FakeYDL.behaviour = "silent"
    result = canary.probe("u", None, str(tmp_path))
    assert not result.ok and result.kind == "formats_missing"


def test_probe_uses_download_options_without_a_client_pin(tmp_path):
    canary.probe("u", None, str(tmp_path))
    opts = FakeYDL.seen_opts[-1]
    assert opts["format"] == "bv*+ba"
    assert opts["js_runtimes"] == {"node": {}}
    assert "extractor_args" not in opts


def test_run_once_probes_anonymously_and_per_owner(tmp_path):
    (tmp_path / "reivi.txt").write_text(LOGIN)
    results = canary.run_once(str(tmp_path))
    assert set(results) == {"anonymous", "reivi"}
    assert results["anonymous"].logged_in_before is None
    assert results["reivi"].ok and results["reivi"].logged_in_before and results["reivi"].logged_in_after


def test_run_once_does_not_save_a_jar_that_is_no_longer_a_login(tmp_path):
    (tmp_path / "reivi.txt").write_text(LOGIN)
    FakeYDL.behaviour = "rotate"
    results = canary.run_once(str(tmp_path))
    assert (tmp_path / "reivi.txt").read_text() == LOGIN
    # ...but the rotation itself is detected on the copy.
    assert results["reivi"].logged_in_before is True and results["reivi"].logged_in_after is False


def test_failing_kind(tmp_path):
    assert canary.failing_kind() is None
    FakeYDL.behaviour = "403"
    canary.run_once(str(tmp_path))
    assert canary.failing_kind().value == "forbidden"


async def test_failing_canary_alone_marks_service_degraded(session, tmp_path):
    FakeYDL.behaviour = "403"
    canary.run_once(str(tmp_path))
    status = await compute_service_status(session)
    assert status["degraded"] is True
    assert status["recent_failures"] == 0
    assert status["canary"]["ok"] is False and status["canary"]["kind"] == "forbidden"
    assert status["detected_since"] == status["canary"]["checked_at"]


async def test_healthy_canary_is_not_degraded(session, tmp_path):
    canary.run_once(str(tmp_path))
    status = await compute_service_status(session)
    assert status["degraded"] is False and status["canary"]["ok"] is True


@pytest.fixture
async def settings_client(tmp_path, monkeypatch):
    import api.settings as settings_module

    monkeypatch.setattr(settings_module, "COOKIES_ROOT", str(tmp_path))
    app = FastAPI()
    app.include_router(settings_router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_cookies_status_reports_login_and_last_check(settings_client, tmp_path):
    (tmp_path / "reivi.txt").write_text(LOGIN)
    canary.run_once(str(tmp_path))
    body = (await settings_client.get("/api/settings/cookies", headers={"Remote-User": "reivi"})).json()
    assert body["has_cookies"] and body["logged_in"] is True
    assert body["last_check"]["ok"] is True and body["last_check"]["logged_in_after"] is True


async def test_cookies_status_flags_a_file_that_is_not_a_login(settings_client, tmp_path):
    (tmp_path / "reivi.txt").write_text("# Netscape HTTP Cookie File\n")
    body = (await settings_client.get("/api/settings/cookies", headers={"Remote-User": "reivi"})).json()
    assert body["has_cookies"] and body["logged_in"] is False and body["last_check"] is None


async def test_service_status_endpoint_includes_canary(settings_client):
    body = (await settings_client.get("/api/settings/service-status")).json()
    assert body["canary"] == {"ok": None, "checked_at": None, "kind": None}


# --- per-owner health, upload filtering ---------------------------------------

def _gauge_values():
    return {o.attributes["owner"]: o.value for o in canary._observe_cookies_health(None)}


def test_cookies_health_is_reported_per_owner(tmp_path):
    (tmp_path / "pittinic.txt").write_text(LOGIN)
    (tmp_path / "reivi.txt").write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tVISITOR_INFO1_LIVE\tz\n")
    canary.run_once(str(tmp_path))
    # reivi's file is not a login; that must not hide pittinic's state.
    assert _gauge_values() == {"pittinic": 1, "reivi": 0}


def test_owner_without_youtube_cookies_is_not_probed(tmp_path):
    (tmp_path / "reivi.txt").write_text("# Netscape HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tz\n")
    assert set(canary.run_once(str(tmp_path))) == {"anonymous"}
    assert _gauge_values() == {}


async def test_upload_keeps_only_supported_sites(settings_client, tmp_path):
    content = LOGIN + ".bank.example\tTRUE\t/\tTRUE\t0\tsession\tsecret\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tz\n"
    r = await settings_client.post(
        "/api/settings/cookies", headers={"Remote-User": "reivi"}, files={"file": ("cookies.txt", content)}
    )
    assert r.status_code == 200
    body = r.json()
    assert (body["kept"], body["dropped"], body["dropped_domains"]) == (3, 1, ["bank.example"])
    assert body["sites"] == {"youtube": True, "instagram": True}
    assert body["logged_in"] is True
    stored = (tmp_path / "reivi.txt").read_text()
    assert "bank.example" not in stored and "secret" not in stored


async def test_upload_with_nothing_to_keep_is_refused(settings_client, tmp_path):
    content = "# Netscape HTTP Cookie File\n.bank.example\tTRUE\t/\tTRUE\t0\tsession\tsecret\n"
    r = await settings_client.post(
        "/api/settings/cookies", headers={"Remote-User": "reivi"}, files={"file": ("cookies.txt", content)}
    )
    assert r.status_code == 400
    assert not (tmp_path / "reivi.txt").exists()


async def test_instagram_only_file_is_not_reported_as_a_broken_youtube_login(settings_client, tmp_path):
    (tmp_path / "reivi.txt").write_text("# Netscape HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tz\n")
    body = (await settings_client.get("/api/settings/cookies", headers={"Remote-User": "reivi"})).json()
    assert body["logged_in"] is None and body["sites"] == {"instagram": True}


# --- refreshed cookies are saved back --------------------------------------------

def test_refreshed_cookies_are_written_back_keeping_the_mtime(tmp_path):
    import os

    owner = tmp_path / "reivi.txt"
    owner.write_text(LOGIN)
    os.utime(owner, (1_700_000_000, 1_700_000_000))
    FakeYDL.behaviour = "refresh"
    results = canary.run_once(str(tmp_path))
    assert results["anonymous"].ok and results["reivi"].ok and results["reivi"].logged_in_after
    assert "__Secure-1PSIDTS\tfresh" in owner.read_text()
    assert owner.stat().st_mtime == 1_700_000_000
    assert [p.name for p in tmp_path.iterdir()] == ["reivi.txt"]  # no temp file left


def test_a_file_rewritten_during_the_probe_wins(tmp_path, monkeypatch):
    owner = tmp_path / "reivi.txt"
    owner.write_text(LOGIN)
    uploaded = LOGIN + ".youtube.com\tTRUE\t/\tTRUE\t0\tNEW\tupload\n"
    FakeYDL.behaviour = "refresh"
    monkeypatch.setattr(FakeYDL, "side_effect", lambda: owner.write_text(uploaded))
    canary.run_once(str(tmp_path))
    assert owner.read_text() == uploaded


async def test_merge_upload_keeps_sites_the_upload_does_not_cover(settings_client, tmp_path):
    (tmp_path / "reivi.txt").write_text(LOGIN + ".x.com\tTRUE\t/\tTRUE\t0\tauth_token\tkeep\n")
    content = "# Netscape HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\tnew\n"
    r = await settings_client.post(
        "/api/settings/cookies?merge=true", headers={"Remote-User": "reivi"}, files={"file": ("cookies.txt", content)}
    )
    assert r.json()["sites"] == {"youtube": True, "instagram": True, "x": True}
    # Without merge, the same upload replaces the file.
    r = await settings_client.post(
        "/api/settings/cookies", headers={"Remote-User": "reivi"}, files={"file": ("cookies.txt", content)}
    )
    assert r.json()["sites"] == {"instagram": True}
