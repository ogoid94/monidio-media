# Data ingestion & user imports

All catalog data is written **directly to Postgres** by worker jobs. No SQLite, no
subprocess, no HTML scraping (except MAL seasonal HTML scraping in `app/ingestion/mal/`).
BoardGameGeek is never accessed by the app (§6).
Bulk jobs are started from the Admin page; `anilist_ingest` (04:30) and `anibridge_sync` (04:45) also
run daily, and the weekly refresh runs all but the board games every Sunday at 03:00 if it is switched
on (ARCHITECTURE §5; enqueued by APScheduler in the worker).

| Job | Lane | Source | Writes |
|---|---|---|---|
| `anilist_ingest` | bulk | One-time Kaggle CSV baseline + daily AniList GraphQL API | `media` (via `catalog`), `anime_entries`, `anime_tags`, `anime_relations`, `anime_recommendations` |
| `mal_sync` | bulk | MAL seasonal HTML scraper | `mal_stats` |
| `imdb_refresh` | bulk | `datasets.imdbws.com`: `title.ratings.tsv.gz`, `title.basics.tsv.gz`, `title.episode.tsv.gz` | `imdb_ratings`, `imdb_titles`, `imdb_episodes` |
| `anibridge_sync` | bulk | AniBridge GitHub release: `mappings.json` | `anibridge_dataset_meta`, `anibridge_mappings` |

Every run writes an `ingestion_runs` row (source, start/end, counts, status, log tail).
One run per source at a time.

**Common job rules** (ARCHITECTURE §5):

- Heartbeat every 30 s with the lease token; stop and roll back if the lease is lost.
- CPU-heavy parsing (CSV/TSV/XML) runs in `asyncio.to_thread` so the heartbeat keeps running.
- **Safe to run twice.** Each job starts by removing its own leftovers from a previous attempt
  (its files in `downloads`, `imdb_*_new` tables). All writes are upserts or idempotent.

## 1. `anilist_ingest`

Module: `backend/app/ingestion/anilist/`. Scheduled daily at 04:30 Europe/Zurich and triggerable from Admin.

1. **First Run (Empty `anime_entries`, or a first run that stopped halfway)**:
   - `ingestion_runs.counts.first_load` is `started` while the empty catalogue is filled and `done`
     afterwards. After a run that stayed at `started`, the next one loads the whole dataset again.
   - Downloads and streams the public Kaggle dataset with `kagglehub` (`calebmwelsh/anilist-anime-dataset`; ~430 MB CSV, zero credentials required), with cache in the `downloads` volume.
   - Streams CSV row-by-row in batches of 1,000, cleaning titles, descriptions, dates, numbers, JSON tags/relations/recommendations. Rejection rate > 5% fails the run.
   - Upserts into `media`, `anime_entries`, and child tables.
   - Cleans up downloaded files from `downloads/`.
   - Immediately runs the AniList GraphQL sync from `2025 FALL` through `next_season`.
2. **Subsequent Runs (Daily & Admin Trigger)**:
   - Skips Kaggle completely.
   - Reads `(watermark_year, watermark_season)` from the last successful `ingestion_runs` row (defaulting to `(2025, "FALL")` if absent).
   - Syncs via AniList's public GraphQL API (`https://graphql.anilist.co`):
     - **Seasonal window**: all seasons from `min(watermark - 1, current - 1)` through `current + 1`.
     - **Non-seasonal formats**: Movies, ONAs, OVAs, Specials (`[MOVIE, OVA, ONA, SPECIAL, TV_SHORT]`) by `startDate` year range.
     - **Long-running / followed airing entries**: any `anime_entries` still marked `RELEASING` or followed `NOT_YET_RELEASED` not already in the seasonal pass, fetched in `id_in` batches of 50.
   - Upserts all entries directly into `anime_entries` (including live `status`, `episodes`, `next_airing_episode`, `next_airing_at`).
   - Updates watermark in `ingestion_runs.counts`.
3. **Uploaded file** (`POST /api/v1/admin/anime/upload`, no longer on the Admin page, R112): the job gets a file instead of downloading one.
   - CSV (commas, semicolons or tabs) or a ZIP, of which the largest CSV is read without unpacking
     it to disk. Column names as in the Kaggle dataset; only `id` and one title column are required.
     A file without `type` counts as anime only. "Hentai" entries are 18+ even without `isAdult`.
   - Known anime are updated; empty cells and missing columns never erase anything.
   - Then the GraphQL sync runs as after the first run. If AniList can't be reached, the loaded data
     stays, the run is `done` with a note, and the next sync starts where the file ends.
   - The number of loaded rows is written to `ingestion_runs.counts` after every batch.
     22 000 anime (500 MB) take about 80 seconds and 160 MB of memory.
4. Respects rate-limit headers; exponential backoff on 429/5xx.
5. No cache clearing needed: catalog changes don't change user data.

## 2. `mal_sync` (MAL seasonal HTML scraper)

Module: `backend/app/ingestion/mal/`.
Scrapes MAL seasonal directory pages (`https://myanimelist.net/anime/season/{year}/{season}`) via `httpx` and parses anime cards (`div.js-anime-category-producer`) with `beautifulsoup4` in `asyncio.to_thread`. Stores only `mal_id`, score, members and URL. Statistics of older anime come from an uploaded file (below) or `backend/scripts/seed_mal_csv.py`.

- Request `GET https://myanimelist.net/anime/season/{year}/{season}` with standard browser headers and polite 2.0–4.0s jitter between requests.
- Map: card link `/anime/(\d+)` → `mal_id`, `.js-score` → `score` (NULL if absent or N/A), `.js-members` → `members` (handles compact numbers like `124K`, `1.2M`), `mal_url` = `https://myanimelist.net/anime/{mal_id}`.
- Seasons: default **current year − 1 to next season**.
- Upsert into `mal_stats` (`refreshed_at = now()`). A title appearing in several seasons updates the same row.
- Retry with exponential backoff on 403, 429, or 5xx; abort after 5 consecutive failures (`MalSyncAbortError`). 404 responses (unannounced future seasons) are gracefully skipped.
- Rows without a matching `anime_entries.mal_id` are kept but never shown.
- **Uploaded file** (Admin page, PRD §10): the job loads a file and doesn't contact MAL.
  - CSV (commas, semicolons or tabs) or a ZIP, of which the largest CSV with fitting columns is read.
    Upper/lower case and separators in column names don't matter. Needed: an ID (`mal_id`, `idMal`,
    `anime_id`, `id`, `uid`) and `score` (or `mean`) or `members` (or `num_list_users`). Optional:
    the link (`mal_url`, `anime_url`, `url`); links to other sites are replaced.
  - The file replaces stored values, an empty score or member count doesn't. Loaded in one
    transaction. The report counts loaded, matched (in `anime_entries`) and rejected rows.

## 3. `imdb_refresh`

Module: `backend/app/ingestion/imdb/`. Personal, non-commercial use only; About page must
show *"Information courtesy of IMDb (https://www.imdb.com). Used with permission."*

1. **Clean leftovers:** `DROP TABLE IF EXISTS imdb_ratings_new, imdb_titles_new,
   imdb_episodes_new` and delete old IMDb files in `downloads`.
2. Download `title.ratings.tsv.gz`, `title.basics.tsv.gz` and `title.episode.tsv.gz` to the
   `downloads` volume.
3. Read `title.ratings` streamed; keep rows with `numVotes ≥ IMDB_MIN_VOTES` (default 100);
   remember kept `tconst`s in a Python `set`.
4. Read `title.basics` streamed; keep rows whose `tconst` is in the set **and** whose
   `titleType` is one of `movie, tvMovie, short, tvSpecial, tvSeries, tvMiniSeries`.
   Parse `\N` as NULL, `genres` (comma list, max 3) into an array, `isAdult` to bool.
   Derive `section`: `tvSeries`/`tvMiniSeries` → `tv`, all others → `movie`.
   Copy `rating` and `votes` onto the row.
5. Read `title.episode` streamed; keep rows whose `tconst` is in the ratings set and whose
   season and episode are numeric.
6. **Load into new tables, then swap:**
   1. Create `imdb_ratings_new`, `imdb_titles_new`, `imdb_episodes_new` (no indexes).
   2. `COPY` the filtered rows in.
   3. Compute `C` per section (mean rating) and
      `UPDATE imdb_titles_new SET wr = (v/(v+m))·R + (m/(v+m))·C` with `m = IMDB_WR_M`.
   4. Build PKs, FK, indexes; `ANALYZE` the new tables.
   5. One short transaction: drop the old tables, rename `*_new` → live names
      (and their indexes/constraints).
   Readers see the old data until the swap; no table bloat. If anything fails before step 5,
   the live tables are untouched and the next run drops the leftovers.
7. Delete the downloaded files.

**Matching (no title matching):** movies/shows by `imdb_id`; episodes by the show's `imdb_id`
+ season + episode. Numbering differences (specials, absolute numbering) or < 100 votes →
no IMDb rating for that episode.

**IMDb titles in Discover** (PRD D-8, D-10): `imdb_titles` has no posters, synopses or anime flag.
Discover queries resolve TMDB `/find/{tconst}?external_source=imdb_id` mappings server-side in
bounded batches and store results in `imdb_tmdb_map`:

- Only results of the kind matching the IMDb section count (`movie_results` for movie,
  `tv_results` for tv); first result of that kind wins. No result of that kind → "no match".
- Confirmed anime (AN-SEG-1/2/3 + AniBridge) and confirmed "no match" rows (`tmdb_id IS NULL`)
  are excluded from IMDb Discover results; transient TMDB `/find` failures degrade gracefully
  without caching a negative row.
- "No match" is re-checked after 30 days; positive matches are kept.

Adding an IMDb result to a library resolves the TMDB title via the same map / `/find` and then
calls `screen.service.ensure_stored()`; if TMDB has no match of the right kind, or the match is
anime (anime filter), the add is refused with a message.

## 4. `anibridge_sync` (AniBridge Cross-Provider Episode Mappings)

Module: `backend/app/ingestion/anibridge/`. Scheduled daily at 04:45 Europe/Zurich and triggerable from Admin.
Downloads `mappings.json` from the AniBridge repository release. Parses and validates `$meta`, descriptors (`anilist:{id}`, `tmdb_show:{id}:s{n}`, `tvdb_show:{id}:s{n}`, `tmdb_movie:{id}`), ranges (`e1`, `1-12`, `13-`, `1-6,8-13|2`, `1-12|-2`), and ratios.
`anibridge_mappings` also resolves TMDB episode air dates and titles for followed anime entries on the Calendar (PRD C-3, R62).
Atomic replacement in a single database transaction:
- Replaces all rows in `anibridge_mappings` and upserts `anibridge_dataset_meta`.
- If download, JSON parsing, or validation fails, transaction rolls back and the last valid dataset remains completely intact.
- Writes an `ingestion_runs` row with source `'anibridge'`.

## 5. User imports

All imports run as `import_file` jobs (lane `other`) and finish with a report. Uploads follow
the limits and storage rules in ARCHITECTURE §11; the input file is deleted when the job
reaches `done` or `failed`.

Titles are resolved to a `media_id` via `catalog.service.get_or_create()`, and Movies/TV are
stored via `screen.service.ensure_stored()`.
Watch-event de-duplication follows DATA_MODEL §8 (±1 h, any source). Reconciliation
transactions take the per-user advisory lock (DATA_MODEL §8, Concurrency), so two imports for
the same user never run their duplicate checks at the same time.
Imports ignore the `show_adult` setting (ARCHITECTURE §6, Adult content).

### Trakt (export ZIP or its JSON files)

| File(s) | Mapped to |
|---|---|
| `history-*.json` / `watched-history-*.json` | `watch_events` (one per play, with `watched_at`) |
| `ratings-movies/shows/seasons/episodes-*.json` | `ratings` at the matching position |
| `watchlist-*.json` / `lists-watchlist-*.json` | status *Plan to watch* |
| `lists-*.json` | custom `lists` / `list_items` |
| `watched-movies*` / `watched-shows*` | only to derive status when history is incomplete (`watched-playback.json` ignored) |

- Matching by TMDB ID (fallback IMDb/TVDB via TMDB `find`).
- **Anime** (PRD I-10): titles that AN-SEG-1/2/3 or AniBridge identify as anime are not stored as
  TMDB titles. `app/anime/show_lookup.py` turns each TMDB episode into its AniList episode with
  `anibridge_mappings`, in both directions of the mapping:
  - One TMDB episode that AniList splits logs all its parts. An AniList episode that TMDB splits
    is logged with its last part.
  - A TMDB episode that several AniList entries claim is not guessed.
  - Mappings without an end are followed up to the last episode in the export.
  - Left out and reported per title, with the episodes and the reason: no exact match, season or
    show ratings of several entries, movies that several entries claim. If no mappings
    are loaded at all, the report says to run the AniBridge sync first.
- Status: all aired episodes watched → Completed; some → Watching (anime: per AniList entry).

### MAL (`animelist_*.xml` or `.xml.gz`)

| XML field | Mapped to |
|---|---|
| `series_animedb_id` | `anime_entries.mal_id` → `media_id` (unmatched → report; several matches → "ambiguous", skipped) |
| `my_status` | Watching, Completed, Plan to Watch, Dropped direct; **On-Hold → Watching** |
| `my_score` (0 = unrated) | rating at position (NULL, NULL) |
| `my_watched_episodes` | watch events for episodes 1..n (last one dated with finish date if known) |
| `my_start_date`, `my_finish_date` | event dates / conflict timestamps (`0000-00-00` = unknown); date-only → 12:00 user timezone |
| `my_times_watched` | extra completed passes (unknown dates, `play_index` 2..n+1) |
| `my_comments` | notes |
| `my_tags` | ignored |

Parse XML with `lxml` (`resolve_entities=False`, `no_network=True`), i.e. entity resolution
and network access disabled.

### HowLongToBeat (`.csv`, video games)

The columns are those of a real export (December 2026). Upper/lower case, spaces and punctuation
in their names don't matter.

| Column | Mapped to |
|---|---|
| `Title` (required) | the IGDB game with exactly this name; `Name (2017)` also matches the release year |
| `Platform` | decides between games of the same name; saved as the platform, with IGDB's name for it |
| `Playing`, `Completed`, `Retired`, `Backlog` (at least one) | status Watching, Completed, Dropped, Plan to watch; marked with `X`, the first one in this order wins |
| `Completed` + `Completion Date` | one playthrough, 12:00 user timezone, or without a date |
| `Progress`, `Main Story`, `Main + Sides`, `Completionist`, `Co-Op`, `Multi-Player` | hours played: the longest one (`12:30:05`; `--` = none) |
| `Review` | rating: 0–100 becomes 1–10, halves are rounded up (75 → 8); 0 = unrated |
| `General Notes`, `Review Notes`, `Retired Notes` | notes |
| `Updated` | conflict timestamp, else the completion date. The file names no timezone; the times fit UTC and are read as such |

- Not used: speedrun times, notes on single times, `Storefront`, `Playthrough`, `Start Date`, `Added`.
- Values that can't be read are left out with a warning.
- Whole games are searched first. If none has the title, editions and collections are: an edition
  ("Definitive Edition") is saved as the main game IGDB links it to, a collection as itself.
- Games of the same name that the platform doesn't tell apart (backlog rows usually have none): the
  one with at least ten times as many IGDB ratings as each other one is used, and the report says
  so. Otherwise the title is reported as ambiguous.
- Rows only on Replay or a custom list are reported, not imported.
- The same game on several platforms is one title: the most active row sets the status, hours,
  rating and notes; every completed row counts as a playthrough.
- Unreleased games become Plan to watch, without a playthrough or rating (S-13).
- All titles are matched before anything is written: if IGDB fails, the import fails and changes
  nothing. At most 5 000 rows; IGDB allows 4 requests/s, so 500 games take 2 to 5 minutes.

## 6. `boardgame_import` (board game CSV)

Module: `backend/app/boardgames/`. An admin uploads a CSV on the Admin page (limits:
ARCHITECTURE §11); the job runs in lane `other` and writes an `ingestion_runs` row with source
`boardgames`. The app never requests anything from BoardGameGeek.

- UTF-8 CSV with a header, separated by commas, semicolons or tabs (Excel writes semicolons in
  many countries). Required columns: ID, title, year. Two layouts are understood:

| Field | Own file | BGG rankings CSV |
|---|---|---|
| BGG ID, title, year | `id`, `name`, `year_published` | `id`, `name`, `yearpublished` |
| Geek rating, average, ratings, rank | `geek_rating`, `average_rating`, `users_rated`, `overall_rank` | `bayesaverage`, `average`, `usersrated`, `rank` |
| Subdomains | `subdomains` (`; `-separated names such as `Strategy Games`) | taken from the ranks |
| Ranks per subdomain | `sub_ranks`, e.g. `Strategy Game Rank: 12; Family Game Rank: 40` | `strategygames_rank`, `familygames_rank`, `thematic_rank`, `partygames_rank`, `abstracts_rank`, `wargames_rank`, `childrensgames_rank`, `cgs_rank` |
| Expansion marker | `subtype` other than `boardgame` | `is_expansion` = 1 |
| Everything else | `alternate_names`, `min_players`, `max_players`, `best_players`, `min_playtime`, `max_playtime`, `min_age`, `weight`, `designers`, `categories`, `mechanics` (`; `-separated), `short_description`, `description`, `image_url` | — |

- Empty, `None` and `N/A` cells, and 0 where it means "unknown", count as empty and never
  replace stored values.
- Every game in the file is imported (PRD S-8), expansions are skipped. The file is read and
  written in batches of 500, so its length doesn't matter for the memory: 175 000 games, more than
  BGG's whole rankings file, take about 30 seconds.
- Only BGG's eight subdomains are known; other names in `subdomains` are ignored.
- Rejected rows (no ID, title or valid year) are counted and the first 20 listed in the run log.
  A file without the required columns, where every row is rejected, or that turns out to be
  unreadable halfway, fails without changing anything. All writes are one transaction.

## 7. `book_refresh` and `game_refresh`

- `book_refresh`: books older than 30 days, 50 per `search.json` request (authors, year, pages,
  cover). The description is only fetched when a book is stored.
- `game_refresh`: 200 per IGDB request; also stores tracked games that are missing after a restore,
  and completes those without `details` (added by an import). Games that were only viewed are never
  stored. Opening the page of an outdated game refreshes it as well; if IGDB doesn't answer within
  4 seconds, the stored data is shown.
- Failed batches keep the stored data and are retried the next night.

## 8. `remote_sync` (Stremio and Nuvio)

Module: `backend/app/sync/`. Lane `other`. Reads what changed in each connected account, applies it,
then sends the app's changes if the user allowed that (PRD §14).

**Reading**

| | Stremio | Nuvio |
|---|---|---|
| Changed titles | `datastoreMeta` (ID and time of change), then `datastoreGet` for the new ones, 100 at a time | Two event numbers; the library and history are only downloaded when one has changed |
| Watched movie | `timesWatched` or `flaggedWatched`, date `lastWatched` | One row with its date |
| Watched episodes | `state.watched`: a list of bits in the order of Cinemeta's episodes. The last watched one tells by how much the list has shifted since. If it is gone, the title is reported instead of guessed | One row per episode with its date |
| Dates | Only of the episode played last. Those that became watched since the last sync get the same date, all others none | Exact; a later date is another play |

- **Full pass** (every title without a match is tried again): the first sync, **Sync now**, once a
  day, and after new AniBridge data. Connecting starts `anibridge_sync` if TVDB numbers are missing.
- IDs: `tt…` is looked up on TMDB, `tmdb:…` is used directly, others are reported.
- Each title is saved in its own transaction (locks: import, then tracking) together with its
  `sync_items` row, so a killed job goes on where it stopped. Duplicates: DATA_MODEL §8.
- If TMDB or Cinemeta doesn't answer, the title stays untouched for the next sync.

**Sending** (only additions)

- Everything of the app that `sync_items` doesn't have; after a full pass all titles, otherwise those
  changed since the last upload. IDs: the known one, else IMDb, for Nuvio also TMDB.
- Stremio: items are read again right before writing, unknown fields are kept, `lastWatched` only
  moves forward, and an item whose list of watched episodes can't be read is never written.
- A title that Cinemeta or TMDB doesn't answer for is skipped and tried again by the next sync; the rest is
  sent. After three failures in a row no more titles are looked up there in that sync.
- Anime: AniList episodes become the show's episodes (TVDB numbers), as far as Cinemeta has them.
