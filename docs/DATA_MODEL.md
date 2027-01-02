# Data model (PostgreSQL 16)

Conventions: snake_case, UUID primary keys (gen_random_uuid()) for app and media tables, external IDs as natural
keys for catalog tables, timestamptz everywhere (UTC), created_at/updated_at on app tables.
**Every table with a `user_id` has `ON DELETE CASCADE` to `users`.** Deleting a user is
permanent; if Access still allows the email, the next login creates a fresh `users` row
(new `id`, no data) — ARCHITECTURE §4.
Indexes listed here are the starting set; confirm with `EXPLAIN ANALYZE` on realistic data
and add/remove with a migration.

## 1. Users & system

```
users(id, email UNIQUE, cf_sub text NULL, display_name, is_disabled,
      created_at, last_seen_at)
user_settings(user_id PK, show_adult bool default false, timezone default 'Europe/Zurich',
              preferences jsonb not null default '{}')
jobs(id, type, payload jsonb, status[queued|running|done|failed], attempts,
     run_after, started_at, heartbeat_at, lease_token uuid NULL, finished_at, error,
     created_by, lane text NULL, created_at timestamptz,
     INDEX(status, run_after, id),
     UNIQUE(type) WHERE status IN ('queued','running') AND type <> 'import_file')
app_settings(id bool PK, always true, weekly_refresh bool default false,
             weekly_refresh_by NULL FK users ON DELETE SET NULL)
backup_runs(id, started_at, finished_at NULL, status[running|done|failed],
            file_name NULL, size_bytes bigint NULL, duration_ms int NULL,
            error_message text NULL, created_at timestamptz,
            INDEX(started_at DESC))
```

- Users are identified by `email`; `cf_sub` is stored and updated on each login.
- `is_admin` is **not stored**: it is `email ∈ ADMIN_EMAILS`.
- `jobs.lease_token` is set to a new UUID on every claim and cleared when the reaper requeues
  the job. Heartbeat and finish updates must match it (ARCHITECTURE §5). The lane is stored
  in `jobs.lane` (derived from `type` in code at enqueue).
- The partial unique index on `jobs(type)` allows one active job per type (except
  `import_file`); enqueue with `ON CONFLICT DO NOTHING` (ARCHITECTURE §5).
- `app_settings` holds the settings of the whole installation in at most one row; without it the
  defaults apply (R132).
- `backup_runs` is written only by the `backup` service; rows older than 90 days are deleted
  by the backup script.
- `show_adult` applies to discovery surfaces only (ARCHITECTURE §6, Adult content).

## 2. Media identity

```
media(id uuid PK, kind[movie|tv|anime|book|boardgame|game], title, release_year,
      tmdb_id int NULL, imdb_id NULL, anilist_id int NULL, mal_id int NULL,
      openlibrary_id text NULL, bgg_id int NULL, igdb_id int NULL, created_at,
      CHECK ((kind = 'anime') = (anilist_id IS NOT NULL)),
      CHECK ((kind IN ('movie','tv')) = (tmdb_id IS NOT NULL)),
      CHECK ((kind = 'book') = (openlibrary_id IS NOT NULL)),
      CHECK ((kind = 'boardgame') = (bgg_id IS NOT NULL)),
      CHECK ((kind = 'game') = (igdb_id IS NOT NULL)),
      UNIQUE(kind, tmdb_id), UNIQUE(anilist_id), UNIQUE(openlibrary_id), UNIQUE(bgg_id),
      UNIQUE(igdb_id))
```

- **Every user-data table references media_id.** No other reference pattern exists.
- `catalog` owns identity rows only:
  - `catalog.service.get_or_create(kind, external_id)` → `media_id`.
  - `catalog.service.bulk_upsert_anime(anilist_ids)` → `{anilist_id: media_id}`
    (insert missing, then select all; used by `anilist_ingest`).
- The API calls the ID of a book, board game or video game `external_id` (text).
  `catalog.service.get_or_create_title(kind, external_id)` resolves these kinds and
  `bulk_upsert_boardgames()` is used by `boardgame_import`.
- Movies/TV details are stored by `screen.service.ensure_stored()` when the title enters a
  library, list, rating or watch history.

## 3. Screen catalog (stored titles only)

```
movies(media_id PK → media, tmdb_id UNIQUE, imdb_id (indexed), title, original_language,
       overview, release_date, runtime, genres text[], keywords text[], countries text[],
       poster_path, backdrop_path, vote_average, vote_count, credits jsonb, fetched_at)
shows(media_id PK → media, tmdb_id UNIQUE, imdb_id (indexed), tvdb_id (indexed), name,
      original_language, origin_country text[], overview, first_air_date, last_air_date,
      status, networks text[], genres text[], keywords text[], poster_path,
      vote_average, vote_count, credits jsonb, next_episode_air_date, fetched_at)
seasons(show_media_id, season_number, name, air_date, episode_count, poster_path,
        PK(show_media_id, season_number))
episodes(show_media_id, season_number, episode_number, name, air_date, runtime,
         vote_average, PK(show_media_id, season_number, episode_number))
tmdb_overrides(kind[movie|tv], tmdb_id, action[force_show|force_hide], note, PK(kind, tmdb_id))
tmdb_external(kind[movie|tv], tmdb_id, imdb_id NULL, has_anime_keyword bool NULL,
              checked_at, PK(kind, tmdb_id), INDEX(imdb_id))
```

`tmdb_external` caches what TMDB list endpoints don't return; rows older than 30 days are
re-checked on next use.

## 4. Anime catalog (AniList) + MAL stats

```
anime_entries(media_id PK → media, anilist_id UNIQUE, mal_id NULL (indexed), anilist_url,
              title_english, title_romaji, title_native, synonyms text[],
              format, status, source, country_of_origin,
              season, season_year, start_date, end_date,
              episodes, duration_min, genres text[], studios text[],
              synopsis, cover_image, banner_image, cover_color, is_adult,
              anilist_average_score, anilist_popularity,
              next_airing_episode, next_airing_at, updated_at,
              INDEX(season_year, season, status),
              INDEX(anilist_average_score DESC NULLS LAST, anilist_id),
              INDEX(anilist_popularity DESC NULLS LAST, anilist_id),
              GIN(genres), GIN(studios),
              trigram INDEX(title_english), trigram INDEX(title_romaji), trigram INDEX(title_native))
anime_tags(anilist_id, tag, category, rank, is_spoiler, PK(anilist_id, tag))
anime_relations(anilist_id, related_anilist_id, relation_type, PK(...))
anime_recommendations(anilist_id, rec_anilist_id, rating, PK(...))
mal_stats(mal_id PK, score, members, mal_url, refreshed_at)
anibridge_dataset_meta(id PK CHECK(id = 1), schema_version, dataset_version, source_url,
                       entry_count, updated_at)
anibridge_mappings(id uuid PK, source_provider, source_id, source_scope NULL,
                   source_descriptor, target_provider, target_id, target_scope NULL,
                   target_descriptor, source_range_raw, target_range_raw,
                   source_start, source_end NULL, target_segments jsonb, ratio int NULL,
                   INDEX(source_provider, source_id, source_scope),
                   INDEX(target_provider, target_id, target_scope),
                   UNIQUE(source_descriptor, target_descriptor, source_range_raw, target_range_raw))
```

**Ownership:** `anime_entries` is written directly by `anilist_ingest` (baseline Kaggle dataset + incremental GraphQL API sync). Readers use the view `anime_view`, which reads directly from `anime_entries` and joins `mal_stats` on `mal_id`. `anibridge_dataset_meta` and `anibridge_mappings` are written atomically by `anibridge_sync`.

`anibridge_mappings` links AniList with `tmdb_show`, `tmdb_movie` and `tvdb_show`; one side is always
`anilist`. The calendar and the season pages only use `tmdb_show`.

MAL data is joined on `mal_id` in `anime_view`, so AniList and MAL runs are independent. Display title = `title_english` → `title_romaji` → `title_native`.
`mal_id` is not unique: if several entries share one, MAL imports treat it as ambiguous.

## 4a. Books, board games, video games

```
books(media_id PK → media, openlibrary_id UNIQUE, title, authors text[], first_publish_year,
      pages int, description, cover_id int, fetched_at)
games(media_id PK → media, igdb_id UNIQUE, title, summary, first_release_date date, genres text[],
      platforms text[], developers text[], cover_image_id, rating numeric(4,1), rating_count int,
      is_adult bool, url, details jsonb NULL, fetched_at)
boardgames(media_id PK → media, bgg_id UNIQUE, title, alternate_names text, release_year,
      min_players, max_players, best_players text, min_playtime, max_playtime, min_age,
      weight numeric(3,2), average_rating numeric(4,2), geek_rating numeric(5,3), users_rated int,
      overall_rank int, subdomains text[], subdomain_ranks jsonb NULL, designers text[], categories text[], mechanics text[],
      short_description, description, image_url, updated_at,
      INDEX(geek_rating DESC NULLS LAST, bgg_id), INDEX(users_rated DESC NULLS LAST, bgg_id),
      INDEX(release_year, geek_rating DESC NULLS LAST), GIN(subdomains),
      trigram INDEX(title), trigram INDEX(alternate_names))
```

- `books` and `games` hold only titles a user tracks (`ensure_stored()` of each module);
  `boardgames` is the whole uploaded catalogue.
- `games.details` holds what only the game's page shows: type, publishers, series, themes, modes,
  perspectives, critics' and players' scores, screenshot IDs, trailer link. NULL = not fetched yet.
- `boardgames.subdomains` holds the keys `abstract`, `childrens`, `customizable`, `family`, `party`,
  `strategy`, `thematic`, `wargames`; `subdomain_ranks` maps such a key to the rank within it.
- `boardgames.updated_at` is the date of the last upload or manual change and is shown next to
  the BGG rank, which goes out of date.

## 5. IMDb

```
imdb_ratings(tconst PK, rating numeric(3,1), votes int)        -- votes >= IMDB_MIN_VOTES
imdb_titles(tconst PK → imdb_ratings, section[movie|tv], title_type, primary_title,
            original_title, start_year int, end_year int, runtime_min int,
            genres text[], is_adult bool,
            rating numeric(3,1), votes int, wr numeric(4,2),   -- denormalized for sorting
            INDEX(section, start_year, tconst), INDEX(section, wr DESC, tconst),
            INDEX(section, votes DESC, tconst), INDEX(section, rating DESC, tconst),
            INDEX(section, runtime_min, tconst), INDEX(section, primary_title, tconst),
            GIN(genres), trigram INDEX(primary_title), trigram INDEX(original_title))
imdb_episodes(tconst PK, parent_tconst, season int, episode int,
              INDEX(parent_tconst, season, episode))
imdb_tmdb_map(tconst PK, tmdb_id NULL, tmdb_kind[movie|tv] NULL, poster_path NULL,
              tmdb_vote_average numeric(3,1) NULL, is_anime bool, checked_at,
              INDEX(tmdb_kind, tmdb_id) WHERE tmdb_id IS NOT NULL) -- cache of TMDB /find; NULL tmdb_id = no match
ingestion_runs(id, source[anilist|mal|imdb|anibridge|boardgames], started_at, finished_at,
               status[running|done|failed], counts jsonb, log_tail text, started_by)
```

- `wr` = weighted rating (PRD D-9), computed during `imdb_refresh` with `C` per section.
- `rating` and `votes` are copied from `imdb_ratings` at load time so every sort is indexable.
- Pagination is keyset on `(sort_value, tconst)`; NULL sort values (e.g. runtime) sort last
  and are encoded in the cursor.
- `imdb_tmdb_map`: `tmdb_kind` must equal the title's section (movie ↔ movie, tv ↔ tv).
  Rows with `tmdb_id IS NULL` are re-checked when `checked_at` is older than 30 days.

Joins: `movies.imdb_id` / `shows.imdb_id` → `imdb_ratings.tconst`; episode:
`shows.imdb_id = imdb_episodes.parent_tconst` + season/episode → `imdb_ratings`.

## 6. Tracking (shared by all sections)

A **position** inside a title is (season_number, episode_number), both nullable:

| Target | season_number | episode_number |
|---|---|---|
| Movie, show, anime entry, book, board game, video game (whole title) | NULL | NULL |
| TV season | n | NULL |
| TV episode | n | m |
| Anime episode | NULL | m |

```
library_entries(id, user_id, media_id, status[watching|completed|plan_to_watch|dropped],
                is_followed, notes, hours_played numeric(7,1) NULL, platform text NULL,
                ownership[none|owned|wishlist] default 'none',
                status_updated_at, notes_updated_at,
                created_at, updated_at, UNIQUE(user_id, media_id),
                INDEX(user_id, status, updated_at DESC),
                INDEX(user_id) WHERE is_followed)
watch_events(id, user_id, media_id, season_number NULL, episode_number NULL,
             watched_at NULL, play_index smallint not null default 1,
             source[app|trakt|mal|hltb|stremio|nuvio], created_at,
             UNIQUE NULLS NOT DISTINCT (user_id, media_id, season_number,
                                        episode_number, watched_at, play_index, source),
             INDEX(user_id, watched_at DESC))
ratings(id, user_id, media_id, season_number NULL, episode_number NULL,
        rating smallint CHECK (rating BETWEEN 1 AND 10), rated_at, source,
        UNIQUE NULLS NOT DISTINCT (user_id, media_id, season_number, episode_number))
lists(id, user_id, name, description, kind[custom|favourites], created_at,
      UNIQUE(user_id) WHERE kind = 'favourites')
list_items(list_id, media_id, position, added_at, PK(list_id, media_id),
           INDEX(list_id, position, media_id))
import_runs(id, user_id, source[trakt|mal|hltb], file_name, started_at, finished_at,
            counts jsonb, report jsonb, status)
user_source_sync(user_id, source, last_import_at, PK(user_id, source))
```

- Per-title lookups on `watch_events` and `ratings` use their unique keys (leading
  `user_id, media_id`); no extra index needed.
- **play_index:** 1 for dated events. For undated events at the same position from the same
  source, 1..n (e.g. MAL `my_times_watched` passes). Re-imports produce the same keys →
  idempotent.
- **Library entry is implied:** the first watch event or rating for a title creates a
  `library_entries` row if none exists — status Completed for movies, Watching otherwise.
  So "in library" = has a `library_entries` row.
- **Date-only imported dates** (MAL) are stored as 12:00 in the user's timezone.
- Favourites list is created with the user. Derived (not stored): progress, next episode,
  rewatch count, watch time.
- `hours_played` and `platform` are only accepted for video games (PRD S-6), `ownership` only for
  books, board games and video games (PRD S-18).
- Books, board games and video games have title-level events and ratings only. A first event or
  rating creates the entry as Completed; removing events never changes or deletes it (PRD S-5).
- **Concurrency:** every request that changes tracking data first takes
  `pg_advisory_xact_lock(hashtext('tracking'), user_id)`, so one user's changes run one after
  the other. Imports use their own lock (§8).
- Validation in the service layer: season ratings only for TV; anime events/ratings never set
  season_number; movies never set either.

## 6a. Connected accounts

```
sync_connections(id, user_id, service[stremio|nuvio], account_id, account_name,
                 credentials jsonb, profiles jsonb NULL, profile_id int NULL,
                 send_changes bool default false,
                 status[waiting|running|ok|error|signed_out|choose_profile], error text NULL,
                 progress jsonb NULL, last_result jsonb NULL, cursor jsonb NULL,
                 last_synced_at, last_full_sync_at, next_sync_at, created_at,
                 UNIQUE(user_id, service))
sync_items(connection_id → sync_connections ON DELETE CASCADE, kind[movie|tv], external_id, title,
           media_id NULL → media, remote_version bigint, in_library bool, plays int,
           watched jsonb, problem text NULL, PK(connection_id, kind, external_id), INDEX(media_id))
```

- `sync_items` is what the sync has seen in the account or sent to it. Positions never leave
  `watched`, so what is removed on one side isn't added again (SY-3). `media_id` stays NULL for anime.
- `next_sync_at` is NULL while a sync runs. If it is set by then, the user asked again and the
  account is synced once more.
- Connecting another account or choosing another profile starts with an empty ledger.

## 7. Watch time

Movies: runtime. TV: episode runtime (fallback show average). Anime: duration_min per episode
event. Books, board games and video games have no watch time and are left out of every watch-time
figure (PRD S-14). Every stored watch event counts (duplicates are prevented at import time, not in stats).

## 8. Conflict rule — "most recent change wins"

Applies to status, rating, notes.

- Imported record has a timestamp (Trakt rated_at/watched_at; MAL finish date for
  Completed) → keep the newer value.
- No timestamp → apply the import **unless** the app field changed after
  `user_source_sync.last_import_at` for that source.
- **Watch events are additive and never overwritten**, with these import-time rules:
  - A dated imported event is **skipped** if the user already has an event (any source) at the
    same media + position with `watched_at` within ±1 h. Trakt still takes over a MAL, Stremio or
    Nuvio event there (below), unless there is also one from the app or Trakt itself.
  - An undated imported event with `play_index` n is skipped if the position already has n
    events (any source). The same goes for every MAL, HowLongToBeat, Stremio and Nuvio
    event: only Trakt lists every single play.
  - If an import now has a date for an event that the same source previously imported
    undated (same position and play_index), the existing event's `watched_at` is filled in.
  - A dated Trakt event takes over a MAL, Stremio or Nuvio event at the same position that is
    undated or within 24 h (MAL dates are stored as 12:00): `watched_at`, `source` and `play_index` become Trakt's.
- **Concurrency:** each import's reconciliation runs in transactions that first take
  `pg_advisory_xact_lock(hashtext('import'), user_id)`, so two imports for the same user are
  reconciled one after the other (imports for different users still run in parallel). App
  writes don't take this lock: a manual watch logged during an import is checked against by
  later import batches, and the ±1 h rule only applies to imported events.
- Every decision goes into the import report.
