---
trigger: glob
globs: frontend/**
description: Frontend conventions for the SvelteKit SPA
---

# Frontend rules

- SvelteKit adapter-static with SPA fallback; no +page.server.ts or +server.ts.
- TypeScript strict. API calls only via the generated client in src/lib/api/
  (`npm run gen:api`).
- Shared components: MediaCard, Cover (small covers with a fallback icon), RatingInput (1–10), StatusPicker,
  FollowToggle, ListPicker, NotesEditor, FilterPanel, RangeSlider,
  ProgressBar, FeaturedCarousel (top of Home), EpisodeScoreHeatmap, ScreenSectionView, SectionPage, LibraryView, MediaShelf,
  UpNextCard, WideCover (16:9 picture of a title),
  TrackingBar, ExternalRatingsRow (site logos), TrailerLink, BoxCover (board game covers),
  OwnershipPicker, TitleResults and TitleDetailPage (books, board games, video games); generic ones
  in `components/ui/` (SegmentedTabs, ResultsGrid, ShuffleBar, FilterChips, SearchInput,
  ToggleSwitch, ConfirmButton, Sheet for every menu and window, Rail for every row that
  scrolls sideways). Pages have no maximum width; use the grids in `app.css`, which add columns. Labels, statuses and links per kind come from `utils/media.ts`. Section differences via props, not copies. Components take a
  mediaId (+ optional season/episode), never section-specific IDs for user actions.
- No login/sign-up pages; logout links to
  `https://<team>.cloudflareaccess.com/cdn-cgi/access/logout` (team from config). No tags UI.
- Anime: standalone entries; related entries as links; English title, fallback romaji;
  MAL + AniList scores and links.
- Movies/TV/episodes: TMDB + IMDb rating and votes (IMDb hidden when missing).
- Live TMDB lists (search, trending, discover): the API returns final cards (anime already
  removed, IMDb ratings attached). Show skeleton cards while loading; never remove a rendered
  card. Load more with `next_cursor`; stop when it is `null`. A page may have fewer than 20
  items while the cursor is not null — keep "Load more" visible.
- Discover (Movies/TV): unified Discover view with dual rating and vote filters (TMDB + IMDb),
  unified sorting (TMDB + IMDb metrics), and a `Hide unreleased` toggle. The random mix is the
  default order (D-12). Use the cursor from the API; never page by offset.
- Settings: The 18+ toggle is described as affecting discovery only (tracked titles stay visible).
- Imports: show the upload limits next to the file picker; show 413/rejection reasons clearly.
- Import report: show the Trakt "anime skipped" warning prominently, and the ambiguous list.
- Calendar supports Month, Week (list layout), and List (only days with releases, with posters) views.
- Admin: jobs per lane with heartbeat age and lost-lease count; cache stats (entries, max
  size, hit rate); backup history from `backup_runs` (status, file, size, age) with a warning banner when the
  last success is older than 36 h or the last attempt failed.
- Admin user delete: confirmation dialog states that deletion is permanent and removes all of
  the user's data; if Access still allows the email, they return as a new empty user.
- About page: TMDB attribution and the IMDb statement from PRD NF-5.
- Corners: `.squircle` (controls, cards) and `.squircle-sm` (labels), never `rounded-*`, except on artwork and round
  things.
- Look (R111, docs/UI_REVAMP_SPEC.md): crimson is `accent`, greys are `slate` (warm in this app); white text on
  `accent` needs 500 or darker. `rose` only means danger, a filled `accent` means selected. Quick add from cards goes
  through `utils/quickAdd.ts`.
- Mobile-first Tailwind; check 375 px and 1440 px. Labels on inputs; keyboard-usable episode grid.
