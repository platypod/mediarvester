"""GET /api/extension/download -- the cookies-sync browser extension as a zip,
configured for this server (see services/extension_bundle.py)."""

from os import environ
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response

from services import extension_bundle

router = APIRouter(prefix="/api/extension", tags=["extension"])


def public_origin(request: Request) -> str:
    """The origin users reach this server at: PUBLIC_URL if set, else what
    the reverse proxy forwarded (Traefik sets X-Forwarded-Proto/Host), else
    the request itself."""
    if url := environ.get("PUBLIC_URL"):
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{proto}://{host.split(',')[0].strip()}"


@router.get("/download")
async def download_extension(request: Request):
    version = environ.get("VERSION", "dev")
    data = extension_bundle.build_zip(public_origin(request), version)
    name = f"mediarvester-cookies-{extension_bundle.manifest_version(version)}.zip"
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )
