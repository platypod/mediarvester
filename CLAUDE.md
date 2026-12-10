# mediarvester

Self-hosted media downloader with a web GUI. Supports any platform yt-dlp handles
(YouTube, Instagram, TikTok, X/Twitter, …). Users can paste a URL for a one-off
download or follow a creator/channel/playlist to automatically harvest new content.

---

## Stack

| Layer | Choice | Reason |
|-------|--------|--------|
| Download engine | yt-dlp | Handles 1000+ platforms; cookie auth; progress hooks |
| Backend | FastAPI | Async, clean REST |
| Database | SQLite (dev) / PostgreSQL (prod) via SQLAlchemy 2.0 async | Portable; same ORM for both |
| Background jobs | APScheduler | Embedded scheduler; no broker needed |
| Frontend | Vue 3 + TypeScript + Vite | Explicit SFCs, typed, large training corpus |
| State (frontend) | Pinia | Simple, typed, Vue-native |
| Container | Docker (multi-arch) | Already in place; ARM64 for home server |

The YouTube Data API (`google-api-python-client`) is **removed**. yt-dlp resolves
channel/playlist URLs natively; a separate Google API key is not needed.

### Database portability

SQLAlchemy async is used throughout (`asyncpg` driver for Postgres, `aiosqlite` for SQLite).
The target production database is the shared PostgreSQL instance in the `platypod/stack` media
layer. The connection string is set via `DATABASE_URL`; swapping from SQLite to Postgres requires
no code changes.

---

## Authentication & multi-user

mediarvester has **no built-in auth**. It is designed to run behind Traefik + Authelia, which
handles OIDC and forwards the authenticated user's identity as an HTTP header on every request.

- The header name is configurable via `AUTH_HEADER` (default: `Remote-User`).
- If the header is absent (unauthenticated / direct access), the request is attributed to
  `DEFAULT_USER` (default: `anonymous`). This keeps the app fully functional without Authelia
  for local/dev use.
- The backend trusts the forwarded header completely — no signature verification needed because
  Authelia guarantees no unauthenticated request reaches the app.

All `Download`, `Source`, and `MediaItem` rows carry an `owner` field (the forwarded user ID).
Every query filters by `owner`, so users only see their own data —

**unless the requester is an admin.** Authelia already forwards LDAP group membership as
`Remote-Groups` (comma-separated) to every service behind forward-auth, mediarvester included —
no Authelia/Traefik/LLDAP change was needed to add this, the app just wasn't reading it before.
`api/deps.py`'s `is_admin(request)` checks whether `ADMIN_GROUPS` (default `{admins}`) overlaps with the
forwarded groups; every list/get/patch/delete endpoint takes an `admin: bool = Depends(is_admin)`
alongside `owner` and skips (or bypasses) its `.owner == owner` scoping when true. `GET
/api/settings/me` also returns `is_admin` so the frontend can show an "admin" badge and,
per-card, whose item it is (`showOwner` prop on `DownloadCard`/`SourceCard`/`MediaCard`, wired to
`settings.isAdmin` — hidden entirely for non-admins, since seeing your own name on every row you
already know is yours would just be noise).

---

## Cookies

Each user can upload a Netscape-format cookies file via the Cookies page. Cookies are stored
at `{COOKIES_ROOT}/{user}.txt` and used automatically by yt-dlp for that user's downloads.

- `COOKIES_ROOT` is an env var (default: `/app/cookies`) — mount it as a volume in Kubernetes
  so cookies survive pod crashes.
- A global fallback `YT_DLP_COOKIES_PATH` is still supported for single-user / legacy setups;
  per-user cookies take priority when present.
- The Cookies page shows when cookies were last uploaded and provides a drag-and-drop zone
  to refresh them.
- **Only YouTube, Google, Instagram and X/Twitter cookies are ever stored**
  (`cookies_health.KEEP_DOMAINS`). Browser exporters dump every site by default; an upload is
  filtered before it touches disk (a file with nothing to keep is refused), and every file
  under `COOKIES_ROOT` is filtered once more at startup. The upload reports how many cookies
  were kept/dropped and the dropped *domains* only.
- **YouTube uses the cookies only as a fallback.** A single YouTube video is downloaded
  anonymously first, and retried at once with the owner's cookies only when the error is
  auth-required or "permanent" (private video) -- `downloader.COOKIE_FALLBACK_KINDS`. Cookies
  switch yt-dlp to a different client set (`web_embedded` first), which caused the
  2026-11-20 embed block and nine "Requested format is not available" failures
  2026-11-28 -> 12-04 on videos that downloaded fine anonymously. YouTube listings (poller
  scans, source labels, flat metadata lookups) follow the same rule. Instagram/X and YouTube
  *collection downloads* keep using cookies up front (`cookies_up_front`): with ignoreerrors a
  login-only entry fails silently inside a collection, so there is nothing to fall back on.

### Browser extension (`extension/`, `services/extension_bundle.py`, `api/extension.py`)

A Manifest V3 extension for **Brave/Chrome** (any Chromium) that keeps an owner's cookies file
current, so nobody exports cookies by hand. Not published to any store: the Cookies page offers
`GET /api/extension/download`, a zip loaded with "Load unpacked" (steps on the page and in
`extension/INSTALL.md`, shipped in the zip). Safari would need an Xcode-built app wrapper and
Firefox Mozilla signing -- both deliberately out of scope.

- Every `SYNC_HOURS` (6), on browser start and on "Send now", it reads this browser's cookies for
  `KEEP_DOMAINS` only and POSTs them to `/api/settings/cookies?merge=true` with the browser's own
  Authelia session (`credentials: include`; `redirect: manual` so an expired session reads as
  "log in", not as an HTML 200). No token, nothing to configure.
- It sends **only the sites the browser is logged in to**, and `merge=true` makes the server
  replace just those sites (`cookies_health.merge_text`; a site's companions such as google.com
  for YouTube go with it). A site logged out in that browser keeps the server's working login.
  An unchanged jar is not re-sent by the scheduled runs within 24 h.
- The zip is rendered per download: `config.js` (server origin, sync interval, kept domains and
  login rules straight from `cookies_health`) and `manifest.json` (version = `VERSION`, host
  permissions = those domains + this origin). Origin: `PUBLIC_URL` if set, else
  `X-Forwarded-Proto/Host`, else the request. The repo's `config.js`/`manifest.json` are the
  rendering for `http://localhost:8080` so the folder loads unpacked for development;
  `tests/test_extension_bundle.py` fails if they drift -- re-render with
  `render_config(DEV_ORIGIN)` / `render_manifest(DEV_ORIGIN, "dev")`.
- The popup shows, per site, whether the browser and mediarvester each hold a login, and says
  when mediarvester's version differs from the extension's (download again, reload the card).
- **Private-window send** (needs "Allow in Private"): opened from a private window, the popup
  reads *that window's* cookie store (`chrome.cookies.getAllCookieStores`, matched on the
  active tab) and sends it once. The upload still goes out from the service worker, i.e. with
  the normal windows' Authelia session. The sites sent are recorded as `privateSites` in
  `chrome.storage.local`, and the normal-window sync leaves them out from then on ("sync from
  here" in the popup hands one back). Why: yt-dlp's own advice for YouTube -- a session the
  browser keeps using gets rotated and can be ended when YouTube sees it from two places;
  logged in from a private window that is then closed, it lives only on mediarvester, where the
  canary's write-back keeps it fresh. A normal-window run with nothing to send because every
  site is private is not an error (no badge).

---

## Mobile sharing

### Android
The app ships a PWA manifest with a `share_target` entry. Installing mediarvester via Chrome's
"Add to Home screen" registers it in the Android OS Share sheet. Tapping Share → mediarvester
in any app POSTs the URL directly to `/share` (handled by `SharePage.vue`).

### iOS

#### What was tried and why it failed

**PWA Web Share Target** (`share_target` in the web app manifest): works on Android/Chrome
but Apple has never implemented the Web Share Target API in Safari. PWAs installed to the
iOS home screen simply do not appear in the iOS Share sheet regardless of the manifest.

**Serving a `.shortcut` binary plist** from `GET /api/shortcuts/mediarvester.shortcut`:
the backend generated a valid `WFSharingExtensionWorkflow` plist that opened
`{host}/share?url=<ExtensionInput>` in Safari. Structurally correct, but iOS rejects it
at install time with *"Importing unsigned shortcut files is not supported"*. Apple removed
support for importing arbitrary `.shortcut` files from third-party URLs in iOS 15+; the
only accepted distribution channels are the Shortcuts Gallery and iCloud sharing links
(`icloud.com/shortcuts/…`). Generating an iCloud link requires creating the shortcut on a
real device and sharing it through Apple's infrastructure — not possible from a server.

#### What works

A manually created **iOS Shortcut**. The shortcut is trivial (one URL action + Open URLs)
so the `/pwa` page walks the user through creating it themselves:

- Displays the share URL (`{origin}/share?url=`) for copy-pasting into the action.
- After enabling "Show in Share Sheet" in the shortcut's details, it appears in the iOS
  Share sheet of any app.
- Tapping it opens `{origin}/share?url=<shared-url>` in Safari.
- If the Authelia session is active the download is queued silently; if expired, Authelia
  shows the login page and redirects back to the original URL after login, so the download
  still goes through.
- Checking **Remember me** at login keeps the session alive for 30 days (configured in
  Authelia via `remember_me: 30d`), making the login prompt rare in practice.

---

## Core domain concepts

| Concept | Description |
|---------|-------------|
| **Download** | A one-off job tied to a single URL. Lifecycle: `queued → downloading → done / error`. |
| **Source** | A followed creator, channel, or playlist URL. Polled on a schedule; spawns Downloads for new items. |
| **MediaItem** | A file that has been successfully downloaded, with metadata (title, platform, source URL, local path). |

---

## Repository layout

```
src/                          # Python backend
  main.py                     # FastAPI app factory; mounts router; starts scheduler
  db.py                       # SQLAlchemy models, engine, async session dependency
  api/
    deps.py                   # Shared FastAPI dependencies (get_current_user)
    downloads.py              # POST /api/downloads, GET /api/downloads, DELETE /api/downloads/{id}
    sources.py                # POST /api/sources, GET /api/sources, DELETE /api/sources/{id}, PATCH /api/sources/{id}
    media.py                  # GET /api/media, DELETE /api/media/{id}
    settings.py               # GET /api/settings/me, GET+POST /api/settings/cookies
    extension.py              # GET /api/extension/download (browser extension zip)
  services/
    downloader.py             # yt-dlp wrapper; ThreadPoolExecutor; progress hooks → DB
    library_layout.py         # series/ vs singles/ placement + Jellyfin .nfo metadata
    poller.py                 # APScheduler jobs; one per enabled Source

extension/                    # Brave/Chrome cookies-sync extension (MV3), zipped per download

tests/                        # pytest -- pure logic + API contract, no real network.
                               # See README.md's "Running tests" section.

frontend/                     # Vue 3 + TypeScript + Vite
  index.html
  vite.config.ts
  src/
    main.ts
    App.vue                   # root: router-view + sidebar nav (shows current user)
    stores/
      downloads.ts            # Pinia: download list + SSE progress updates
      sources.ts              # Pinia: followed sources
      media.ts                # Pinia: media library
      settings.ts             # Pinia: current user + cookies status
    pages/
      QueuePage.vue           # /queue    — live download queue with progress bars
      LibraryPage.vue         # /         — responsive card grid of MediaItems
      SourcesPage.vue         # /sources  — manage followed creators/playlists
      PwaPage.vue             # /pwa      — mobile share instructions + iOS Shortcut download
      CookiesPage.vue         # /cookies  — cookies upload, status
      SharePage.vue           # /share    — handles incoming share-sheet URLs (PWA + iOS Shortcut)
    components/
      DownloadCard.vue
      MediaCard.vue
      SourceCard.vue
      AddDownloadDialog.vue
      AddSourceDialog.vue
      CookiesDropZone.vue     # drag-and-drop / click-to-upload cookies file
```

---

## Data models (SQLAlchemy 2.0)

```python
class Download(Base):
    __tablename__ = "download"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str]
    title: Mapped[str | None]
    platform: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="queued")  # queued|downloading|done|error
    progress: Mapped[float] = mapped_column(default=0.0)
    error: Mapped[str | None]
    owner: Mapped[str] = mapped_column(default="anonymous", server_default="anonymous")
    source_id: Mapped[int | None] = mapped_column(ForeignKey("source.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)
    finished_at: Mapped[datetime | None]

class Source(Base):
    __tablename__ = "source"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str]
    label: Mapped[str | None]
    platform: Mapped[str | None]
    enabled: Mapped[bool] = mapped_column(default=True)
    poll_interval_minutes: Mapped[int] = mapped_column(default=60)
    owner: Mapped[str] = mapped_column(default="anonymous", server_default="anonymous")
    last_polled_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

class MediaItem(Base):
    __tablename__ = "media_item"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]
    platform: Mapped[str | None]
    source_url: Mapped[str]
    local_path: Mapped[str]
    thumbnail_path: Mapped[str | None]
    duration_seconds: Mapped[int | None]
    owner: Mapped[str] = mapped_column(default="anonymous", server_default="anonymous")
    download_id: Mapped[int] = mapped_column(ForeignKey("download.id"))
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)
```

---

## Key implementation notes

### User identity (`api/deps.py`)

```python
AUTH_HEADER  = environ.get("AUTH_HEADER",  "Remote-User")
DEFAULT_USER = environ.get("DEFAULT_USER", "anonymous")

def get_current_user(request: Request) -> str:
    return request.headers.get(AUTH_HEADER, DEFAULT_USER)
```

### yt-dlp wrapper (`services/downloader.py`)

- Run each download in a `ThreadPoolExecutor` (max workers = `DOWNLOAD_CONCURRENCY`, default 2).
- `enqueue(download_id, url, owner)` — owner is used to resolve the cookies file.
- Cookies resolution order: `{COOKIES_ROOT}/{owner}.txt` → `YT_DLP_COOKIES_PATH` → no cookies.
- yt-dlp writes to `{MEDIA_ROOT}/{uploader}/{playlist}/{title}.ext`; on success the file is
  then **placed** into the Jellyfin-facing layout by `services/library_layout.py` (below).
- On finish, read yt-dlp's `.info.json` sidecar and upsert a `MediaItem` row (with `owner`).

### Library layout (`services/library_layout.py`)

Two roots under `MEDIA_ROOT`, read by two Jellyfin libraries with different collection types:

```
series/<Creator> - <Playlist>/Season 01/<Show> - S01E04 - <Title>.ext   # tvshows
singles/<Creator>/<Title>.ext                                          # movies
```

- **Why split**: a tvshows library treats every top-level folder as a series, so a loose
  creator video dropped into one becomes a bogus single-episode show.
- **series** requires a real playlist *and* an episode number. A playlist named `NA`, or one
  that is the channel's uploads tab (`Videos`, `Vidéos`, `<Creator> - Videos`), is not a show.
- Shows whose creator numbers nothing are ordered by upload date; once such a show exists,
  later unnumbered episodes join it via `next_episode_number` instead of falling to singles.
- `<Creator>` is in the show folder name because playlist names collide across channels.
- **Season is always 01** — YouTube has no seasons. See the module docstring.
- **Metadata is Kodi-style `.nfo` sidecars**, not a Jellyfin plugin: Jellyfin reads them
  natively, so there is no API coupling and nothing to break on a Jellyfin upgrade.
  `tvshow.nfo` per show, `<episode>.nfo` / `<movie>.nfo` per file.
- Artwork is renamed to the suffix Jellyfin looks for: `-thumb` (episodes), `-poster` (movies).
- **Every item ends up with artwork**, in this order: the sidecar yt-dlp wrote → the thumbnail
  URL from the info dict → a frame extracted from the video with ffmpeg. `writethumbnail`
  silently produces nothing for some items (over half of one real library had none), and older
  content often cannot be matched to a YouTube video at all, so both fallbacks are needed. A
  fetched response under 1 KB is rejected — an error page would otherwise be written as a
  corrupt "image" that looks present to Jellyfin. The frame is taken ~10% in, never at the
  start, where videos are routinely black or showing a per-channel intro.
- **Each show gets a `poster` at the SHOW root**, written by the episode that creates the show.
  A tvshows library looks for the poster there, not on the episodes, so a series whose episodes
  all have artwork still renders as a blank tile without it. YouTube has no artwork for a
  playlist as such — its cover is just the first video's thumbnail — so this reproduces what
  YouTube itself displays. An existing poster is never overwritten.

> **Jellyfin config this code cannot enforce**: both libraries must have their *online*
> metadata providers switched off, or Jellyfin will match "LE TUNNEL" against TheTVDB and
> overwrite these files' metadata with an unrelated programme's.

### Playlist ownership (`services/playlists.py`)

A video fetched on its own (channel poll, manual URL, auto-retry) carries no playlist context,
so the layout used to file it in `singles/`. Followed playlist Sources and playlists downloaded
in full are therefore recorded locally (`Playlist` + `PlaylistMember`), and `_on_success` asks
that registry which playlist owns the video; `library_layout.OWNED_KEY` then forces series
placement. The episode number is the video's recorded position in the playlist (`PlaylistMember.position`, refreshed on every snapshot); only when that is unknown does it fall back to next number on disk. A collection download that skipped entries (age gate, bot check) re-queues the playlist members still missing, via the same auto-retry path. Locally a video has **one** owner:
followed playlists first, then earliest recorded; the first match wins.

- Unknown video + stale (>`PLAYLIST_REFRESH_TTL_SECONDS`, default 600) followed playlist →
  that playlist is re-fetched (under the shared scan lock), stopping at the first hit.
- A video downloaded before its playlist listed it is moved into the show by
  `reconcile_playlist` on the next poll of that playlist — only if it was downloaded after the
  playlist was first recorded. Older files in `singles/` are **report only**:
  `GET /api/media/reconcile-preview`. Files already inside a show are never moved.
- `Download.folder_hint` only affects yt-dlp's scratch folder; placement does not read it.

### Jellyfin link (`services/jellyfin.py`)

`GET /api/media/{id}/jellyfin` returns `{url}` -- the item's page on Jellyfin -- and the
Library card shows "Open in Jellyfin" when `/api/settings/me` reports `jellyfin_enabled`
(any user, for their own items; admins for all). Jellyfin 10.11's `/Items` cannot filter
by path, so the lookup is a title search whose hits are matched on `Path` against
`JELLYFIN_MEDIA_ROOT/<local_path>`. Nothing is cached (a moved file gets a new Jellyfin id).
A miss returns `url: null` and asks Jellyfin to scan that path (`POST /Library/Media/Updated`).
The Queue's finished cards show the same button (`JellyfinLink.vue`) via `media_id` on
`GET /api/downloads`, set only when the download produced exactly one item.

### Cookies upload (`api/settings.py`)

- `POST /api/settings/cookies` — accepts a multipart file upload, writes to
  `{COOKIES_ROOT}/{owner}.txt`.
- `GET /api/settings/cookies` — returns `{ has_cookies, uploaded_at, logged_in, sites, last_check }` for the current user (see "YouTube health" below). `sites` is `{youtube|instagram|x: logged in?}` for each site the file holds cookies for (Instagram: `sessionid`; X: `auth_token`).
- The `POST` response adds `{ kept, dropped, dropped_domains }`.
- `GET /api/settings/me` — returns `{ user }` so the frontend can display who is logged in.

### YouTube health (`services/ytdlp_options.py`, `ytdlp_errors.py`, `canary.py`, `cookies_health.py`)

- **No `player_client` is ever pinned** in the base options -- yt-dlp's own default client set
  is the one to trust, and yt-dlp is bumped daily by `.github/workflows/ytdlp-update.yml`
  (exact pins in `requirements.txt`). See `docs/incidents/2026-11-21-pinned-player-client.md`.
- `ytdlp_errors.classify()` turns yt-dlp error text into an action-level `ErrorKind`
  (embed-blocked, 403, formats missing, rate-limited, auth required, not yet live, permanent).
- The canary probes a known-good video on a schedule through the same options real downloads
  use, stopping after the first couple of MB. A failing anonymous probe marks the service
  degraded on its own (banner + `mediarvester.service.degraded`), and sets
  `mediarvester.canary.healthy` and, **per owner** (`owner` attribute),
  `mediarvester.canary.cookies_healthy` -- a single all-owners value hid one owner's breakage
  behind another's permanently non-login file. Owners whose file has no YouTube cookies are
  not probed. The Queue page shows a banner to the owner whose cookies are not a login, were
  rotated, or failed the latest check.
- Auto-retries follow `services/retry_strategy.py`: no retry for permanent/auth-required
  errors; embed-blocked → `default,-web_embedded`; 403/formats-missing → a short ladder of other
  client sets (persisted on the retry row as `Download.player_client`), then the defaults again.
  First attempts always use yt-dlp's defaults.
- `GET /api/settings/cookies` reports `logged_in` (same test as yt-dlp: `LOGIN_INFO` + a
  SAPISID cookie) and the owner's latest canary check, including rotation during it. yt-dlp
  rewrites the cookies file after each run, so `logged_in` can change without an upload.
- The canary probes owners on a **copy** of their cookies, then saves the jar YouTube
  refreshed back to the owner's file (`cookies_health.write_back`): only if it is still a
  login, only if the file was not rewritten meanwhile (a download or upload wins), atomically,
  keeping the mtime. Throwing the refreshed jar away (v1.15.7 -> v1.16.0) left the file with
  values YouTube was retiring; one owner's cookies stopped working 2026-11-28.
  Counter: `mediarvester.canary.cookies_write_back{outcome}`.

### Poller (`services/poller.py`)

- On startup, register one APScheduler job per enabled Source.
- Each job calls yt-dlp `extract_info(download=False)` to list available items, then
  skips URLs already present in `Download` or `MediaItem`, and enqueues the rest.
- Downloads spawned by the poller inherit the Source's `owner`.
- When a Source's `poll_interval_minutes` is patched via the API, the job is rescheduled.

### Frontend ↔ backend during development

Vite proxies `/api/*` and `/media-files/*` to `http://localhost:8080`.
In production, FastAPI serves the built `frontend/dist/` as static files under `/`.

---

## Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/mediarvester.db` | SQLAlchemy async connection string |
| `MEDIA_ROOT` | `/app/downloads` | Where media files are written |
| `SERIES_SUBDIR` | `series` | Subfolder of `MEDIA_ROOT` for the Jellyfin **tvshows** library |
| `SINGLES_SUBDIR` | `singles` | Subfolder of `MEDIA_ROOT` for the Jellyfin **movies** library |
| `COOKIES_ROOT` | `/app/cookies` | Per-user cookies files (`{user}.txt`) — mount as volume |
| `AUTH_HEADER` | `Remote-User` | HTTP header forwarded by Authelia with the user identity |
| `DEFAULT_USER` | `anonymous` | User identity when the auth header is absent |
| `AUTH_GROUPS_HEADER` | `Remote-Groups` | HTTP header forwarded by Authelia with the user's LDAP groups (comma-separated) |
| `ADMIN_GROUPS` | `admins` | Comma-separated LDAP groups; membership in ANY grants cross-owner visibility (see "Authentication & multi-user" above) |
| `DOWNLOAD_CONCURRENCY` | `2` | Max parallel yt-dlp processes |
| `YT_DLP_COOKIES_PATH` | _(empty)_ | Global fallback cookies file (legacy / single-user) |
| `YT_DLP_USERNAME` | _(empty)_ | Optional account username |
| `YT_DLP_PASSWORD` | _(empty)_ | Optional account password |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `CANARY_INTERVAL_MINUTES` | `180` | How often `services/canary.py` probes a real YouTube download (anonymously and per cookies owner); `0` disables it |
| `CANARY_URLS` | Big Buck Bunny (`aqz-KE-bpKQ`) | Comma-separated known-good videos the canary probes |
| `CANARY_PROBE_BYTES` | `2097152` | Stop a probe once this much of the stream has arrived |
| `PUBLIC_URL` | _(unset)_ | Origin users reach mediarvester at, baked into the extension zip; unset = taken from `X-Forwarded-Proto/Host` |
| `EXTENSION_DIR` | `<repo>/extension` | Extension sources the zip is built from |
| `UVICORN_HOST` | `0.0.0.0` | |
| `UVICORN_PORT` | `8080` | |
| `OTEL_SERVICE_NAME` | `mediarvester` | Standard OTel env var — see `services/telemetry.py` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | _(unset)_ | OTLP gRPC target for traces/metrics; unset = exporters idle (no network activity), not a crash |
| `OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE` | _(unset)_ | Must be `cumulative` for a Mimir-backed collector — it rejects delta payloads |
| `JELLYFIN_URL` | _(unset)_ | In-cluster Jellyfin API base (e.g. `http://jellyfin:8096`). The "Open in Jellyfin" button needs all four `JELLYFIN_*` vars; any unset = feature off |
| `JELLYFIN_API_KEY` | _(unset)_ | Jellyfin API key used for the lookup and the scan request |
| `JELLYFIN_PUBLIC_URL` | _(unset)_ | User-facing Jellyfin URL the link points at (the Traefik host) |
| `JELLYFIN_MEDIA_ROOT` | _(unset)_ | `MEDIA_ROOT` as **Jellyfin** sees it (prod's Jellyfin is host-native, e.g. `/Users/pittinic/synology/replays`) |
| `PYROSCOPE_SERVER_ADDRESS` | _(unset)_ | Continuous-profiling backend (not OTLP — see telemetry.py's docstring); unset = profiling disabled |

---

## What is intentionally out of scope

- Built-in auth / login UI (handled entirely by Traefik + Authelia).
- Transcoding / re-encoding (yt-dlp post-processors handle remuxing if needed).
- A separate message broker (APScheduler embedded is sufficient).
- iOS Shortcut distributed as a downloadable file — Apple no longer allows importing
  `.shortcut` files from third-party servers. Users create the shortcut manually (guided
  by the `/pwa` page).
