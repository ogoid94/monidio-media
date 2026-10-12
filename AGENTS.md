# Media Tracker — agent instructions

Self-hosted Trakt replacement for Movies, TV and Anime. Multi-user, single tenant,
Docker Compose on a home mini PC behind Cloudflare Tunnel + Access.
Data: TMDB API, IMDb datasets, AniList Kaggle dataset, AniList GraphQL API (airing
refresh only), MAL API v2.

## Source of truth

Read before any task and follow exactly:

- @docs/PRD.md — requirements (IDs like T-4, D-5)
- @docs/ARCHITECTURE.md — stack, containers, auth, boundaries, jobs, recommendations
- @docs/DATA_MODEL.md — tables, indexes, media identity, conflict rule
- @docs/INGESTION.md — AniList, MAL, IMDb jobs and user imports
- @docs/ROADMAP.md — milestones and acceptance checks
- @docs/OPEN_QUESTIONS.md — open questions and decisions log

If a request conflicts with the docs, say so and ask first. If something is not
specified, add it to OPEN_QUESTIONS.md and ask — do not guess. Update docs in the same
change when a decision changes. Never add out-of-scope features (PRD §12).

## Stack (do not substitute)

- Backend: Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, Pydantic v2, httpx, PyJWT,
  kagglehub, lxml (MAL XML import), APScheduler, cachetools, uv.
- Frontend: SvelteKit + TypeScript, adapter-static SPA, Tailwind, Chart.js.
- DB: PostgreSQL 16 + pg_trgm. Jobs: Postgres `jobs` table + worker container.
- No Redis, no SQLite, no LLMs, no embeddings, no HTML scraping, no extra services
  (except the `backup` sidecar in ARCHITECTURE §2).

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
