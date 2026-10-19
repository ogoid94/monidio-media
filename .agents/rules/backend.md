---
trigger: glob
globs: backend/**/*.py
description: Backend conventions for FastAPI/SQLAlchemy code
---

# Backend rules

## Structure

- Modules: users, catalog, ingestion, screen, anime, tracking, imports, discovery, calendar,
  stats, admin. Each has router.py (HTTP only), service.py (public API), models.py, schemas.py.
- screen never imports anime; anime may import screen.service only (for read-only TMDB show/season comparison lookups); others use them only via service.py.
- catalog imports only core. ingestion imports only core and catalog.service.
  core imports no feature module.

## Media identity

- All user data references media_id (table media). Never add per-section foreign keys
  or text keys to user tables.
- Positions are (season_number, episode_number), both nullable (DATA_MODEL §6). Validate
  in the service layer: TV may use both; anime only episode_number; movies neither.
- Create media rows only through catalog.service (`get_or_create`, `bulk_upsert_anime`).
  catalog never fetches external data.
- Store Movies/TV details only through `screen.service.ensure_stored()`, and only when a title
  enters a library, list, rating or watch history. Dismissals create the media row only.
- The first watch event or rating for a title creates its library entry
  (movies Completed, else Watching).

## Auth

- No passwords or sessions. Every route except /healthz uses core/auth.py: read only the
  `Cf-Access-Jwt-Assertion` header (no cookie), verify signature, aud, iss, exp.
- Identify users by email; store/update `cf_sub` from the JWT `sub`. Auto-create user + Favourites.
- `is_admin` = email in `ADMIN_EMAILS`; never stored.
- DEV_AUTH_EMAIL only when ENV != production.
- Every query filtered by user_id; admin routes check is_admin.

## API

- /api/v1, typed Pydantic models, no raw dicts. Domain errors from core/errors.py.
- Pagination: limit (max 100) + keyset cursor on `(sort_value, unique id)`; never OFFSET.

## Database

- SQLAlchemy 2 async style; no lazy loading in async paths.
- Every schema change = Alembic migration; never edit applied migrations.
- timestamptz in UTC. Use UNIQUE NULLS NOT DISTINCT where positions are in a key.
- All user tables: FK to users with ON DELETE CASCADE.
- Create the indexes listed in DATA_MODEL; check new screen queries with `EXPLAIN ANALYZE`.
- Preferences = user_settings.preferences JSON, always read/written through its Pydantic model.
  Movie/TV genres are TMDB genre names.

## Caching

- All in-memory caches in core/cache.py: `cachetools.TTLCache` with the TTL and `maxsize`
  from ARCHITECTURE §6. Never use an unbounded dict as a cache. Count hits/misses.
- Recommendations: computed on request, cached 1 h by `(user_id, section, data_version)`;
  degraded results cached 5 min.
- Writes to library entries, watch events, ratings, dismissals or preferences — in the app or
  the worker — increment `users.data_version` in the same transaction. List writes don't.

## Jobs

- Long work (ingestion, imports, TMDB refresh) goes into the jobs table, never inside a request.
- Lanes in core/jobs.py: `bulk` (anilist_ingest, mal_sync, imdb_refresh) concurrency 1;
  `other` (tmdb_refresh_library, import_file) concurrency 2.
- Claim sets a new `lease_token`. Heartbeat (every 30 s, own task/thread) and finish use
  `WHERE id = :id AND lease_token = :token`; 0 rows → stop, roll back, log `lease_lost`.
- CPU-heavy parsing runs in `asyncio.to_thread`.
- Every handler is safe to run twice: clean own leftovers first, then upsert/idempotent writes.
- APScheduler (worker only) only enqueues.
- Enqueue only with `INSERT … ON CONFLICT DO NOTHING RETURNING id` (partial unique index on
  active jobs per type, except `import_file`). Never check-then-insert. Admin "already
  running" → 409.
- Never run Alembic from app or worker; only the `migrate` service does. App and worker exit
  at startup if the DB revision isn't the code's head.

## Recommendations

- Seeds: title-level ratings ≥ 7 + unrated Completed (= 7), one per title, recency =
  max(rated_at, status_updated_at), max 30. Fewer than 3 seeds → Starter picks
  (`mode: "starter"`).
- 3 s request deadline; drop seeds not answered by 2 s; return partial results with
  `degraded: true` instead of an error. Log score components per candidate at DEBUG.

## External calls

- TMDB only via screen/tmdb_client.py, always `include_adult=false`; all results through
  screen.service.filter_anime() (AN-SEG-2 + overrides immediately; keyword check via
  `tmdb_external`).
- Details calls use `append_to_response`. Live lists (search, discover, trending) are
  assembled server-side (ARCHITECTURE §6): page of 20, resolve each kept item via
  `tmdb_external` before returning, max 8 in flight, max 5 upstream pages and 3 s per request,
  cursor = last consumed upstream item. Never return an item whose anime status is unknown.
- IMDb → TMDB `/find`: accept only results of the kind matching the IMDb section; re-check
  "no match" after 30 days.
- MAL only via the seasonal HTML scraper client (`app/ingestion/mal/`); AniList GraphQL only in `app/ingestion/anilist/client.py`.

## Adult content

- Follow ARCHITECTURE §6 (Adult content): `show_adult` filters discovery surfaces only
  (IMDb Discover, anime Discover/Trending/For You). Never hide titles the user already tracks.

## Imports

- Reconciliation transactions take `pg_advisory_xact_lock(hashtext('import'), user_id)` first.

## Uploads

- Follow ARCHITECTURE §11: 50 MB streamed limit (413), 500 MB / 1 000 files decompressed,
  reject absolute/`..`/symlink ZIP entries, store as `uploads/<user_id>/<uuid>`, never use the
  original filename as a path, delete on job end. Parse MAL XML with lxml
  (`resolve_entities=False`, `no_network=True`). Never add BeautifulSoup or any HTML scraper
  (except `beautifulsoup4` in `app/ingestion/mal/` for seasonal stats).

## Tests

- pytest + Postgres test container; fixtures for TMDB, Kaggle CSV sample, IMDb TSV sample,
  MAL seasonal HTML fixture, AniList GraphQL JSON (no live network).
- Required: CF Access auth (header only, cookie rejected, ADMIN_EMAILS, sub stored), user
  isolation, cascade delete, position validation, auto library entry, AniList cleaning +
  upsert, MAL seasonal scraper mapping, AniList airing update, IMDb filter + type/section mapping + episode
  mapping + swap, IMDb discover filters/sorts + weighted rating + keyset pagination,
  IMDb→TMDB mapping (kind match, negative re-check), tmdb_external resolution, import parsers +
  conflict rule + ±1 h dedupe + play_index idempotency + concurrent imports per user, upload limits, anime exclusion, adult
  policy, recommendation scoring + seeds + Starter picks + prequel replacement + data_version
  invalidation + deadline and partial results, live list page assembly (full pages, cursor),
  job lanes + lease + reaper + enqueue de-duplication, anime_view airing precedence, cache maxsize, calendar estimate.
- Plus the failure tests listed per milestone in ROADMAP.
