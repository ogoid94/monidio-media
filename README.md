# Monidio Media

A self-hosted, multi-user Trakt replacement for **Movies**, **TV Shows**, and **Anime**, which also tracks **Books**, **Board Games** and **Video Games** — designed to run on a home mini PC via Docker Compose behind Cloudflare Tunnel + Access.

---

## Screenshots

### Home Dashboard
Continue watching with next-episode quick-watch, trending carousels, and global spotlight search (`Ctrl+K`).

![Home Dashboard](docs/screenshots/home.png)

### Movies, TV & Anime Discovery
Discover, Trending, **For You** personalized recommendations, and Library views. Discover opens with a random mix of popular titles and has a **Shuffle** button, dual TMDB + IMDb rating/vote filters, unreleased toggles, and strict server-side anime segregation.

![Movies Discover](docs/screenshots/discover.png)

### Media Detail View
Full-bleed hero layout with TMDB, IMDb, AniList, MAL, and optional MDBList ratings, inline scoring, custom lists, episode heatmaps, and one-click watch logging.

![Media Detail](docs/screenshots/detail.png)

### Release Calendar
Month, week, and list views for followed Movies, TV Shows, and Anime (via AniBridge TMDB mappings).

![Release Calendar](docs/screenshots/calendar.png)

### Statistics & Screen Time
Watch time totals, This Month vs. All Time summaries, 7-day / 30-day rolling Screen Time breakdowns, peak hours, and Yearly Recap.

![Statistics](docs/screenshots/stats.png)

---

## Features

- **Three Dedicated Sections**: **Anime**, **Movies**, and **TV**, each with **Discover**, **Trending**, **For You**, and **Library** views, plus global **Watching**, **Library**, **Lists**, **History**, **Calendar**, **Stats**, **Settings**, **Admin**, and **About** pages.
- **Books, Board Games and Video Games**, tracked per title with the same ratings, notes, lists and history:
  - **Books**: search on Open Library; finished reads per year.
  - **Board Games**: browse and search a catalogue you upload as a CSV file, by subdomain, rank, votes, players, play time and complexity; every play is logged.
  - **Video Games**: Discover and Trending from IGDB with filters for genres, themes, modes, platforms, rating and votes, release dates in the Calendar, optional hours played and platform.
  - **Owned**: No, Yes or Wishlist for each title, with a filter in the library.
  - Sections you don't use can be hidden in **Settings**.
- **Episode-Level Tracking & Ratings**:
  - Statuses: `Watching`, `Completed`, `Plan to watch`, `Dropped`.
  - Independent `1–10` ratings on titles, TV seasons/episodes, and anime entries/episodes.
  - Rewatches with editable watch dates, per-title notes, and built-in **Favourites** + custom ordered lists.
  - Follow toggle (independent of watch status) driving the release calendar.
- **Hybrid "For You" Recommendations (`D-11`)**:
  - Per-section on-the-fly recommendations combining positive seeds (ratings `>= 7`, Favourites, completed titles, shows being watched), recent watches, taste profiles, and negative penalties (dropped / ratings `<= 4`), with `"Because you liked ..."` explanations.
- **Rich Data Sources & Anime Segregation**:
  - **Movies & TV**: TMDB API + local IMDb Non-Commercial Datasets (`title.ratings`, `title.basics`, `title.episode`) with precomputed IMDb weighted ratings, plus optional MDBList detail ratings (Rotten Tomatoes, Metacritic, Letterboxd, Trakt, Roger Ebert).
  - **Anime**: One-time AniList Kaggle dataset seed + daily AniList GraphQL sync, MAL seasonal stats on demand or every Sunday, and AniBridge mappings for TV/episode air dates.
  - **Strict Anime Segregation**: TMDB anime titles are filtered out server-side from Movies/TV search, discover, trending, and imports.
- **Imports**: Idempotent **Trakt** (ZIP/JSON), **MyAnimeList** (XML / `.xml.gz`) and **HowLongToBeat** (CSV, video games) imports with most-recent-change-wins conflict resolution and detailed import reports. Anime in a Trakt export is saved on the matching AniList entries.
- **Connected Apps**: connect your **Stremio** or **Nuvio** account in **Settings**; what you watch or save there is added every 30 minutes, anime included. Optionally your changes are sent back. Nothing is ever deleted, and Settings shows the status and every title that could not be matched.
- **Multi-User & Security**:
  - Single-tenant, multi-user instance authenticated exclusively via **Cloudflare Access** JWT (`Cf-Access-Jwt-Assertion` header).
  - Local development bypass via `DEV_AUTH_EMAIL` (refused when `ENV=production`).
  - Admin panel for user management, job queue monitoring, cache stats, and backup status.
- **Automated Backups & PWA**: Nightly `pg_dump` sidecar retaining 14 days of user data backups, plus an installable online-only PWA UI that follows the light or dark mode of your device.

---

## Tech Stack & Architecture

| Layer | Technology |
|---|---|
| **Backend** | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2, `httpx`, PyJWT, `uv` |
| **Frontend** | SvelteKit (adapter-static SPA), TypeScript, Tailwind CSS, Chart.js |
| **Database** | PostgreSQL 16 + `pg_trgm` |
| **Background Jobs** | Postgres `jobs` table (`FOR UPDATE SKIP LOCKED`) + worker container + APScheduler (no Redis) |
| **Containers** | `db`, `migrate` (one-shot Alembic), `app` (FastAPI + static SPA on `:8000`), `worker`, `backup` |

---

## Quick Start (Docker Compose)

1. **Clone the repository** and create your settings file (on Windows `copy` instead of `cp`):
   ```bash
   cp compose.override.example.yaml compose.override.yaml
   ```

2. **Fill in `compose.override.yaml`**. It is the only place for keys and settings, and Git ignores it. After any later change, run `docker compose up -d`; the **Admin** page then tests every API key:
   - `TMDB_API_KEY` — required for Movies & TV metadata/discovery.
   - `CF_ACCESS_TEAM_DOMAIN` & `CF_ACCESS_AUD` — required when `ENV` is `production` (the default); the app refuses to start without them. To try it on your own computer without Cloudflare, set `ENV` to `development` and `DEV_AUTH_EMAIL` to your email. Never use `development` on a shared network: it disables login.
   - `ADMIN_EMAILS` — comma-separated list of admin email addresses.
   - `IGDB_CLIENT_ID` & `IGDB_CLIENT_SECRET` — required for the Video Games section only, free of charge. Register an application at [dev.twitch.tv/console](https://dev.twitch.tv/console) (needs a Twitch account with two-factor login; OAuth redirect URL `http://localhost`, client type *Confidential*), then copy its Client ID and create a Client Secret.
   - Optional: `OPENLIBRARY_CONTACT` — your email or website, sent to Open Library with every book request; it allows 3 requests per second instead of 1.
   - Optional: `MDBLIST_API_KEY` — extra ratings on detail pages.

3. **Build and start the stack**:
   ```bash
   docker compose up --build -d
   ```

4. **Put it behind Cloudflare** (Tunnel + Access):
   - In the tunnel, publish a hostname that points to `http://localhost:8000`. If `cloudflared` runs in Docker, use `http://<server-ip>:8000` instead, because `localhost` is then its own container.
   - In Access, create a **self-hosted** application for that whole hostname, with a policy that allows your email addresses and a login method such as One-time PIN (code by email). Set the session duration to 1 month, or you need a new code every 24 hours.
   - Copy the team name into `CF_ACCESS_TEAM_DOMAIN` and the application's AUD tag into `CF_ACCESS_AUD`, then run `docker compose up -d` again.
   - Open the hostname, not `http://<server-ip>:8000`: without Cloudflare the app refuses every request for data.

5. **Seed catalog data** from the **Admin** page (`anilist_ingest`, `anibridge_sync`, `imdb_refresh`, `mal_sync`). `mal_sync` only reads the seasons since last year: for the MAL scores of older anime, upload a MyAnimeList dataset (CSV or ZIP) under **Anime (MyAnimeList)** on the same page, then run `mal_sync`.

6. **Add board games** (optional): on the **Admin** page, upload a CSV with at least the columns `id`, `name` and `year_published`, or the rankings CSV that BoardGameGeek offers to logged-in users. Every game in the file is imported. Upload a newer file at any time to update the catalogue. All columns are listed in [Ingestion](docs/INGESTION.md).

### With Portainer

Portainer builds the app straight from GitHub. The keys go into the stack's settings, so you don't need `compose.override.yaml`.

1. **Prepare Cloudflare first**, because the app doesn't start without it: create the Access application from step 4 above and note your team name and the application's AUD tag.
2. In Portainer, open **Stacks → Add stack → Repository**. Name the stack `monidio-media` and keep that name: the database belongs to it. Set the reference to `refs/heads/main` and the compose path to `docker-compose.yml`. Under **Additional paths**, add `compose.portainer.yaml`.
3. Add these **Environment variables**, without quotes. The first two are required, or the stack does not deploy; without `ADMIN_EMAILS` there is no **Admin** page, and without `TMDB_API_KEY` no movies and TV:
   ```
   CF_ACCESS_TEAM_DOMAIN=
   CF_ACCESS_AUD=
   ADMIN_EMAILS=
   TMDB_API_KEY=
   PORT=8020
   IGDB_CLIENT_ID=
   IGDB_CLIENT_SECRET=
   MDBLIST_API_KEY=
   OPENLIBRARY_CONTACT=
   TZ=Europe/Zurich
   ```
   `PORT` is the port on the server, `8020` if you leave it out. Port `8000` is often used by Portainer itself.
4. **Deploy the stack**, point the tunnel to `http://<server-ip>:<PORT>` and continue with step 5 above.
5. **Update** later with **Pull and redeploy**. The **About** page shows which version is running; compare it with `version` in [`frontend/package.json`](frontend/package.json).

---

## Local Development & Checks

### Backend (`backend/`)
```bash
cd backend
uv run pytest
uv run ruff check .
uv run mypy app
uv run lint-imports
```

### Frontend (`frontend/`)
```bash
cd frontend
npm run check
npm run gen:api   # Regenerate openapi.json and TypeScript API types
```

---

## Documentation

- [Product Requirements (PRD)](docs/PRD.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Data Model](docs/DATA_MODEL.md)
- [Ingestion & Imports](docs/INGESTION.md)
- [Roadmap](docs/ROADMAP.md)
- [Open Questions & Decisions](docs/OPEN_QUESTIONS.md)
