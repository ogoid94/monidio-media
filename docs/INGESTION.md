# Data ingestion & user imports

All catalog data is written **directly to Postgres** by worker jobs. No SQLite, no
subprocess, no HTML scraping (except MAL seasonal HTML scraping in `app/ingestion/mal/`).
Bulk jobs are started from the Admin page; `anilist_airing` also runs daily (enqueued by
APScheduler in the worker).

| Job | Lane | Source | Writes |
|---|---|---|---|
| `anilist_ingest` | bulk | Kaggle dataset `calebmwelsh/anilist-anime-dataset` (~430 MB CSV) | `media` (via `catalog`), `anime_entries`, `anime_tags`, `anime_relations`, `anime_recommendations` |
| `mal_sync` | bulk | MAL seasonal HTML scraper | `mal_stats` |
| `imdb_refresh` | bulk | `datasets.imdbws.com`: `title.ratings.tsv.gz`, `title.basics.tsv.gz`, `title.episode.tsv.gz` | `imdb_ratings`, `imdb_titles`, `imdb_episodes` |
| `anilist_airing` | other | AniList GraphQL API | `anime_airing_state` |

Every run writes an `ingestion_runs` row (source, start/end, counts, status, log tail).
One run per source at a time.

**Common job rules** (ARCHITECTURE §5):

- Heartbeat every 30 s with the lease token; stop and roll back if the lease is lost.
- CPU-heavy parsing (CSV/TSV/XML) runs in `asyncio.to_thread` so the heartbeat keeps running.
- **Safe to run twice.** Each job starts by removing its own leftovers from a previous attempt
  (its files in `downloads`, `imdb_*_new` tables). All writes are upserts or idempotent.

## 1. `anilist_ingest`

Module: `backend/app/ingestion/anilist/`.

1. **Clean leftovers**, then **download** the latest dataset with `kagglehub`
   (`calebmwelsh/anilist-anime-dataset`; public dataset, zero credentials required),
   with `KAGGLEHUB_CACHE` set to the `downloads` volume. Always runs a full load.
2. **Stream** the CSV row by row (`csv` module, raised `field_size_limit`); never load the file
   into memory. Ignore heavy columns: `characters`, `staff`, `reviews`, `stats_*`,
   `streamingEpisodes`, `externalLinks`, `rankings`, trailer fields.
3. **Filter**: keep `type = ANIME`; drop rows without `id` or without any title.
4. **Clean**
   - Description: strip HTML, `<br>` → newline, unescape entities.
   - Dates: `startDate_*` / `endDate_*` → ISO dates (year-only allowed).
   - Numbers: `episodes`, `duration`, `seasonYear`, `idMal` from float strings to int.
   - JSON columns (`genres`, `synonyms`, `tags`, `studios`, `relations`, `recommendations`,
     `nextAiringEpisode`) via `json.loads`; invalid JSON → empty + warning count.
   - Studios: animation studios, main first. Tags: all, with rank, category, spoiler flags.
   - Relations: only `node.type = ANIME`. Recommendations: `(rec_anilist_id, rating)`.
   - Cover: `coverImage_extraLarge` → `large` → `medium`; `coverImage_color`.
5. **Load in batches of 1 000 rows**, one transaction per batch:
   - `catalog.service.bulk_upsert_anime(batch_ids)` → `{anilist_id: media_id}`.
   - `INSERT … ON CONFLICT (anilist_id) DO UPDATE` into `anime_entries` for every row
     (all dataset fields, including the dataset's own status/episodes/airing values).
     Never touch `anime_airing_state`.
   - For the batch's IDs: delete and re-insert `anime_tags`, `anime_relations`,
     `anime_recommendations`.
   - Entries missing from the dataset are never deleted.
6. **Validate**: if more than 5 % of rows are rejected, mark the run failed (batches already
   written stay; the next run overwrites them).
7. **Clean up** the downloaded dataset from the `downloads` volume.
8. No cache clearing needed: catalog changes don't change user data, and recommendation
   results expire within 1 h.

## 2. `mal_sync` (MAL seasonal HTML scraper)

Module: `backend/app/ingestion/mal/`.
Scrapes MAL seasonal directory pages (`https://myanimelist.net/anime/season/{year}/{season}`) via `httpx` and parses anime cards (`div.js-anime-category-producer`) with `beautifulsoup4` in `asyncio.to_thread`. Stores only `mal_id`, score, members and URL. Historical baseline stats can be seeded directly from CSV via `backend/scripts/seed_mal_csv.py`.

- Request `GET https://myanimelist.net/anime/season/{year}/{season}` with standard browser headers and polite 2.0–4.0s jitter between requests.
- Map: card link `/anime/(\d+)` → `mal_id`, `.js-score` → `score` (NULL if absent or N/A), `.js-members` → `members` (handles compact numbers like `124K`, `1.2M`), `mal_url` = `https://myanimelist.net/anime/{mal_id}`.
- Seasons: default **current year − 1 to next season**.
- Upsert into `mal_stats` (`refreshed_at = now()`). A title appearing in several seasons updates the same row.
- Retry with exponential backoff on 403, 429, or 5xx; abort after 5 consecutive failures (`MalSyncAbortError`). 404 responses (unannounced future seasons) are gracefully skipped.
- Rows without a matching `anime_entries.mal_id` are kept but never shown.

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

**IMDb titles in Discover** (PRD D-8): `imdb_titles` has no posters, synopses or anime flag.
Posters come from TMDB `/find/{tconst}?external_source=imdb_id` for the results on screen
only, stored in `imdb_tmdb_map`:

- Only results of the kind matching the IMDb section count (`movie_results` for movie,
  `tv_results` for tv); first result of that kind wins. No result of that kind → "no match".
- "No match" is re-checked after 30 days; positive matches are kept.

Adding an IMDb result to a library resolves the TMDB title via the same map / `/find` and then
calls `screen.service.ensure_stored()`; if TMDB has no match of the right kind, or the match is
anime (anime filter), the add is refused with a message.

## 4. `anilist_airing` (followed airing entries)

Module: `backend/app/ingestion/anilist_airing/`. Daily at 04:30 and from the Admin page.

- Target: entries with status `RELEASING` or `NOT_YET_RELEASED` that at least one user follows.
- Query the AniList GraphQL API (`https://graphql.anilist.co`) with `Page(media(id_in: […]))`,
  up to 50 IDs per request, for `status`, `episodes`, `nextAiringEpisode { episode airingAt }`,
  `startDate`, `endDate`.
- Upsert one `anime_airing_state` row per returned entry with those fields and
  `refreshed_at = now()`. Never write `anime_entries`. Entries AniList no longer returns keep
  their last row. Respect rate-limit headers; back off on 429.
- No other AniList data is fetched (the Kaggle dataset stays the primary source).

### Anime calendar estimate

For followed entries with status `RELEASING` or `NOT_YET_RELEASED`:

- All fields read from `anime_view` (airing state first, dataset fallback).
- Anchor = (`next_airing_episode`, `next_airing_at`) if not in the past, otherwise
  (episode 1, `start_date`).
- Episode *n* date = anchor + 7 × (n − anchor episode) days, up to `episodes`
  (or 12 weeks ahead if unknown). Shown as "estimated", date only.

## 5. User imports

All imports run as `import_file` jobs (lane `other`) and finish with a report. Uploads follow
the limits and storage rules in ARCHITECTURE §11; the input file is deleted when the job
reaches `done` or `failed`.

Titles are resolved to a `media_id` via `catalog.service.get_or_create()`, and Movies/TV are
stored via `screen.service.ensure_stored()`. Writes to library entries, watch events and
ratings increment `users.data_version`; list writes don't.
Watch-event de-duplication follows DATA_MODEL §8 (±1 h, any source). Reconciliation
transactions take the per-user advisory lock (DATA_MODEL §8, Concurrency), so two imports for
the same user never run their duplicate checks at the same time.
Imports ignore the `show_adult` setting (ARCHITECTURE §6, Adult content).

### Trakt (export ZIP or its JSON files)

| File(s) | Mapped to |
|---|---|
| `history-*.json` | `watch_events` (one per play, with `watched_at`) |
| `ratings-movies/shows/seasons/episodes-*.json` | `ratings` at the matching position |
| `watchlist-*.json` | status *Plan to watch* |
| `lists-*.json` | custom `lists` / `list_items` |
| `watched-*` | only to derive status when history is incomplete |

- Matching by TMDB ID (fallback IMDb/TVDB via TMDB `find`).
- **Anime items are skipped.** The report shows a prominent warning with the count and the
  list of skipped titles, suggesting a MAL import for anime history.
- Status: all aired episodes watched → Completed; some → Watching.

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
