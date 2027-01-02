# Architecture

## 1. Decisions

| Topic | Decision | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async) + Alembic, Pydantic v2, httpx, `uv`; `lxml` only for the MAL XML user import; `beautifulsoup4` exclusively for MAL seasonal scraping in `app/ingestion/mal/` | One language for app and ingestion. No other HTML scraping. |
| Frontend | SvelteKit + TypeScript, **adapter-static (SPA)**, Tailwind CSS, Chart.js | No Node server at runtime. |
| Serving | **FastAPI serves the built SPA** and the API on one port, **one Uvicorn worker process** | One container, same origin; in-process caches stay consistent. |
| Database | PostgreSQL 16 + `pg_trgm` | Single store for app data and all catalog data. |
| Media identity | **One `media` table**; all user data references `media_id` | One reference pattern for every section. |
| Ingestion | Worker jobs writing directly to Postgres: AniList (Kaggle baseline + GraphQL sync), MAL seasonal scraper, IMDb, AniBridge | No SQLite, no subprocess. |
| Background jobs | Postgres `jobs` table + worker container (same image), `SELECT … FOR UPDATE SKIP LOCKED`, two lanes (`bulk` = 1, `other` = 2), heartbeat + lease token + reaper. APScheduler **in the worker** only enqueues jobs | No Redis; a reassigned job can't be completed by its old runner. |
| Caching | In-process **size-bounded** TTL caches (`cachetools`), stats on the admin page | Fixed memory ceiling inside the 512 MB limit. |
| Auth | Cloudflare Access JWT from the `Cf-Access-Jwt-Assertion` **header only**, verified by a FastAPI dependency (PyJWT) | No passwords/sessions; no cookie CSRF surface. |
| Admins | `ADMIN_EMAILS` env var (comma list), evaluated on every request | Deterministic; no first-login race. |
| API contract | REST `/api/v1`; TS types generated from OpenAPI | Frontend and backend stay in sync. |
| Module boundaries | `import-linter` | Prevents coupling. |
| Backups | `backup` sidecar: nightly `pg_dump` of user data, 14 days kept | Watch history is irreplaceable. |

## 2. Containers

```mermaid
flowchart LR
  U[Browser] --> CFA[Cloudflare Access] --> CF[cloudflared] --> APP
  subgraph compose
    APP[app<br/>FastAPI + static SPA]
    WK[worker<br/>jobs + ingestion + scheduler]
    DB[(postgres)]
    MG[migrate<br/>one-shot alembic]
    BK[backup<br/>nightly pg_dump]
  end
  MG --> DB
  APP --> DB
  WK --> DB
  BK --> DB
  APP --> TMDB[TMDB API]
  APP --> OL[Open Library API]
  APP --> IGDB[IGDB API]
  WK --> OL
  WK --> IGDB
  WK --> TMDB
  WK --> KAG[Kaggle<br/>AniList dataset]
  WK --> ANI[AniList GraphQL API]
  WK --> MAL[MAL Seasonal HTML]
  WK --> IMDB[datasets.imdbws.com]
  APP --> SYNC[Stremio, Nuvio]
  WK --> SYNC
```

| Service | Mem limit | Volumes |
|---|---|---|
| `migrate` (same image, cmd `alembic upgrade head`, `restart: "no"`) | 256 MB | — |
| `app` (cmd `uvicorn app.main:app --workers 1`) | 512 MB | `uploads` |
| `worker` (cmd `python -m app.worker`) | 1 GB | `uploads`, `downloads` (temp: Kaggle + IMDb files; `KAGGLEHUB_CACHE` points here) |
| `db` (`postgres:16`, `shared_buffers=256MB`, `maintenance_work_mem=256MB`) | 1 GB | `pgdata` |
| `backup` (Alpine image with the PostgreSQL 16 client, shell loop) | 64 MB | `backups` |

`app` publishes host port `8000:8000` (R60); `db`, `worker` and `backup` publish no host ports. `app` runs a single Uvicorn worker (`--workers 1`) so in-process `TTLCache` instances and cache stats stay coherent.

**Start order:** `db` (healthcheck `pg_isready`) → `migrate` runs once and exits →
`app`, `worker` and `backup` start with
`depends_on: { migrate: { condition: service_completed_successfully } }`.
Only `migrate` runs Alembic; `app` and `worker` never migrate. At startup both check that
the DB revision equals the code's Alembic head and exit with an error otherwise.
Containers run the packages built into the image (`UV_NO_SYNC=1`) and start without internet.
`migrate`, `app`, `worker` and `backup` run as the user `monidio` (10001) and not as root (R140): their
`entrypoint.sh` gives files of older versions in the volumes to that user and then drops the root rights.

Secrets/config in `compose.override.yaml` (R105; copied from `compose.override.example.yaml`, ignored
by Git, read by Docker Compose automatically; there is no `.env`), or in the environment variables of
a Portainer stack, which `compose.portainer.yaml` passes on (R107): `TMDB_API_KEY`,
`CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, `ADMIN_EMAILS`, `ENV`,
`IMDB_MIN_VOTES=100`, `IMDB_WR_M=1000`, optional `DEV_AUTH_EMAIL` (dev/test only, alongside `X-Dev-Auth-Email` header; refused when `ENV=production`),
optional `KAGGLE_USERNAME`/`KAGGLE_KEY` (AniList dataset is public; zero credentials required), optional `MDBLIST_API_KEY` (detail-page extra ratings),
optional `IGDB_CLIENT_ID`/`IGDB_CLIENT_SECRET` (video games),
optional `OPENLIBRARY_CONTACT` (email or URL sent to Open Library in the User-Agent; identified
clients get 3 instead of 1 request per second).

### Backup

Every night at 03:00 (Europe/Zurich): `pg_dump -Fc` of the whole schema, with
`--exclude-table-data` for rebuildable catalog and transient tables (`movies`, `shows`, `seasons`, `episodes`, `anime_entries`, `anime_tags`,
`anime_relations`, `anime_recommendations`, `mal_stats`, `imdb_*`,
`tmdb_external`, `anibridge_dataset_meta`, `anibridge_mappings`, `games`, `jobs`) and for
`sync_connections` and `sync_items`: they hold sign-ins, and reconnecting after a restore adds nothing twice.
`boardgames` and `books` **are** in the dump: board games come from an uploaded file the app
can't download again, and Open Library asks not to be used for many single-book requests. Files older than 14 days are deleted, but
only after a successful backup, so failing backups never remove the last good one. Restore =
`pg_restore` into an empty DB, then run AniList (`anilist_ingest`), MAL, IMDb, AniBridge (`anibridge_sync`), TMDB library refresh (`tmdb_refresh_library`) and `game_refresh`.

**Status reporting:** the backup script records every attempt in the `backup_runs` table
(DATA_MODEL §1) using `psql`: it inserts a `running` row before `pg_dump` and updates it to
`done` (with file name and size) or `failed` (with the error, last 2 KB of stderr) afterwards.
The admin page reads `backup_runs` — it never needs the `backups` volume. The admin page
shows a warning when the last `done` row is older than 36 h or the last attempt failed.
After each successful dump, the script runs `pg_restore --list` on the file as a cheap
integrity check; a failure marks the run `failed`.

## 3. Repository layout

```
mediatracker/
  AGENTS.md
  .agents/rules/
  docs/
  docker-compose.yml
  Dockerfile
  backend/
    app/
      main.py
      worker.py          # lanes, job loop, heartbeat, reaper, APScheduler (enqueue only)
      core/              # config, db, auth (CF Access), jobs, errors, cache, uploads
      users/             # user record, settings + preferences (JSON), admin users
      catalog/           # media table: identity rows only (get_or_create, bulk_upsert_anime)
      ingestion/         # anilist/, mal/, imdb/, runs (ingestion_runs)
      screen/            # TMDB client, ensure_stored(), tmdb_external cache, anime exclusion,
                         # IMDb lookup + IMDb discover
      anime/             # anime catalog queries
      books/             # Open Library client, ensure_stored(), search
      boardgames/        # CSV upload job, browse, manual add
      games/             # IGDB client, ensure_stored(), Discover, Trending
      tracking/          # library, watch events, ratings, lists (incl. Favourites), follow
      imports/           # trakt, mal, hltb parsers + reconciler
      sync/              # Stremio and Nuvio: clients, pull, push, ledger, job
      calendar/
      stats/
      admin/
    alembic/
    tests/
  frontend/
```

Boundary rules:

- `screen` never imports `anime`; `anime` may import `screen.service` (for read-only TMDB show/season comparison lookups); other modules use them only via `service.py`.
- `books`, `boardgames` and `games` never import each other, `screen` or `anime`; they may import
  `tracking.queries` (read-only). Other modules use them only via `service.py`.
- `catalog` imports only `core`. `ingestion` imports only `core` and `catalog.service`.
- `sync` uses other modules only via `service.py`; no other module imports it.
- `core` imports no feature module.
- `catalog` creates **identity rows only**. Storing TMDB details is
  `screen.service.ensure_stored(kind, tmdb_id)`, which calls `catalog.service.get_or_create()`
  and then fetches and stores the title.

## 4. Authentication flow

1. Read the `Cf-Access-Jwt-Assertion` header. No cookie fallback. Missing → 401.
2. Verify RS256 signature with cached team keys, `aud`, `iss`, `exp`. With `ENV=production`
   the app refuses to start unless `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` are set.
3. Find user by `email`; create if missing (plus Favourites list). Store/update `cf_sub`
   from the JWT `sub` on every login (log when it changes).
4. `is_admin` = email in `ADMIN_EMAILS` (not stored). Disabled → 403.
5. Logout = link to `https://<CF_ACCESS_TEAM_DOMAIN>.cloudflareaccess.com/cdn-cgi/access/logout`.
6. Deleting a user cascades all their data. If the Access policy still allows that email,
   they are recreated as a new, empty user on the next request. The admin delete dialog
   warns that this is permanent (no undo; data is only recoverable from a backup).

## 5. Background jobs

| Job | Lane | Trigger | Notes |
|---|---|---|---|
| `anilist_ingest` | bulk | Daily 04:30 (enqueued) + weekly refresh + admin button + admin upload | INGESTION §1 (one-time Kaggle seed + incremental GraphQL sync) |
| `mal_sync` | bulk | Weekly refresh + admin button + admin upload | INGESTION §2 (MAL seasonal HTML scraper) |
| `imdb_refresh` | bulk | Weekly refresh + admin button | INGESTION §3 |
| `anibridge_sync` | bulk | Daily 04:45 (enqueued) + weekly refresh + admin button | INGESTION §4 (AniBridge mappings.json) |
| `tmdb_refresh_library` | other | Daily 04:00 (enqueued) | §6; followed/airing daily, others weekly |
| `import_file` | other | User upload | Trakt/MAL/HowLongToBeat |
| `boardgame_import` | other | Admin upload | INGESTION §6 (CSV) |
| `remote_sync` | other | Every 5 minutes if an account is due (each one every 30 minutes), connecting, **Sync now** | INGESTION §8. One job for all users, one account after the other; its finished rows are deleted after a day |
| `book_refresh` | other | Daily 05:00 (enqueued) | Stored books older than 30 days, in batches |
| `game_refresh` | other | Daily 05:15 (enqueued) | Followed and unreleased games daily, others when older than 7 days, missing ones after a restore; in batches |

**Weekly refresh (R132):** if an admin has switched it on in Settings (`app_settings.weekly_refresh`,
off by default), Sunday 03:00 in the time zone of that admin (`weekly_refresh_by`; Europe/Zurich if
the account is deleted) enqueues `anilist_ingest`, `anibridge_sync`, `mal_sync`
and `imdb_refresh`, which run one after the other in that order. The scheduler checks every 15 minutes
whether it is that time. A scheduled job is skipped if the
same job succeeded in the last two hours, so the daily runs of that Sunday do not repeat it.

### Lanes

- The lane is fixed per job type in `core/jobs/types.py` and stored in `jobs.lane` at enqueue
  (DATA_MODEL §1).
- **`bulk` lane: concurrency 1** (shared 1 GB limit). **`other` lane: concurrency 2.**
- Each lane runs its own claim loop: `SELECT … WHERE status='queued' AND run_after <= now()
  AND lane = <lane> ORDER BY run_after, id FOR UPDATE SKIP LOCKED LIMIT 1`.
- APScheduler runs in the worker and only inserts rows into `jobs`; it never does work itself.

### Enqueue de-duplication

- A partial unique index (DATA_MODEL §1) allows **at most one queued or running job per type**
  for every type except `import_file`.
- All enqueues (scheduler and admin buttons) use
  `INSERT … ON CONFLICT DO NOTHING RETURNING id`. No row returned → a job of that type is
  already active: the scheduler logs and skips; the admin button returns `409 already_running`
  with the active job's id.
- No read-then-insert checks anywhere.
- `POST /admin/jobs` takes only the options listed in `admin/service.py`, never a file path, and no
  job that needs an upload. The worker refuses a `stored_path` outside the uploads folder.

### Heartbeat and lease

- **Claim** sets `status='running'`, `started_at`, `heartbeat_at = now()`, `attempts += 1` and
  a **new `lease_token` (UUID)**. The runner keeps the token in memory.
- **Heartbeat** every 30 s: `UPDATE jobs SET heartbeat_at = now() WHERE id = :id AND
  lease_token = :token`. The heartbeat runs in its own task/thread; CPU-heavy parsing runs
  in `asyncio.to_thread` so the heartbeat never stalls.
- **Finish** (done/failed) uses the same `WHERE id = :id AND lease_token = :token`.
  If a heartbeat or finish updates 0 rows, the lease was lost: the runner stops, rolls back its
  open transaction and logs `lease_lost`.
- **Reaper** (every minute): `running` jobs with `heartbeat_at` older than 10 min are requeued
  (`status='queued'`, `lease_token = NULL`); after 3 attempts they become `failed`.
- Handlers must be safe to run twice (upserts, idempotent imports, leftover cleanup at start).

## 6. TMDB usage & caching

- **Stored** (`movies`/`shows` + seasons, episodes, credits, keywords, `imdb_id`): titles in
  at least one library, list, rating or watch history.
- **Refresh** (`tmdb_refresh_library`): followed shows, shows with status Returning Series /
  In Production and movies with a future release date → daily (with seasons/episodes and next
  air date). All other stored titles → when `fetched_at` is older than 7 days. One details
  call per title with `append_to_response=credits,keywords,external_ids`. No `/changes`.
  Movies/shows with a `media` row but no stored details (after a restore) are fetched again.
  If a season request fails, its stored episodes are kept and the show is retried next night.
- **Live:** search, discover, trending, cached in process.
- **`tmdb_external` cache** (`imdb_id`, anime keyword flag per TMDB ID; refreshed after
  30 days). TMDB list endpoints do not return `imdb_id` or keywords, so the server resolves
  them before returning a page (below).

### Live list page assembly (search, discover, trending)

The server returns only final, fully filtered cards; the frontend never removes cards.

1. Page size **20**. The request carries an opaque cursor
   `(upstream_page, index_in_page)`; no cursor = start at upstream page 1, index 0.
2. Read TMDB upstream items from the cursor onward (upstream pages cached as usual).
3. For each item, in order: drop by overrides / AN-SEG-2; then resolve it via
   `tmdb_external` (cache, or a details call with `append_to_response=external_ids,keywords`,
   max 8 in flight); drop if it has the anime keyword. Keep the rest, with IMDb rating/votes
   attached.
4. Stop when 20 items are kept, when upstream is exhausted, or after **5 upstream pages**
   for this request (then return what was kept plus the cursor — the next request continues).
5. Response: `items`, `next_cursor` (position right after the last *consumed* upstream item;
   `null` when upstream is exhausted).
6. Deadline 4.5 s: on timeout, return the items kept so far and the cursor of the last consumed
   item (never skip unresolved items).

Since nothing is ever removed after rendering, a card that appears is final.
- **Random mix** (`sort_by=mix`, PRD D-12): TMDB can't sort randomly, so `screen/mix.py` reads the
  first 20 pages of its popularity list in random order. Four pages at a time are shuffled together
  and go through the page assembly above as one upstream page. IMDb Discover and the anime
  catalogue pick their 400 titles in SQL and sort them by `md5(seed:id)`. The cursor carries the
  seed, so nothing is stored; a request without a cursor gets a new seed.
- **IMDb Discover** (`execute_imdb_discovery`) queries `imdb_titles` locally (keyset-paginated,
  indexed), pre-excluding fresh negative/wrong-kind and known anime entries in `imdb_tmdb_map`,
  then resolves TMDB `/find` mappings server-side in bounded batches (≤ 5 batches / 4.5 s deadline)
  via `resolve_imdb_posters_with_status()`, dropping confirmed anime (AN-SEG-1/2/3 + AniBridge) and
  confirmed unmatched (`tmdb_id IS NULL`) entries while keeping entries when TMDB `/find` fails
  transiently. `/api/v1/imdb/posters?tconst=…` remains available for lazy poster backfill/detail
  tconst resolution (≤ 50 IDs), answered from `imdb_tmdb_map` with TMDB `/find` only for unknown
  IDs or expired negatives (concurrency-limited), result stored.
- **IMDb → TMDB mapping rules** (`imdb_tmdb_map`):
  - Only a `/find` result of the kind matching the IMDb section counts
    (`movie_results` for section movie, `tv_results` for section tv). If that list is
    empty, the title is "no match" even if the other list has a result.
  - If several results of the right kind exist, take the first.
  - "No match" rows (`tmdb_id IS NULL`) are re-checked when `checked_at` is older than 30 days.
    Positive matches are kept.
- Retry with backoff on 429/5xx, then `502`; a title TMDB doesn't know → `404`. Lists return the
  items found so far instead. One anime-exclusion function (`screen.service.filter_anime()`)
  on every TMDB result path.

### Open Library and IGDB

- **Open Library** (`books/client.py`): `search.json` for search and batch refresh, the work
  record for the description. Spaced to 1 request/s per process (3/s with
  `OPENLIBRARY_CONTACT`). Merged works answer with a redirect, which is followed.
- **IGDB** (`games/client.py`): app token from Twitch, kept in memory and renewed before it
  expires or once after a 401. Spaced to 4 requests/s per process. Every list query excludes
  editions (`version_parent`) and add-ons, and themes `42` (erotic) unless `show_adult`; the
  result is checked again on the server. Only imports look for editions and collections (I-11).
- **Search on IGDB** can't be sorted by the API. "Best match" uses its search; with any other order
  the query asks for titles that contain every word instead. Screenshots, videos and the other
  fields of a game's page are only requested for single games, not for lists.
- **API key test** (`GET /admin/api-keys`): one request per key, 8 s at most, without retries. Only
  the result and the names of empty variables are returned.
- **Completion times** (`game_time_to_beats`, `GET /games/{id}/time-to-beat`) are loaded separately
  from the detail page and never stored; without data or IGDB the page simply leaves them out.
- Lists use an opaque cursor over the upstream position. Titles with a hidden library status
  are excluded in the IGDB query itself, so pages stay full.
- Both: retry with backoff on 429/5xx/network errors, then `502`; IGDB without keys → `503`.
- Covers are loaded by the browser from the provider, never stored.

### Stremio and Nuvio

- **Stremio** (`sync/stremio.py`): the API of its apps (`api.strem.io`), sign-in through
  `link.stremio.com`. **Cinemeta** (`v3-cinemeta.strem.io`, public) has the episode lists that
  Stremio's list of watched episodes refers to.
- **Nuvio** (`sync/nuvio.py`): `api.nuvio.tv` with its published app key. Access tokens last an
  hour; each refresh token works once, so a new one is saved before anything else happens.
- At most 10 requests/s each; retry with backoff on 429/5xx/network errors.
- The sign-ins are stored in `sync_connections.credentials`. They are not encrypted: whoever can
  read the database could read a key next to it as well. No endpoint returns them.
- Disconnecting ends the sign-in at the service, only the app's own one.

### In-memory caches

All caches live in `core/cache.py`, use `cachetools.TTLCache` with a fixed `maxsize`
(LRU eviction), and count hits/misses.

| Cache | TTL | maxsize |
|---|---|---|
| TMDB trending | 6 h | 50 |
| TMDB search / discover | 1 h | 500 |
| TMDB details (non-stored) | 1 day | 2 000 |
| TMDB watch providers (one country per entry) | 1 day | 2 000 |
| MDBList ratings (detail-only) | 1 day | 2 000 |
| For You recommendations (`for_you_recs`) | 15 min | 200 |
| Open Library search | 1 h | 500 |
| Open Library details (non-stored) | 1 day | 1 000 |
| IGDB lists | 1 h (trending 6 h) | 500 / 10 |
| IGDB details (non-stored), completion times | 1 day | 1 000 |
| Cinemeta episode lists | 6 h | 500 |
| CF Access keys | 1 h | 1 |
| CF Access key ids that were not found | 60 s | 512 |

The admin page shows entry count, maxsize and hit rate per cache.

### Adult content

One policy for all sources:

| Source | Behaviour |
|---|---|
| TMDB search, discover, trending | Always `include_adult=false`; no user toggle |
| IMDb Discover | `is_adult` titles hidden unless `user_settings.show_adult` |
| Anime catalog, Trending | `is_adult` entries hidden unless `show_adult` |
| Video games: Discover, Trending, search | IGDB theme 42 hidden unless `show_adult` |
| Imports | Imported regardless of the setting |
| Titles already in the user's library, lists, ratings or history | Always visible on Library, Lists, Calendar, Stats and detail pages; the setting only filters discovery surfaces |

## 7. Ratings shown

| Section | Community ratings |
|---|---|
| Movies, TV shows | TMDB + IMDb (rating and votes); optional MDBList extra ratings (RT, Metacritic, Letterboxd, Trakt, Roger Ebert) on detail pages |
| TV episodes | TMDB + IMDb (if ≥ 100 votes and numbering matches) |
| Anime | AniList + MAL (score and members); optional MDBList extra ratings of the matched TMDB show, labelled "Whole show" |

## 8. Frontend routes

```
/anime /movies /tv   -> tabs: Discover | Trending | For You | Library
/movies/[id]  /tv/[id]  /tv/[id]/season/[n]  /anime/[anilistId]  /actors/[id]
/books  /books/[id]  /boardgames  /boardgames/[id]  /games  /games/[id]
/library  /calendar  /stats  /lists  /lists/[id]  /settings  /admin  /about
```

Mobile-first; bottom nav on mobile, side panel on desktop. Ships as an online-only installable PWA (`manifest.webmanifest`, `sw.js`, home-screen icons, safe-area inset handling, mobile search overlay, viewport-clamped popovers).

## 9. (not used)

The number is kept free so that references to the sections below stay correct.

## 10. Observability

JSON logs; `/healthz`; worker heartbeat; admin page shows jobs per lane (incl. heartbeat age,
lease lost / reaped counts), `ingestion_runs`, cache stats (§6), and the last successful backup
file name and age, and backup warnings (§2). Alembic migrations run only in the `migrate`
service (§2).

## 11. Uploads

| Limit | Value |
|---|---|
| Max upload size | 50 MB, anime catalogue 1 GB (checked while streaming; reject with 413) |
| Max decompressed size (ZIP / .gz) | 500 MB total, anime catalogue 2 GB |
| Max files in a ZIP | 1 000 |
| Allowed types | Trakt: `.zip`, `.json`; MAL: `.xml`, `.xml.gz`; HowLongToBeat: `.csv`; board games (admin): `.csv`; anime catalogue and MAL statistics (admin): `.csv`, `.zip` |

- ZIP entries with absolute paths, `..` segments, symlinks or drive letters → reject the upload.
  Never extract to disk by entry name; read entries in memory-bounded streams.
- Stored as `uploads/<user_id>/<uuid>` (random name); the original filename is kept only in
  `import_runs.file_name` and never used as a path. Users can see only their own runs.
- The input file is deleted when its job (`import_file`, `boardgame_import`, `anilist_ingest`, `mal_sync`) reaches
  `done` or `failed`.
- Cloudflare refuses uploads over 100 MB (free plan): upload a larger anime file as a ZIP, or at
  `http://<server>:8000` while the app runs in development mode.
- Every 60 s the worker's reaper deletes files in `uploads/` older than 24 h that no
  queued/running job references.
