# Media Tracker — agent instructions

Self-hosted Trakt replacement for Movies, TV and Anime, plus books, board games and video games. Multi-user, single tenant,
Docker Compose on a home mini PC behind Cloudflare Tunnel + Access.
Data: TMDB API, IMDb datasets, AniList (one-time Kaggle dataset seed + daily GraphQL
API sync), MAL seasonal HTML scraper, Open Library API (books), IGDB API (video games), an
uploaded CSV (board games; the app never contacts BoardGameGeek), users' Stremio and Nuvio accounts.

## Source of truth

Read before any task and follow exactly:

- @docs/PRD.md — requirements (IDs like T-4, D-5)
- @docs/ARCHITECTURE.md — stack, containers, auth, boundaries, jobs
- @docs/DATA_MODEL.md — tables, indexes, media identity, conflict rule
- @docs/INGESTION.md — AniList, MAL, IMDb jobs and user imports
- @docs/ROADMAP.md — milestones and acceptance checks
- @docs/OPEN_QUESTIONS.md — open questions and decisions log

If a request conflicts with the docs, say so and ask first. If something is not
specified, add it to OPEN_QUESTIONS.md and ask — do not guess. Update docs in the same
change when a decision changes. Never add out-of-scope features (PRD §12).

## Stack (do not substitute)

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, httpx, PyJWT,
  kagglehub, lxml (only for the MAL XML user import), beautifulsoup4 (exclusively for MAL seasonal scraping in app/ingestion/mal/), APScheduler, cachetools, uv.
- Frontend: SvelteKit + TypeScript, adapter-static SPA, Tailwind, Chart.js.
- DB: PostgreSQL 16 + pg_trgm. Jobs: Postgres `jobs` table + worker container.
- No Redis, no SQLite, no LLMs, no embeddings, no HTML scraping (no BeautifulSoup except in
  app/ingestion/mal/ for seasonal stats), no extra services (except the `backup` sidecar in ARCHITECTURE §2).

## Working style

- One milestone (or slice) per task; reference requirement IDs in commits.
- Plan first: list files and migrations before editing.
- Every feature ships with tests, including the failure tests listed for its milestone;
  run ruff, mypy, pytest, lint-imports, svelte-check before declaring done.
- Never commit secrets.

## Commands

- `docker compose up --build`
- `cd backend && uv run pytest` · `uv run ruff check .` · `uv run mypy app` · `uv run lint-imports`
- `cd backend && uv run alembic revision --autogenerate -m "<msg>"` then review
- `cd frontend && npm run check` · `npm run gen:api`

## Git

- One branch per milestone or task: feat/m0-scaffold, feat/m1-anime-data, fix/..., docs/...
- Small commits in Conventional Commits format (feat:, fix:, docs:, test:, chore:, refactor:),
  referencing requirement IDs where relevant, e.g. "feat(auth): verify CF Access JWT (U-3)".
- Never commit secrets, `compose.override.yaml`, .env files, downloaded datasets or uploads.
- Run all checks (ruff, mypy, pytest, lint-imports, svelte-check) before every commit that
  touches code.
- Every merge to main raises the app version (R110), as the last commit before the merge, counted
  from the version on main: `cd frontend && npm version patch --no-git-tag-version` for fixes, docs
  and chores, `minor` for new features, `major` only when I ask for it.
  A version with a new feature also gets an entry in `frontend/src/lib/changes.ts` (R128).
- Never force-push or rewrite history on main. Merge to main only after I approve.
- At the end of each task, show the commit list and a short summary.
