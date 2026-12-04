import os
from datetime import datetime
from os import environ
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_user, is_admin
from db import get_session
from services import canary, cookies_health, jellyfin
from services.downloader import COOKIES_ROOT
from services.service_status import compute_service_status

router = APIRouter(prefix="/api/settings", tags=["settings"])

GITHUB_URL = "https://github.com/platypod/mediarvester"


class MeRead(BaseModel):
    user: str
    is_admin: bool
    jellyfin_enabled: bool


class VersionInfo(BaseModel):
    version: str
    github_url: str


@router.get("/version", response_model=VersionInfo)
async def get_version():
    return {"version": environ.get("VERSION", "dev"), "github_url": GITHUB_URL}


class CookiesCheck(BaseModel):
    """The latest canary probe made with this owner's cookies."""

    ok: bool
    checked_at: datetime
    # Still a login after talking to YouTube? False = YouTube rotated it.
    logged_in_after: bool | None
    kind: str | None


class CookiesStatus(BaseModel):
    has_cookies: bool
    uploaded_at: datetime | None
    # Is the file a logged-in YouTube session (LOGIN_INFO + SAPISID)? None
    # without a file. Re-read on every request: yt-dlp rewrites the file
    # after each download, so this can change without any upload.
    logged_in: bool | None = None
    # {site: logged in?} for each site the file holds cookies for
    # (youtube, instagram, x) -- see services/cookies_health.py.
    sites: dict[str, bool] = {}
    last_check: CookiesCheck | None = None


class CookiesUpload(CookiesStatus):
    """What an upload kept: only KEEP_DOMAINS' cookies are written to disk."""

    kept: int
    dropped: int
    # Registrable domains whose cookies were dropped -- never names or values.
    dropped_domains: list[str]


def _cookies_status(user: str) -> dict:
    path = Path(COOKIES_ROOT) / f"{user}.txt"
    if not path.exists():
        return {"has_cookies": False, "uploaded_at": None}
    status = {
        "has_cookies": True,
        "uploaded_at": datetime.fromtimestamp(path.stat().st_mtime),
    }
    try:
        sites = cookies_health.site_logins(path.read_text(errors="replace"))
    except OSError:
        sites = {}
    status["sites"] = sites
    # None when the file only holds other sites' cookies (an Instagram/X-only
    # upload is not a broken YouTube login); False when it holds nothing usable.
    status["logged_in"] = sites.get("youtube", None if sites else False)
    result = canary.latest(user)
    if result:
        failed = next((p for p in result.probes if not p.ok), None)
        status["last_check"] = {
            "ok": result.ok,
            "checked_at": result.checked_at,
            "logged_in_after": result.logged_in_after,
            "kind": failed.kind if failed else None,
        }
    return status


@router.get("/me", response_model=MeRead)
async def get_me(user: str = Depends(get_current_user), admin: bool = Depends(is_admin)):
    return {"user": user, "is_admin": admin, "jellyfin_enabled": jellyfin.enabled()}


@router.get("/cookies", response_model=CookiesStatus)
async def get_cookies_status(user: str = Depends(get_current_user)):
    return _cookies_status(user)


@router.post("/cookies", response_model=CookiesUpload)
async def upload_cookies(
    file: UploadFile,
    merge: bool = False,
    user: str = Depends(get_current_user),
):
    """Replace the owner's cookies file -- or, with `merge=true` (the browser
    extension), replace only the sites the upload covers and keep the rest
    (see cookies_health.merge_text)."""
    if not file.filename or not file.filename.endswith(".txt"):
        raise HTTPException(status_code=400, detail="Please upload a .txt cookies file.")

    content = (await file.read()).decode("utf-8", errors="replace")
    # Basic sanity check — Netscape cookie files start with a comment
    if not content.strip().startswith("#"):
        raise HTTPException(
            status_code=400,
            detail="File doesn't look like a Netscape cookies file.",
        )

    # Browser exporters dump every site by default; only the sites
    # mediarvester downloads from are ever written to disk.
    filtered = cookies_health.filter_text(content)
    if not filtered.kept:
        raise HTTPException(
            status_code=400,
            detail="No YouTube, Google, Instagram or X cookies in this file -- nothing to keep.",
        )

    os.makedirs(COOKIES_ROOT, exist_ok=True)
    path = Path(COOKIES_ROOT) / f"{user}.txt"
    text = filtered.text
    if merge and path.exists():
        text = cookies_health.merge_text(path.read_text(errors="replace"), text)
    path.write_text(text)
    return {
        **_cookies_status(user),
        "kept": filtered.kept,
        "dropped": filtered.dropped,
        "dropped_domains": list(filtered.dropped_domains),
    }


class CanaryStatus(BaseModel):
    # None until the first canary run after startup.
    ok: bool | None
    checked_at: datetime | None
    kind: str | None


class ServiceStatus(BaseModel):
    degraded: bool
    detected_since: datetime | None
    recent_failures: int
    canary: CanaryStatus


@router.get("/service-status", response_model=ServiceStatus)
async def get_service_status(session: AsyncSession = Depends(get_session)):
    return await compute_service_status(session)
