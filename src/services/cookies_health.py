"""What a cookies file holds, what to keep of it, and is it still a login.

Login tests, per site:

- YouTube mirrors yt-dlp's own test (extractor/youtube/_base.py
  `_has_auth_cookies`): LOGIN_INFO plus one of the SAPISID cookies. YouTube
  clears LOGIN_INFO when it rotates a session, and yt-dlp writes the cookie jar
  back into the same file after every run -- so a file that was fine on upload
  can silently stop being a login (2026-11-21: reivi's re-uploaded file was
  not a login at all).
- Instagram: `sessionid`. X/Twitter: `auth_token`.

Filtering: browser exporters dump *every* site's cookies by default, and on
2026-12-04 an owner's upload carried a bank's session cookies onto the NAS.
Only the sites in KEEP_DOMAINS are ever written to disk (`filter_text`), on
upload and once more at startup for files uploaded before this existed.
"""

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

# Registrable domains whose cookies are kept, subdomains included.
KEEP_DOMAINS = ("youtube.com", "google.com", "instagram.com", "twitter.com", "x.com")

_HTTPONLY = "#HttpOnly_"
_SID_COOKIES = frozenset({"SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID"})


@dataclass(frozen=True)
class Site:
    name: str
    domains: tuple[str, ...]
    # The file is a login for this site when all of `required` and at least
    # one of `any_of` (if set) are present and unexpired.
    required: frozenset[str]
    any_of: frozenset[str] = frozenset()
    # Kept/sent/replaced together with the site's own domains, but not part
    # of its login test (google.com for YouTube).
    companions: tuple[str, ...] = ()


SITES = (
    Site("youtube", ("youtube.com",), frozenset({"LOGIN_INFO"}), _SID_COOKIES, ("google.com",)),
    Site("instagram", ("instagram.com",), frozenset({"sessionid"})),
    Site("x", ("x.com", "twitter.com"), frozenset({"auth_token"})),
)


@dataclass(frozen=True)
class _Cookie:
    domain: str
    name: str
    expires: int


def _domain_matches(domain: str, registrable: str) -> bool:
    domain = domain.lstrip(".").lower()
    return domain == registrable or domain.endswith("." + registrable)


def _parse_line(line: str) -> _Cookie | None:
    """A Netscape cookie line, or None for comments/blank/malformed lines.
    "#HttpOnly_" starts a real cookie line, not a comment."""
    if line.startswith(_HTTPONLY):
        line = line[len(_HTTPONLY):]
    elif not line.strip() or line.startswith("#"):
        return None
    fields = line.split("\t")
    if len(fields) < 7:
        return None
    try:
        expires = int(fields[4])
    except ValueError:
        return None
    return _Cookie(domain=fields[0], name=fields[5], expires=expires)


def _live_names(text: str, domains: tuple[str, ...], now: float | None = None) -> set[str]:
    now = time.time() if now is None else now
    names = set()
    for line in text.splitlines():
        cookie = _parse_line(line)
        if not cookie or not any(_domain_matches(cookie.domain, d) for d in domains):
            continue
        # 0 = session cookie: valid as far as the file can tell.
        if cookie.expires and cookie.expires < now:
            continue
        names.add(cookie.name)
    return names


def site_logins(text: str, now: float | None = None) -> dict[str, bool]:
    """{site: logged in?} for every site the file has any live cookie for."""
    result = {}
    for site in SITES:
        names = _live_names(text, site.domains, now)
        if not names:
            continue
        result[site.name] = site.required <= names and (not site.any_of or bool(names & site.any_of))
    return result


def youtube_cookie_names(text: str, now: float | None = None) -> set[str]:
    """Names of unexpired YouTube cookies in a Netscape cookies file."""
    return _live_names(text, ("youtube.com",), now)


def is_logged_in_text(text: str, now: float | None = None) -> bool:
    return site_logins(text, now).get("youtube", False)


def is_logged_in(path: str | Path) -> bool:
    try:
        return is_logged_in_text(Path(path).read_text(errors="replace"))
    except OSError:
        return False


@dataclass(frozen=True)
class Filtered:
    text: str
    kept: int
    dropped: int
    # Registrable domains of what was dropped (never names or values).
    dropped_domains: tuple[str, ...]


def filter_text(text: str) -> Filtered:
    """Keep header/comment lines and cookies of KEEP_DOMAINS; drop the rest."""
    lines, kept, dropped, dropped_domains = [], 0, 0, set()
    for line in text.splitlines():
        cookie = _parse_line(line)
        if cookie is None:
            # Keep the "# Netscape HTTP Cookie File" header and blank lines;
            # anything malformed that *looks* like data is dropped below.
            if line.startswith("#") or not line.strip():
                lines.append(line)
            else:
                dropped += 1
            continue
        if any(_domain_matches(cookie.domain, d) for d in KEEP_DOMAINS):
            lines.append(line)
            kept += 1
        else:
            dropped += 1
            dropped_domains.add(_registrable(cookie.domain))
    return Filtered("\n".join(lines) + "\n", kept, dropped, tuple(sorted(dropped_domains)))


def _registrable(domain: str) -> str:
    return ".".join(domain.lstrip(".").lower().split(".")[-2:])


def merge_text(existing: str, uploaded: str) -> str:
    """`uploaded` replaces `existing` only for the sites it covers.

    A site is covered when the upload holds any cookie for it (its companions
    go with it); any other kept domain in the upload is covered on its own.
    Everything else in `existing` stays -- the browser extension only sends
    the sites its browser is logged in to, so a site logged out there keeps
    the working login mediarvester already has. Both sides are filtered.
    """
    up = filter_text(uploaded)
    covered: set[str] = set()
    for line in up.text.splitlines():
        cookie = _parse_line(line)
        if not cookie:
            continue
        site = next((s for s in SITES if any(_domain_matches(cookie.domain, d) for d in s.domains)), None)
        covered.update((*site.domains, *site.companions) if site else (_registrable(cookie.domain),))

    def is_covered(cookie: _Cookie) -> bool:
        return any(_domain_matches(cookie.domain, d) for d in covered)

    kept_lines = []
    for line in filter_text(existing).text.splitlines():
        cookie = _parse_line(line)
        if cookie and not is_covered(cookie):
            kept_lines.append(line)
    uploaded_lines = [line for line in up.text.splitlines() if _parse_line(line)]
    header = ["# Netscape HTTP Cookie File", ""]
    return "\n".join(header + kept_lines + uploaded_lines) + "\n"


def sanitize_dir(root: str | Path) -> dict[str, int]:
    """Filter every `*.txt` under `root` in place; {file stem: cookies dropped}.
    Run at startup so files uploaded before filtering existed are cleaned too."""
    result = {}
    root = Path(root)
    if not root.is_dir():
        return result
    for path in sorted(root.glob("*.txt")):
        try:
            filtered = filter_text(path.read_text(errors="replace"))
        except OSError:
            continue
        if filtered.dropped:
            # Keep the mtime: the Cookies page shows it as "uploaded at".
            stat = path.stat()
            path.write_text(filtered.text)
            os.utime(path, (stat.st_atime, stat.st_mtime))
            result[path.stem] = filtered.dropped
    return result


def write_back(path: str | Path, refreshed: str, snapshot: str) -> str:
    """Save a cookie jar yt-dlp refreshed on a *copy* of `path` back into it.

    YouTube refreshes session cookies (__Secure-*PSIDTS and friends) as they
    are used, and can retire the old values; a refresh that only ever lands
    in a throwaway copy leaves the owner's file holding values YouTube is
    moving away from. The canary probed with a copy every few hours and threw
    the refreshed jar away -- one owner's file stopped working 2026-11-28.

    Only written when the refreshed jar is still a YouTube login (never
    replace a working file with a rotated-out one), and only when `path` still
    holds `snapshot` -- a download or an upload that rewrote it meanwhile
    wins. Atomic (temp file + rename) and keeps the mtime the Cookies page
    shows as "uploaded at". Returns what happened: "written", "unchanged",
    "not_logged_in" or "changed_meanwhile".
    """
    path = Path(path)
    if not is_logged_in_text(refreshed):
        return "not_logged_in"
    text = filter_text(refreshed).text
    try:
        current = path.read_text(errors="replace")
        stat = path.stat()
    except OSError:
        return "changed_meanwhile"
    if current != snapshot:
        return "changed_meanwhile"
    if text == current:
        return "unchanged"
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, stat.st_mode & 0o777)
        os.utime(tmp, (stat.st_atime, stat.st_mtime))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return "written"
