# PRD — Self-hosted Media Tracker (Trakt replacement)

Status: v8 · Owner: Diogo · Updated 2026-10-12

## 1. Purpose

A self-hosted, customizable replacement for Trakt: track Movies, TV shows and Anime at
episode level, and discover new titles through recommendations, trending lists and custom
filtering. Personal project, runs on a home mini PC.

## 2. Users & access

| ID | Requirement |
|---|---|
| U-1 | Multiple users on one instance (single tenant). |
| U-2 | **Authentication is done by Cloudflare Access.** No passwords, sign-up, sessions or password resets in the app. |
| U-3 | The app trusts only a valid Cloudflare Access JWT in the `Cf-Access-Jwt-Assertion` header (no cookie fallback), verified against the team keys and application AUD. Otherwise 401. |
| U-4 | A user record is created automatically on the first valid request, identified by email. The JWT `sub` is stored and updated on each login. |
| U-5 | Admins are the emails listed in `ADMIN_EMAILS`. Admin can disable or delete users (delete removes all their data; if Access still allows the email, a new empty user is created on next login). The delete confirmation dialog warns that deletion is permanent and cannot be undone. Who may log in is managed in the Access policy. |
| U-6 | All user data is private. |
| U-7 | Users never influence each other's recommendations or trending. |
| U-8 | Dev only: `DEV_AUTH_EMAIL` bypass, refused when `ENV=production`. |

## 3. Structure

Three sections: **Anime**, **Movies**, **TV**. Each has Library, For You, Trending,
Discover. Global pages: Calendar, Stats, Lists, Settings, Admin, About.

## 4. Data sources

| Data | Source | Notes |
|---|---|---|
| Movies, TV | TMDB API | Only titles in someone's library, lists, ratings or history are stored; search, discover, trending are live (cached briefly). |
| IMDb ratings (movies, shows, **episodes**) + IMDb catalog for Discover | IMDb Non-Commercial Datasets: title.ratings, title.basics, title.episode | Only titles with ≥ 100 votes kept. Downloaded on demand by admin. Personal, non-commercial use only. |
| Anime (all formats incl. anime movies) | **AniList Kaggle dataset (primary)** | Downloaded, filtered, cleaned and upserted by an in-app job, on demand. |
| Anime airing schedule (followed, airing entries) | **AniList GraphQL API** | Small daily refresh of next-episode data only. |
| Anime score + members | **MAL API v2** (seasonal endpoint) | On demand. Only mal_id, score, members, URL. |

All data is written directly to Postgres (INGESTION.md).

### 4.1 Anime segregation

- AN-SEG-1 TMDB results with the TMDB "anime" keyword are hidden everywhere (search,
  discover, trending, recommendations, imports). Live lists are filtered on the server before
  the page is returned, so anime never appears, even briefly, and pages stay full
  (ARCHITECTURE §6).
- AN-SEG-2 Fallback, applied immediately on every list: hide TMDB items with genre
  _Animation_ **and** Japanese original language / origin country.
- AN-SEG-3 Admin override table to force-show or force-hide TMDB IDs.
- AN-SEG-4 Trakt-imported anime items are skipped and listed in the import report with a
  prominent warning and count.

### 4.2 Adult content

- AD-1 TMDB (search, discover, trending, recommendations) never returns adult titles
  (`include_adult=false`, no toggle).
- AD-2 IMDb Discover and the anime catalog (Discover, Trending, For You) hide adult titles
  unless the user enables 18+ in Settings (default off).
- AD-3 Imports bring in adult titles regardless of the setting.
- AD-4 Titles already in the user's library, lists, ratings or history always stay visible;
  the setting only filters discovery.

## 5. Tracking

| ID | Requirement |
|---|---|
| T-1 | Statuses: **Watching, Completed, Plan to watch, Dropped**. |
| T-2 | TV: episode-level progress with "next episode". |
| T-3 | **Anime: each AniList entry is tracked on its own** (each season/cour, movie, OVA). Progress = episodes watched. Related entries shown as links. |
| T-4 | Ratings 1–10: Movies on title; TV on **show, season, episode**; Anime on **entry and episode**. Independent, never calculated. |
| T-5 | Rewatches: every play is a separate watch event with a date. |
| T-6 | Watch dates editable; "unknown date" allowed for imports. |
| T-7 | **One notes field per title.** |
| T-8 | Custom ordered lists. **Favourites is a built-in list** (cannot be deleted/renamed). No tags. |
| T-9 | Follow toggle, independent of status; drives the calendar. |
| T-10 | Anime titles in **English**, fallback romaji. |
| T-11 | 18+ handled per §4.2 (default hidden). |
| T-12 | Anime pages show MAL and AniList scores, plus links to both. |
| T-13 | Movies, shows and **episodes** show the IMDb rating and vote count next to TMDB when available. |
| T-14 | Logging a watch or a rating for a title not in the library adds it (Completed for movies, Watching otherwise). |

## 6. Imports

| ID | Requirement |
|---|---|
| I-1 | File uploads: **Trakt** export ZIP/JSON and **MAL** anime list XML (.xml/.xml.gz). No AniList import. |
| I-2 | Re-sync = re-upload; imports are idempotent. |
| I-3 | Conflict rule: **most recent change wins** (DATA_MODEL §8). |
| I-4 | Import report: imported, updated, skipped, unmatched, ambiguous (with reasons). |
| I-5 | No push back. |
| I-6 | MAL statuses map directly; **On-Hold → Watching**. |
| I-7 | An imported watch is skipped if the same title/position already has a watch within ±1 h (any source). |
| I-8 | Upload limits: 50 MB per file, 500 MB / 1 000 files after decompression; unsafe ZIP paths rejected; files deleted after the import finishes; abandoned files removed after 24 h (ARCHITECTURE §11). |
| I-9 | Two imports for the same user are reconciled one after the other, so they can't create duplicate watches. |

## 7. Discovery

| ID | Requirement |
|---|---|
| D-1 | **For You** per section from ratings, history and explicit preferences (ARCHITECTURE §8), computed when the page is opened. No LLM/embeddings/explanations. |
| D-2 | Never crosses sections. |
| D-3 | Preferences in Settings per section: liked genres (boost), excluded genres/tags/formats, min community score, year range. Movies/TV use **TMDB genres**. Preferences apply to For You only. |
| D-4 | Anime: if an entry's direct prequel isn't completed, recommend the **earliest unseen entry** of that chain instead. |
| D-5 | **Trending** — Anime: current season ranked by MAL members (fallback AniList popularity). Movies/TV: TMDB weekly trending, anime excluded. |
| D-6 | **Discover** — Movies/TV: **source switch TMDB / IMDb** (default TMDB). TMDB = live TMDB discover. Anime: local catalog, full filter/sort. |
| D-7 | Library items excluded from For You; **Not interested** button hides permanently (undo in Settings). |
| D-8 | **IMDb Discover** (local imdb_titles): Movies = movie, tvMovie, short, tvSpecial; TV = tvSeries, tvMiniSeries. Filters: year range, genres (IMDb genre list), min rating, min votes, title type, runtime range, title text. Sorts: votes, rating, **weighted rating**, year, title, runtime (asc/desc). Year only — no full release date. 18+ per §4.2. Library and dismissed titles marked or hidden (toggle). |
| D-9 | Weighted rating: WR = (v/(v+m))·R + (m/(v+m))·C, with v = votes, R = rating, m = 1 000 (config), C = mean rating of the section. Precomputed at each IMDb refresh. |
| D-10 | IMDb results show posters fetched from TMDB for the visible page only (loaded after the list). Adding an IMDb result maps it to TMDB; only a TMDB match of the same kind (movie/TV) counts. Titles without such a match, or detected as anime, can't be added (clear message). "No match" is re-checked after 30 days. Some anime may appear in IMDb results (accepted). |
| D-11 | For You never fails because of TMDB: it returns within ~3 s, using the seeds that answered in time, and marks the result as partial. |
| D-12 | **Starter picks:** with fewer than 3 seeds, For You shows the section's trending titles filtered by the user's preferences, labelled "Starter picks — rate a few titles to personalise". Seeds are title-level ratings ≥ 7 and Completed titles (ARCHITECTURE §8). |

## 8. Calendar

| ID | Requirement |
|---|---|
| C-1 | Upcoming episodes/releases for **followed** titles only. |
| C-2 | TV from TMDB, refreshed daily for followed/airing shows. Movies: release date. |
| C-3 | Anime: **estimated** weekly schedule (INGESTION §4), anchored on AniList airing data refreshed daily for followed airing entries; labelled, date only. |
| C-4 | Month and week views; user timezone (default Europe/Zurich). |

## 9. Statistics

- Watch time per section; totals by week / month / year
- Breakdowns by genre, studio, network, decade, country
- Rating distribution; user average vs MAL / AniList / TMDB / IMDb
- Completion and drop rates
- Streaks and activity heatmap
- Yearly recap
- Most-watched actors and directors (Movies/TV)

Stats count every stored watch event (no de-duplication in stats).

## 10. Admin

- On-demand data jobs: **AniList import**, **MAL sync** (`mal_sync`), **IMDb refresh**, **AniList airing refresh**; run history, counts, errors, logs.
- Manage users (list, disable, delete — with a "this is permanent" confirmation, U-5).
- TMDB anime override list.
- Background jobs per lane (incl. heartbeat age, lost leases) and failures.
- In-memory cache stats (entries, max size, hit rate).
- Backups: last attempts with status, file name, size, age; warning if the last success is
  older than 36 h or the last attempt failed.

## 11. Non-functional

| ID | Requirement |
|---|---|
| NF-1 | Docker Compose on an i5 / 16 GB shared mini PC: app + worker + Postgres + backup under ~2.6 GB RAM (limits set); all in-memory caches size-bounded. |
| NF-2 | Responsive web UI; online only. |
| NF-3 | p95 < 300 ms for local data; For You first load after a change may take up to ~2 s, hard limit 3 s (partial results after that). |
| NF-4 | Every request authenticated via CF Access JWT; app port not published on the host. |
| NF-5 | About page: TMDB attribution and _"Information courtesy of IMDb (https://www.imdb.com). Used with permission."_ The app is never made public (IMDb licence). |
| NF-6 | Nightly `pg_dump` of user data (catalog tables schema-only), 14 days kept, on a local volume; every attempt recorded in the database. Restore tested from M0. Off-site copy is out of scope. |
| NF-9 | Schema migrations run once, in a dedicated step, before the app and worker start. |
| NF-7 | Code AI-generated in Google Antigravity, guided by AGENTS.md and .agents/rules/. |
| NF-8 | Background jobs survive a worker crash: stale jobs are retried (max 3 attempts), a job reassigned to a new run can't be completed by the old one, and every job is safe to run twice. |

## 12. Out of scope (v1)

Social, notifications, LLMs/embeddings, streaming availability, offline, native apps,
push-back sync, off-site backups, scheduled **bulk** ingestion jobs (AniList dataset, MAL,
IMDb), AniList list import, tags, anime season grouping, voice actors, other IMDb files
(principals, crew, akas, names), app-managed passwords, precomputed recommendation tables,
HTML scraping, TMDB `/changes`-based refresh, TMDB↔IMDb genre mapping, adult TMDB results.
