# PRD — Self-hosted Media Tracker (Trakt replacement)

Status: v12 · Owner: Diogo · Updated 2026-12-26

## 1. Purpose

A self-hosted, customizable replacement for Trakt: track Movies, TV shows and Anime at
episode level, and discover new titles through trending lists and custom
filtering. Books, board games and video games are tracked per title (§13). Personal project, runs on a home mini PC.

## 2. Users & access

| ID | Requirement |
|---|---|
| U-1 | Multiple users on one instance (single tenant). |
| U-2 | **Authentication is done by Cloudflare Access.** No passwords, sign-up, sessions or password resets in the app. |
| U-3 | The app trusts only a valid Cloudflare Access JWT in the `Cf-Access-Jwt-Assertion` header (no cookie fallback), verified against the team keys and application AUD. Otherwise 401. |
| U-4 | A user record is created automatically on the first valid request, identified by email. The JWT `sub` is stored and updated on each login. |
| U-5 | Admins are the emails listed in `ADMIN_EMAILS`. Admin can disable or delete users (delete removes all their data; if Access still allows the email, a new empty user is created on next login). The delete confirmation dialog warns that deletion is permanent and cannot be undone. Who may log in is managed in the Access policy. |
| U-6 | All user data is private. |
| U-7 | Users never influence each other's trending lists. |
| U-8 | Dev only: `DEV_AUTH_EMAIL` env var or `X-Dev-Auth-Email` header bypass, refused when `ENV=production`. |

## 3. Structure

Main sections: **Anime**, **Movies**, **TV**. Each has Discover, Trending, For You,
Library. Further sections: **Books** (Search, Library), **Board Games** (Browse, Library) and
**Video Games** (Discover, Trending, Library), see §13. Global pages: Library (`/library`), Calendar, Stats, Lists, Settings, Admin, About.

## 4. Data sources

| Data | Source | Notes |
|---|---|---|
| Movies, TV | TMDB API | Only titles in someone's library, lists, ratings or history are stored; search, discover, trending are live (cached briefly). |
| IMDb ratings (movies, shows, **episodes**) + IMDb catalog for Discover | IMDb Non-Commercial Datasets: title.ratings, title.basics, title.episode | Only titles with ≥ 100 votes kept. Downloaded on demand by admin. Personal, non-commercial use only. |
| Anime (all formats incl. anime movies & airing schedule) | **AniList Kaggle dataset (initial seed) + AniList GraphQL API (daily sync)** | Initial baseline from Kaggle CSV, downloaded or uploaded by an admin (§10); seasons, non-seasonal formats, and airing entries synced daily via GraphQL. |
| Anime score + members | **MAL seasonal HTML scraper** | On demand. Only mal_id, score, members, URL. |
| Where to watch | **TMDB API** (data by JustWatch) | No longer shown in the app (R113). |
| Extra Movie/TV/Anime ratings | **MDBList API** (optional, `MDBLIST_API_KEY`) | Detail-page only (Rotten Tomatoes, Metacritic, Letterboxd, Trakt, Roger Ebert). Cached in-process; toggleable per user via `show_mdblist_ratings`. |
| Books | **Open Library API** (no key) | Live search; only tracked books are stored. |
| Board games | **CSV file uploaded by an admin** | BoardGameGeek data. The app never contacts BGG. |
| Stremio and Nuvio accounts | **Their own APIs** (no key; each user signs in) | Optional, §14. Episode lists for Stremio come from its public catalogue (Cinemeta). |
| Video games | **IGDB API** (`IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET`, free Twitch developer app) | Live lists; only tracked games are stored. |

All data is written directly to Postgres (INGESTION.md).

### 4.1 Anime segregation

- AN-SEG-1 TMDB results with the TMDB "anime" keyword are hidden everywhere (search,
  discover, trending, imports). Live lists are filtered on the server before
  the page is returned, so anime never appears, even briefly, and pages stay full
  (ARCHITECTURE §6).
- AN-SEG-2 Fallback, applied immediately on every list: hide TMDB items with genre
  _Animation_ **and** Japanese original language / origin country.
- AN-SEG-3 Admin override table to force-show or force-hide TMDB IDs.
- AN-SEG-4 Anime in a Trakt export (I-10) or a connected account (SY-6) is saved on the AniList
  entries, never as a TMDB title. Anime without an exact match is left out and listed in the import report with a
  prominent warning and count.

### 4.2 Adult content

- AD-1 TMDB (search, discover, trending) never returns adult titles
  (`include_adult=false`, no toggle).
- AD-2 IMDb Discover and the anime catalog (Discover, Trending) hide adult titles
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
| T-9 | Follow toggle, independent of status; drives the calendar. Titles are followed automatically when they first become Watching or Completed; a manual unfollow is kept. |
| T-10 | Anime titles in **English**, fallback romaji. |
| T-11 | 18+ handled per §4.2 (default hidden). |
| T-12 | Anime pages show MAL and AniList scores, plus links to both. Anime matched to a TMDB show also show its extra MDBList ratings (same conditions as T-13), labelled "Whole show". |
| T-13 | Movies, shows and **episodes** show the IMDb rating and vote count next to TMDB when available. Movies and shows optionally show extra MDBList ratings (Rotten Tomatoes, Metacritic, Letterboxd, Trakt, Roger Ebert) when `MDBLIST_API_KEY` is configured and enabled in user settings, each with the logo of its site. |
| T-14 | Logging a watch or a rating for a title not in the library adds it (Completed for movies, Watching otherwise). Setting a movie to Completed logs a watch dated now if it has none. Logging a watch for a Dropped title moves it back to Watching. |
| T-15 | **Time left** on Watching titles: released, unwatched episodes and their total runtime (specials excluded), plus totals for Watching and Plan to watch. |
| T-16 | **Forgotten shows**: TV and anime in Watching with released episodes left and no activity (watch or status change) for 60 days, shown as a filter on Continue Watching with a Drop button. |
| T-17 | *Removed from the app on 2027-01-01 (R113).* **Where to watch** on movie, TV and anime detail pages: services to stream, watch free, rent or buy the title in the user's country (Settings, default Switzerland). Anime shows the offers of the matched TMDB show, labelled "Whole show"; anime without a match shows none. |

## 6. Imports

| ID | Requirement |
|---|---|
| I-1 | File uploads: **Trakt** export ZIP/JSON, **MAL** anime list XML (.xml/.xml.gz) and **HowLongToBeat** export CSV (video games, I-11). No AniList import. |
| I-2 | Re-sync = re-upload; imports are idempotent. |
| I-3 | Conflict rule: **most recent change wins** (DATA_MODEL §8). |
| I-4 | Import report: imported, updated, skipped, unmatched, ambiguous (with reasons). |
| I-5 | Imports send nothing back. Only the sync of §14 can, if the user allows it. |
| I-6 | MAL statuses map directly; **On-Hold → Watching**. |
| I-7 | An imported watch is skipped if the same title/position already has a watch within ±1 h (any source). An imported watch without a date, and any watch from MAL or HowLongToBeat (which only know how often something was finished, and a day at most), is skipped if there are already that many watches. |
| I-8 | Upload limits: 50 MB per file, 500 MB / 1 000 files after decompression; unsafe ZIP paths rejected; files deleted after the import finishes; abandoned files removed after 24 h (ARCHITECTURE §11). |
| I-9 | Two imports for the same user are reconciled one after the other, so they can't create duplicate watches. |
| I-10 | **Anime in Trakt exports:** each watched or rated episode is saved on its AniList entry, using the AniBridge mapping (S3E13 → "Season 3 Part 2", episode 1). Season and show ratings are imported only if the season or show is a single AniList entry. A show on the watchlist or a list stands for its first entry; a season that was already watched is not set back to Plan to watch. A Trakt watch replaces the MAL watch of the same episode that has no date or one within a day, so using both imports counts every episode once, in either order. Anime movies are saved on their entry when AniBridge knows them. Everything without an exact match stays in the report. |
| I-11 | **HowLongToBeat:** Playing → Watching, Completed → Completed with a playthrough on the completion date, Retired → Dropped, Backlog → Plan to watch; the first of these lists a game is on counts. Also hours played (the longest time entered), platform, rating and notes. Games are found on IGDB by their exact title, with the platform deciding between games of the same name, then a clear difference in the number of IGDB ratings (at least ten times as many, noted in the report); an edition is saved as its main game; unclear and unknown titles are reported. The app never contacts HowLongToBeat. A file without the expected columns is refused and changes nothing. |

## 7. Discovery

| ID | Requirement |
|---|---|
| D-5 | **Trending** — Anime: current season ranked by MAL members (fallback AniList popularity). Movies/TV: TMDB weekly trending, anime excluded. |
| D-6 | **Discover** — Movies/TV: unified Discover backed by TMDB discover + IMDb enrichment (`imdb_titles`), supporting dual rating/vote thresholds (TMDB + IMDb), unified sorting (including IMDb rating, votes, and weighted rating), and a `Hide unreleased` filter. Anime: local catalog with prominent season/year filtering, hide unreleased toggle, a Min Score filter with an **AniList / MAL source toggle** (`score_source`; the chosen source also restricts the provider-specific sorts: AniList → popularity, AniList score; MAL → MAL members, MAL score; release year and title always available), and optional user setting to hide AniList entries without a TMDB AniBridge mapping (`hide_unmapped_anime`). |
| D-8 | **IMDb Discover & Enrichment** (local `imdb_titles`): Movies = movie, tvMovie, short, tvSpecial; TV = tvSeries, tvMiniSeries. Filters: year range, genres, min TMDB/IMDb rating, min TMDB/IMDb votes, title type, runtime range, title text, hide unreleased, and hidden library statuses. Sorts: popularity, release date, TMDB rating/votes, IMDb rating/votes, and **IMDb weighted rating** (asc/desc). 18+ per §4.2. |
| D-9 | Weighted rating: WR = (v/(v+m))·R + (m/(v+m))·C, with v = votes, R = rating, m = 1 000 (config), C = mean rating of the section. Precomputed at each IMDb refresh. |
| D-10 | IMDb Discover resolves TMDB `/find` mappings server-side before returning a page (cached in `imdb_tmdb_map`), excluding confirmed anime (AN-SEG-1/2/3 + AniBridge) and titles without a matching TMDB entry of the same kind (movie/TV), while degrading gracefully without posters if TMDB `/find` transiently fails. "No match" entries are re-checked after 30 days. Adding an IMDb result maps it to TMDB; only a TMDB match of the same kind counts, and unmatched or anime titles can't be added (clear message). |
| D-11 | **For You** — Per-section on-the-fly hybrid recommendations (**Anime**, **Movies**, **TV**) combining positive seeds (high ratings `>= 7`, Favourites, completed titles, shows being watched with at least 3 episodes seen) and taste profile (genres, studios/tags) with negative penalties (dropped / ratings `<= 4`). All of them shape the taste, season scores stand in for a missing score of a show, recent watches weigh more, and the likes used to look up similar titles change daily (R138). Excludes all tracked titles, enforces anime segregation (AN-SEG-1/2/3 + AniBridge) and adult content rules (§4.2), hides anime sequels whose prequel is not tracked, attaches a short `"Because you liked X"` or `"Matches your taste: ..."` reason per card, and shows a prompt when `< 3` rated/completed/favourited titles or shows being watched exist in that section. Cached in-process (`for_you_recs`). |
| D-12 | **Random mix** — the order Discover opens with for Movies, TV and Anime, and a normal choice under Sort By. **Movies/TV:** TMDB's 400 most popular titles that are also well rated (movies from 6.5 with 300 votes, TV from 7.0 with 100 votes, no talk shows or news); the user's own filters replace these limits, and they are dropped when fewer than 60 titles match. With IMDb filters: the 400 matches with the most IMDb votes. **Anime:** the 400 most popular matches (AniList popularity, or MAL members with the MAL source). The **Shuffle** button, other filters, another tab, refreshing the list and coming from another section give a new order; going back from a title keeps it (R134). "Load More" continues the current one without repeats. All filters apply. A search by title is never shuffled. |

## 8. Calendar

| ID | Requirement |
|---|---|
| C-1 | Upcoming episodes/releases for **followed** titles only. |
| C-2 | TV from TMDB, refreshed daily for followed/airing shows. Movies: release date. |
| C-3 | Anime: episode air dates from TMDB via AniBridge mappings (`anibridge_mappings`). |
| C-4 | Month, week, and list views; user timezone (default Europe/Zurich). |

## 9. Statistics

- Watch time per section; totals by week / month / year; This Month vs All Time activity summary
- Screen Time (7-day and 30-day rolling daily breakdown, daily average, peak hours, waking hours)
- Breakdowns by genre, studio, network, decade, country
- Rating distribution; user average vs MAL / AniList / TMDB / IMDb
- Completion and drop rates
- Streaks and activity heatmap
- Yearly recap
- Most-watched actors and directors (Movies/TV)

Stats count every stored watch event (no de-duplication in stats).

## 10. Admin

- On-demand data jobs: **AniList sync** (`anilist_ingest`), **MAL sync** (`mal_sync`), **IMDb refresh** (`imdb_refresh`), **AniBridge sync** (`anibridge_sync`); run history, counts, errors, logs.
- **Weekly refresh** (R132): a switch in Settings, shown to admins only and off by default, runs these four every Sunday at 03:00 in the time zone of the admin who switched it on.
- Manage users (list, disable, delete — with a "this is permanent" confirmation, U-5).
- TMDB anime override list.
- Background jobs per lane (incl. heartbeat age, lost leases) and failures.
- In-memory cache stats (entries, max size, hit rate).
- Board game CSV upload (§13, S-8).
- **MyAnimeList upload**: a MAL dataset as a file (CSV or ZIP) fills in scores and member counts,
  also of anime that the MAL sync no longer reads. Empty cells never erase data. A file with other
  columns is refused with a reason. AniList needs no upload: its sync downloads the dataset.
- API key status (TMDB, MDBList, IGDB): every key is tested with one small request and shown as working, missing, rejected, over its limit or without an answer. Keys stay in `compose.override.yaml` and are never shown.
- Backups: last attempts with status, file name, size, age; warning if the last success is
  older than 36 h or the last attempt failed.

## 11. Non-functional

| ID | Requirement |
|---|---|
| NF-1 | Docker Compose on an i5 / 16 GB shared mini PC: app + worker + Postgres + backup under ~2.6 GB RAM (limits set); all in-memory caches size-bounded. |
| NF-2 | Responsive, mobile-first web UI; installable as an online-only PWA (Web App Manifest, standalone display, safe-area support, minimal network-only service worker; no offline caching). |
| NF-3 | p95 < 300 ms for local data. |
| NF-4 | Every request authenticated via CF Access JWT; `app` publishes port `8000:8000` on the host for local access/tunnel (`R60`), while `db`, `worker`, and `backup` publish no host ports. |
| NF-5 | About page: TMDB attribution and _"Information courtesy of IMDb (https://www.imdb.com). Used with permission."_ It also shows the app version (R110). The app is never made public (IMDb licence). |
| NF-6 | Nightly `pg_dump` of user data (catalog tables schema-only), 14 days kept, on a local volume; every attempt recorded in the database. Restore tested from M0. Off-site copy is out of scope. |
| NF-9 | Schema migrations run once, in a dedicated step, before the app and worker start. |
| NF-7 | Code AI-generated in Google Antigravity, guided by AGENTS.md and .agents/rules/. |
| NF-8 | Background jobs survive a worker crash: stale jobs are retried (max 3 attempts), a job reassigned to a new run can't be completed by the old one, and every job is safe to run twice. |

## 12. Out of scope (v1)

Social, notifications, LLMs/embeddings, offline, native apps,
push-back to Trakt or MAL, off-site backups, scheduled **bulk** ingestion jobs (AniList dataset, MAL,
IMDb) other than the weekly refresh (§10), AniList list import, tags, anime season grouping, voice actors, other IMDb files
(principals, crew, akas, names), app-managed passwords, precomputed recommendation tables,
HTML scraping, TMDB `/changes`-based refresh, adult TMDB results. For books, board games and
video games also: For You, reading progress by page, copies, prices or shops of owned titles, players and scores of a play,
Steam/Goodreads/BGG imports, HowLongToBeat account access (only its export file, I-11), any automated access to BoardGameGeek, and linking manga
to anime.

## 13. Books, board games and video games

These sections track whole titles: no seasons, episodes or "next" item.

| ID | Requirement |
|---|---|
| S-1 | The four stored statuses are the same as in T-1; only the labels differ. Books: Want to Read / Reading / Read / Dropped. Board games: Want to Play / Playing / Played / Dropped. Video games: Want to Play / Playing / Completed / Dropped. |
| S-2 | Title rating 1–10, notes, custom lists, Favourites, Library and History work as for movies. |
| S-3 | History: each finished read, each board game play, each finished playthrough, with an editable date. |
| S-4 | Marking a book Read or a video game Completed logs it dated now, if it has no history yet or was being read/played again (previous status Reading/Playing, nothing logged in the last 24 h). Marking a board game Played logs nothing. |
| S-5 | Logging a finish sets a book or video game to Read/Completed. Logging a play sets a board game to Played, unless it is Playing. Removing history never removes the title from the library or changes its status. |
| S-6 | Video games have two optional fields: hours played and platform. |
| S-7 | Books: search by title or author; detail page with cover, authors, year, pages, description. |
| S-8 | Board games: an admin uploads a CSV (own file or BGG's rankings CSV). Every game in the file is imported; only expansions are skipped. Games are matched by BGG ID, empty cells never erase data, missing games are never deleted. Report: added, updated, rejected rows with reasons. |
| S-9 | Board games: browse by BGG subdomain (Strategy, Family, Thematic, Party, Abstract, Wargames, Children's, Customizable), year, player count, play time and complexity (BGG's weight: light 1-2, medium light 2-3, medium heavy 3-4, heavy 4-5; games without one are left out when it is chosen); sort by geek rating, BGG rank, number of votes, year or title; search by title incl. alternate names. Cards and pages show the overall rank and the rank within the subdomain; with a subdomain chosen, "rank" sorts by its own ranking. Games without a rank follow, best geek rating first. "#n of year" is calculated from the geek rating. All covers have the same square frame: the whole picture, with a blurred copy of it behind. |
| S-10 | Board games: any user can add a missing game with its BGG link and title. If it already exists, only empty fields are filled in. |
| S-11 | Video games: Discover, Trending (IGDB popularity), search, detail page. Filters: genres and themes (include or exclude), game modes, platforms, year, minimum rating and votes, hide unreleased; they also apply to a search. Sorts, in both directions: popularity (number of ratings), rating, release date, title; also most anticipated, and best match for a search. Cards show developer, genres, platforms, rating and votes. The page adds publisher, series, modes, critics' and players' scores, screenshots, a trailer link and average completion times (main story, main + extras, completionist) from IGDB users. |
| S-12 | Video games with IGDB's erotic theme are hidden from Discover, Trending and search unless 18+ is on; tracked ones always stay visible (AD-4). |
| S-13 | Video games can be followed until they are released. After that the page shows the button only while the game is still followed, so it can be unfollowed; followed ones with a release date appear in the Calendar. Planned unreleased games are followed automatically. Unreleased games can only be Want to Play. Books and board games can't be followed. |
| S-14 | Stats: books read, plays and games finished per year, hours played, average rating. Watch time, Screen Time, streaks and the recap stay limited to movies, TV and anime. |
| S-15 | Each user can hide sections from the navigation and search in Settings; their data is kept. |
| S-16 | Books and board games credit Open Library and BoardGameGeek, video games IGDB (About page and detail pages). |
| S-17 | If Open Library or IGDB is unavailable or not configured, tracked titles keep working; only search and lists show an error. |
| S-18 | **Owned:** Yes or Wishlist, for books, board games and video games; No is the default and is not shown as an answer, the button then just asks "Owned?". Independent of the status, history and rating; setting it for a title that isn't in the library adds it as Want to Read/Play. The library can be filtered by it, and cards, the table and the CSV export show it. |

## 14. Connected apps: Stremio and Nuvio

Each user can connect their own Stremio and Nuvio account in Settings.

| ID | Requirement |
|---|---|
| SY-1 | **Connect** Stremio by signing in on Stremio's own page, Nuvio with email and password. The password is used once and never stored. Several Nuvio profiles: the user picks one. No API keys and no server setup. |
| SY-2 | **From the app to here:** watched movies and episodes become watches, titles saved in the library become Plan to watch. Checked every 30 minutes and with **Sync now**. |
| SY-3 | **Nothing is ever deleted**, on either side. What is removed in one place stays in the other and doesn't come back. |
| SY-4 | A play counts once, whatever it came from (Trakt, MAL, the other account, the app itself). Watching a movie again adds a play; for episodes only Nuvio tells that. |
| SY-5 | Status follows T-14: a new play moves Plan to watch, Dropped and Completed titles on; a play from before the last status change doesn't. |
| SY-6 | Anime is saved on its AniList entry with the AniBridge mapping, by TVDB numbers for IMDb IDs and by TMDB numbers for TMDB IDs. A saved anime show stands for its first entry. |
| SY-7 | **From here to the app** (off by default): watched movies and episodes, and titles that are Watching or Plan to watch. Rewatches, ratings, notes, lists and playback positions are not sent. |
| SY-8 | **Status** in Settings: progress, time and result of the last sync, errors in plain words, and every title that could not be matched, with the reason. Unmatched titles are tried again once a day and with every manual sync. |
| SY-9 | A service that is down or has signed the app out never loses data: the next sync goes on from there. Sign-ins are never shown, logged or part of the backup. |

Stremio stores one date per title, so older episodes arrive with an unknown date (T-6).
Not supported: titles of add-ons with their own IDs (e.g. Kitsu), specials by IMDb ID.
