---
trigger: model_decision
description: Apply when working on the AniList, AniList airing, MAL or IMDb ingestion jobs, or user imports (Trakt, MAL)
---

# Data ingestion rules

- Follow @../../docs/INGESTION.md exactly. Jobs live in backend/app/ingestion/ and write
  directly to Postgres. No SQLite, no subprocess, no HTML scraping (except MAL seasonal HTML scraping in app/ingestion/mal/).
- Enqueue with `ON CONFLICT DO NOTHING` (one active job per type); never check-then-insert.
- Lanes: AniList dataset, MAL and IMDb are `bulk` (one at a time); AniList airing and imports
  are `other`.
- Every job: heartbeat every 30 s with its lease token (stop and roll back if lost), CPU-heavy
  parsing in `asyncio.to_thread`, writes an ingestion_runs row, and is **safe to run twice** —
  start by removing its own leftovers (files in `downloads`, `imdb_*_new` tables).
- Stream large files (Kaggle CSV, IMDb .gz); never load a whole file into memory.
  Downloads (incl. `KAGGLEHUB_CACHE`) go to the `downloads` volume and are deleted after the run.
- AniList dataset: full run every time; batches of 1 000 rows, one transaction each; media rows
  via `catalog.service.bulk_upsert_anime()`; upsert anime_entries (dataset fields only;
  never touch anime_airing_state); replace child rows for the batch. No hashing, no staging tables.
  Mark failed if > 5 % rejected.
- AniList airing: GraphQL, followed RELEASING/NOT_YET_RELEASED entries only, ≤ 50 IDs per
  request; upsert anime_airing_state only (never anime_entries); respect rate limits.
- MAL (`mal_sync`): seasonal HTML scraper (`httpx` + `beautifulsoup4`), polite 2–4s jitter,
  exponential backoff on 403/429/5xx, abort after 5 consecutive failures; write mal_id, score,
  members, URL into mal_stats. One-off history seeded via `backend/scripts/seed_mal_csv.py`.
- IMDb: keep numVotes >= IMDB_MIN_VOTES; title.basics only for kept tconsts and the 6
  title types (movie, tvMovie, short, tvSpecial, tvSeries, tvMiniSeries); episodes only if
  their tconst is kept. Load into `*_new` tables, compute `wr`, build indexes, ANALYZE, then
  rename-swap in one short transaction.
- IMDb → TMDB mapping: only `/find` results of the kind matching the section; "no match"
  re-checked after 30 days.
- User imports (Trakt, MAL): upload rules from ARCHITECTURE §11 (limits, safe ZIP, random
  stored name, delete input on done/failed); resolve titles with catalog.get_or_create()
  (+ screen ensure_stored for Movies/TV); take `pg_advisory_xact_lock(hashtext('import'), user_id)` at the start of every
  reconciliation transaction; bump users.data_version for library/event/rating writes (not lists); import adult titles regardless of `show_adult`; watch events additive —
  skip a dated import if the same position has an event within ±1 h (any source), dedupe
  undated via play_index, fill dates of own previously undated events; status, rating, notes
  follow "most recent change wins" (DATA_MODEL §8); MAL On-Hold → Watching; ambiguous mal_id →
  report; Trakt anime skipped with a prominent warning; every decision in the report.
- Parse MAL XML with lxml (`resolve_entities=False`, `no_network=True`): entity resolution
  and network access disabled.
