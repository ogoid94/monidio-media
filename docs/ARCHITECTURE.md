# Architecture

## 1. Decisions

| Topic | Decision | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async) + Alembic, Pydantic v2, httpx, `uv`; `lxml` only for the MAL XML user import | One language for app and ingestion. No HTML scraping, no BeautifulSoup. |
| Frontend | SvelteKit + TypeScript, **adapter-static (SPA)**, Tailwind CSS, Chart.js | No Node server at runtime. |
| Serving | **FastAPI serves the built SPA** and the API on one port, **one Uvicorn worker process** | One container, same origin; in-process caches stay consistent. |
| Database | PostgreSQL 16 + `pg_trgm` | Single store for app data and all catalog data. |
| Media identity | **One `media` table**; all user data references `media_id` | One reference pattern for every section. |
| Ingestion | Worker jobs writing directly to Postgres: AniList (Kaggle baseline + GraphQL sync), MAL seasonal scraper, IMDb | No SQLite, no subprocess, no scraping. |
| Background jobs | Postgres `jobs` table + worker container (same image), `SELECT … FOR UPDATE SKIP LOCKED`, two lanes (`bulk` = 1, `other` = 2), heartbeat + lease token + reaper. APScheduler **in the worker** only enqueues jobs | No Redis; a reassigned job can't be completed by its old runner. |
| Caching | In-process **size-bounded** TTL caches (`cachetools`), stats on the admin page | Fixed memory ceiling inside the 512 MB limit. |
| Recommendations | *(Dropped per R61)* Algorithmic recommendations de-scoped and removed from project | Simplified scope and maintenance. |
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
  WK --> TMDB
  WK --> KAG[Kaggle<br/>AniList dataset]
  WK --> ANI[AniList GraphQL API]
  WK --> MAL[MAL Seasonal HTML]
  WK --> IMDB[datasets.imdbws.com]
```

| Service | Mem limit | Volumes |
|---|---|---|
| `migrate` (same image, cmd `alembic upgrade head`, `restart: "no"`) | 256 MB | — |
| `app` | 512 MB | `uploads` |
| `worker` (cmd `python -m app.worker`) | 1 GB | `uploads`, `downloads` (temp: Kaggle + IMDb files; `KAGGLEHUB_CACHE` points here) |
| `db` (`postgres:16`, `shared_buffers=256MB`, `maintenance_work_mem=256MB`) | 1 GB | `pgdata` |
| `backup` (`postgres:16` image, shell loop) | 64 MB | `backups` |

`app` publishes no host port.

**Start order:** `db` (healthcheck `pg_isready`) → `migrate` runs once and exits →
`app`, `worker` and `backup` start with
`depends_on: { migrate: { condition: service_completed_successfully } }`.
Only `migrate` runs Alembic; `app` and `worker` never migrate. At startup both check that
the DB revision equals the code's Alembic head and exit with an error otherwise.

Secrets/config in `.env`: `TMDB_API_KEY`, `DATABASE_URL`,
`CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, `ADMIN_EMAILS`, `ENV`,
`IMDB_MIN_VOTES=100`, `IMDB_WR_M=1000`, optional `DEV_AUTH_EMAIL` (dev only),
optional `KAGGLE_USERNAME`/`KAGGLE_KEY` (AniList dataset is public; zero credentials required).

### Backup

Every night at 03:00 (Europe/Zurich): `pg_dump -Fc` of the whole schema, with
`--exclude-table-data` for rebuildable catalog tables (`movies`, `shows`, `seasons`, `episodes`, `anime_entries`, `anime_tags`,
`anime_relations`, `anime_recommendations`, `mal_stats`, `imdb_*`,
`imdb_tmdb_map`, `tmdb_external`, `jobs`). Files older than 14 days are deleted. Restore =
`pg_restore` into an empty DB, then run AniList (`anilist_ingest`), MAL, IMDb, and TMDB library refresh (`tmdb_refresh_library`).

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
  compose.yaml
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
      tracking/          # library, watch events, ratings, lists (incl. Favourites), follow
      imports/           # trakt, mal parsers + reconciler
      discovery/         # trending, discover, recommendations, dismissals
      calendar/
      stats/
      admin/
    alembic/
    tests/
  frontend/
```

Boundary rules:

- `screen` never imports `anime`; `anime` may import `screen.service` (for read-only TMDB show/season comparison lookups); other modules use them only via `service.py`.
- `catalog` imports only `core`. `ingestion` imports only `core` and `catalog.service`.
- `core` imports no feature module.
- `catalog` creates **identity rows only**. Storing TMDB details is
  `screen.service.ensure_stored(kind, tmdb_id)`, which calls `catalog.service.get_or_create()`
  and then fetches and stores the title.

## 4. Authentication flow

1. Read the `Cf-Access-Jwt-Assertion` header. No cookie fallback. Missing → 401.
2. Verify RS256 signature with cached team keys, `aud`, `iss`, `exp`.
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
| `anilist_ingest` | bulk | Daily 04:30 (enqueued) + admin button | INGESTION §1 (one-time Kaggle seed + incremental GraphQL sync) |
| `mal_sync` | bulk | Admin button | INGESTION §2 (MAL seasonal HTML scraper) |
| `imdb_refresh` | bulk | Admin button | INGESTION §3 |
| `anibridge_sync` | bulk | Daily 04:45 (enqueued) + admin button | INGESTION §4 (AniBridge mappings.json) |
| `tmdb_refresh_library` | other | Daily 04:00 (enqueued) | §6; followed/airing daily, others weekly |
| `import_file` | other | User upload | Trakt/MAL |

### Lanes

- The lane is fixed per job type in `core/jobs.py` (not stored).
- **`bulk` lane: concurrency 1** (shared 1 GB limit). **`other` lane: concurrency 2.**
- Each lane runs its own claim loop: `SELECT … WHERE status='queued' AND run_after <= now()
  AND type IN (<lane types>) ORDER BY run_after, id FOR UPDATE SKIP LOCKED LIMIT 1`.
- APScheduler runs in the worker and only inserts rows into `jobs`; it never does work itself.

### Enqueue de-duplication

- A partial unique index (DATA_MODEL §1) allows **at most one queued or running job per type**
  for every type except `import_file`.
- All enqueues (scheduler and admin buttons) use
  `INSERT … ON CONFLICT DO NOTHING RETURNING id`. No row returned → a job of that type is
  already active: the scheduler logs and skips; the admin button returns `409 already_running`
  with the active job's id.
- No read-then-insert checks anywhere.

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
  at least one library, list, rating or watch history. A **dismissal creates only the `media`
  row**; the Settings undo list fetches details live (cached 1 day).
- **Refresh** (`tmdb_refresh_library`): followed shows, shows with status Returning Series /
  In Production and movies with a future release date → daily (with seasons/episodes and next
  air date). All other stored titles → when `fetched_at` is older than 7 days. One details
  call per title with `append_to_response=credits,keywords,external_ids`. No `/changes`.
- **Live:** search, discover, trending, recommendation candidates, cached in process.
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
6. Deadline 3 s: on timeout, return the items kept so far and the cursor of the last consumed
   item (never skip unresolved items).

Since nothing is ever removed after rendering, a card that appears is final.
- **IMDb Discover** queries `imdb_titles` locally (keyset-paginated, indexed).
  Posters: `/api/v1/imdb/posters?tconst=…` for the visible page (≤ 50 IDs), answered from
  `imdb_tmdb_map`; TMDB `/find` only for unknown IDs or expired negatives (concurrency-limited),
  result stored.
- **IMDb → TMDB mapping rules** (`imdb_tmdb_map`):
  - Only a `/find` result of the kind matching the IMDb section counts
    (`movie_results` for section movie, `tv_results` for section tv). If that list is
    empty, the title is "no match" even if the other list has a result.
  - If several results of the right kind exist, take the first.
  - "No match" rows (`tmdb_id IS NULL`) are re-checked when `checked_at` is older than 30 days.
    Positive matches are kept.
- Retry with backoff on 429/5xx; one anime-exclusion function (`screen.service.filter_anime()`)
  on every TMDB result path.

### In-memory caches

All caches live in `core/cache.py`, use `cachetools.TTLCache` with a fixed `maxsize`
(LRU eviction), and count hits/misses.

| Cache | TTL | maxsize |
|---|---|---|
| TMDB trending | 6 h | 50 |
| TMDB search / discover | 1 h | 500 |
| TMDB details (non-stored) | 1 day | 2 000 |
| TMDB recommendations per seed | 1 day | 2 000 |
| For You results | 1 h | 200 |
| CF Access keys | 1 h | 1 |

The admin page shows entry count, maxsize and hit rate per cache.

### Adult content

One policy for all sources:

| Source | Behaviour |
|---|---|
| TMDB search, discover, trending, recommendations | Always `include_adult=false`; no user toggle |
| IMDb Discover | `is_adult` titles hidden unless `user_settings.show_adult` |
| Anime catalog, Trending, For You | `is_adult` entries hidden unless `show_adult` |
| Imports | Imported regardless of the setting |
| Titles already in the user's library, lists, ratings or history | Always visible on Library, Lists, Calendar, Stats and detail pages; the setting only filters discovery surfaces |

## 7. Ratings shown

| Section | Community ratings |
|---|---|
| Movies, TV shows | TMDB + IMDb (rating and votes) |
| TV episodes | TMDB + IMDb (if ≥ 100 votes and numbering matches) |
| Anime | AniList + MAL (score and members) |

## 8. Recommendations (computed on request)

> [!NOTE]
> **De-scoped (R61)**: M6 recommendations (including personal and starter picks, `/for-you` endpoints, scoring formulas, prequel walks, and dismissals) were de-scoped and removed per user decision. The specifications below are preserved for historical reference.

`GET /api/v1/{section}/for-you` runs:

1. **Seeds** (per section):
   - Eligible: titles with a **title-level** rating (position NULL, NULL) ≥ 7, and Completed
     titles without a title-level rating (counted as 7). Season/episode ratings are never seeds.
   - One seed per title. A title that is rated and Completed uses its real rating; a title
     rated < 7 is not a seed even if Completed.
   - Recency = `max(rating.rated_at, library_entries.status_updated_at)`.
   - Take the 30 most recent; fewer is fine.
   - **Cold start:** if the user has **fewer than 3 seeds**, skip steps 2–6 and return
     **Starter picks**: the section's Trending list (TMDB weekly trending for Movies/TV;
     current anime season by MAL members) with the normal filters applied (library,
     dismissed, preferences, adult policy, anime exclusion) and a +2 boost per liked-genre
     match for ordering. Response has `mode: "starter"` (otherwise `mode: "personal"`).
2. **Candidates** — Movies/TV: TMDB `recommendations` per seed (each call cached 1 day,
   fetched concurrently, max 8 in flight). Anime: one SQL query over `anime_recommendations`
   of the seeds.
3. **Score** for candidate *c*, where *S(c)* = seeds that recommend *c*:

   ```
   score(c) = Σ_{s ∈ S(c)} (r_s − 5)
            + 2 × |genres(c) ∩ liked_genres|          # counted once per candidate
            + Σ_{s ∈ S(c)} log(1 + rec_rating(s, c))  # anime only
   ```

   Movies/TV genres = TMDB genres (from `genre_ids` in the list result).
4. **Prequel rule (anime, D-4):** if *c* has a direct PREQUEL the user has not completed,
   walk PREQUEL links back (visited set, max depth 20) to the earliest entry not completed
   whose own prequel is completed or absent. Replace *c* with that entry, keeping *c*'s score
   (sum if several candidates map to it). Drop it if it is in the library or dismissed.
5. **Filters:** in library, dismissed, user preferences (excluded genres/tags/formats,
   min score, year range), adult policy (§6).
   - `min_score` source — Movies/TV: IMDb rating if available, else TMDB `vote_average`
     if `vote_count ≥ 50`; a title with neither fails the filter when `min_score` is set.
     Anime: AniList average score / 10.
6. **Enrich + tie-break** (Movies/TV): take the top 100 by score, resolve them via
   `tmdb_external` (anime keyword filter, IMDb rating), then break ties by IMDb rating.
   Anime ties: MAL score.
7. Return top 50.

### Deadline and partial results

- The whole request has a **3 s deadline** (`asyncio.timeout`).
- A seed whose TMDB call fails or is still pending at **2 s** is dropped; scoring uses the
  seeds that succeeded. Enrichment that misses the deadline leaves candidates unenriched
  (AN-SEG-2 still applied; no IMDb tie-break).
- A partial result is returned with `degraded: true` and the number of seeds used, logged at
  WARNING, and **cached for only 5 min** instead of 1 h.
- If no seed succeeded, return an empty list with `degraded: true` (not an error).

### Diagnostics

At DEBUG level, log per returned candidate: contributing seed IDs and each score component
(seed sum, genre bonus, AniList link bonus, prequel replacement). Not shown in the UI.

### Cache invalidation

Cache key `(user_id, section, data_version)`. Every write that can change recommendations —
library entries, watch events, ratings, dismissals, preferences — in the app **or** in the
worker increments `users.data_version` in the same transaction. **List and list-item changes
do not** (lists are not inputs to recommendations).

## 9. Frontend routes

```
/anime /movies /tv   -> tabs: Library | For You | Trending | Discover
/movies/[id]  /tv/[id]  /tv/[id]/season/[n]  /anime/[anilistId]
/calendar  /stats  /lists  /lists/[id]  /settings  /admin  /about
```

Mobile-first; bottom nav on mobile, side nav on desktop.

## 10. Observability

JSON logs; `/healthz`; worker heartbeat; admin page shows jobs per lane (incl. heartbeat age,
lease lost / reaped counts), `ingestion_runs`, cache stats (§6), and the last successful backup
file name and age, and backup warnings (§2). Alembic migrations run only in the `migrate`
service (§2).

## 11. Uploads

| Limit | Value |
|---|---|
| Max upload size | 50 MB (checked while streaming; reject with 413) |
| Max decompressed size (ZIP / .gz) | 500 MB total |
| Max files in a ZIP | 1 000 |
| Allowed types | Trakt: `.zip`, `.json`; MAL: `.xml`, `.xml.gz` |

- ZIP entries with absolute paths, `..` segments, symlinks or drive letters → reject the upload.
  Never extract to disk by entry name; read entries in memory-bounded streams.
- Stored as `uploads/<user_id>/<uuid>` (random name); the original filename is kept only in
  `import_runs.file_name` and never used as a path. Users can see only their own runs.
- The input file is deleted when the `import_file` job reaches `done` or `failed`.
- Once a day the worker's reaper deletes files in `uploads/` older than 24 h that no
  queued/running job references.
