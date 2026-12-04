"""services/extension_bundle.py + GET /api/extension/download."""

import io
import json
import zipfile

import httpx
import pytest
from fastapi import FastAPI

from api.extension import router as extension_router
from services import extension_bundle as bundle
from services.cookies_health import KEEP_DOMAINS


def test_repo_files_are_the_dev_rendering():
    # The repo folder loads unpacked as-is for development; if this fails,
    # re-render them (see the module docstring) after changing
    # cookies_health.KEEP_DOMAINS/SITES or the manifest.
    assert (bundle.EXTENSION_DIR / "config.js").read_text() == bundle.render_config(bundle.DEV_ORIGIN)
    assert (bundle.EXTENSION_DIR / "manifest.json").read_text() == bundle.render_manifest(bundle.DEV_ORIGIN, "dev")


@pytest.mark.parametrize(
    "version,expected",
    [("v1.16.1", "1.16.1"), ("1.2.3", "1.2.3"), ("dev", "0.0.0"), (None, "0.0.0"), ("v1.2.3-rc1", "0.0.0")],
)
def test_manifest_version(version, expected):
    assert bundle.manifest_version(version) == expected


def _unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def test_zip_is_one_folder_configured_for_the_server():
    files = _unzip(bundle.build_zip("https://mediarvester.example.org", "v1.17.0"))
    assert all(name.startswith("mediarvester-cookies/") for name in files)
    for required in ("manifest.json", "config.js", "background.js", "cookies.js", "popup.html",
                     "popup.js", "INSTALL.md", "img/128.png"):
        assert f"mediarvester-cookies/{required}" in files
    manifest = json.loads(files["mediarvester-cookies/manifest.json"])
    assert manifest["version"] == "1.17.0"
    assert manifest["host_permissions"][-1] == "https://mediarvester.example.org/*"
    assert "http://localhost:8080/*" not in manifest["host_permissions"]
    config = files["mediarvester-cookies/config.js"].decode()
    assert '"server": "https://mediarvester.example.org"' in config
    for domain in KEEP_DOMAINS:
        assert f"*://*.{domain}/*" in manifest["host_permissions"] and f'"{domain}"' in config


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(extension_router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal:8080") as c:
        yield c


async def test_download_uses_the_forwarded_origin(client, monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.setenv("VERSION", "v1.17.0")
    r = await client.get(
        "/api/extension/download",
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "mediarvester.example.org"},
    )
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="mediarvester-cookies-1.17.0.zip"' in r.headers["content-disposition"]
    config = _unzip(r.content)["mediarvester-cookies/config.js"].decode()
    assert '"server": "https://mediarvester.example.org"' in config


async def test_public_url_overrides_the_request(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://media.example.org/some/path")
    r = await client.get("/api/extension/download")
    assert '"server": "https://media.example.org"' in _unzip(r.content)["mediarvester-cookies/config.js"].decode()


async def test_without_a_proxy_the_request_origin_is_used(client, monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    r = await client.get("/api/extension/download")
    assert '"server": "http://internal:8080"' in _unzip(r.content)["mediarvester-cookies/config.js"].decode()
