# Monidio Media — VisionOS / Sonoma Spatial Glass UI Revamp Specification

Status: approved 2026-10-22 (R64). Implemented phase by phase on `feat/ui-revamp`:

| Phase | Scope | Section |
|---|---|---|
| 1 | Design tokens, tilt action, app shell (layout, desktop dock, mobile nav, header/search) | §2–§4 |
| 2 | Shared tracking components | §5 |
| 3 | Detail pages (hero, tilt poster, bento grid) | §6 |
| 4 | Discovery, catalog, calendar, stats, lists, history, settings, admin, about | §7 |

Decisions taken when adopting this spec (R64):

- **Dark-only.** The theme picker is removed from Settings and the frontend no longer applies
  `user_settings.theme`. The DB column stays (unused) to avoid a migration.
- **System fonts only.** No web-font downloads or bundled font files. The `Inter` /
  `JetBrains Mono` names stay first in the font stacks so a locally installed copy is used.
- **Accessibility.** The tilt action is disabled under `prefers-reduced-motion: reduce`; the
  10-star rating popover is keyboard operable and labelled (frontend rules: labels on inputs).
- Tailwind 3 has no `pl-68`; use `md:pl-[272px]`.
- `CommunityRatings` (listed in `.agents/rules/frontend.md`) follows the same glass styling.

## 1. Architectural Guardrails & Non-Negotiables

Before modifying any file in `frontend/src/`, adhere strictly to these rules:

1. **Zero Backend Changes & Strict API Contracts**: All API calls must continue using the
   generated client in `src/lib/api/` (`openapi-fetch`). Do not invent or assume backend
   fields that do not exist in `src/lib/api/schema.d.ts`.
2. **Svelte Syntax & TypeScript Strictness**: Maintain existing reactive component contracts
   (`export let`, `$:`, `createEventDispatcher`) so all parent-child bindings across routes
   remain compatible. `cd frontend && npm run check` (`svelte-check`) must pass with
   **0 errors and 0 warnings**.
3. **Canonical Library Statuses**: `'watching' | 'completed' | 'plan_to_watch' | 'dropped'`
   (plus `null` for un-tracked). Do **not** add an `'on_hold'` status.
4. **SPA Architecture**: Keep `@sveltejs/adapter-static` rules (no `+page.server.ts` or
   `+server.ts`).
5. **Component Props Preservation**: Shared components in `src/lib/components/tracking/`
   (`MediaCard`, `StatusPicker`, `RatingInput`, `ListPicker`, `FollowToggle`,
   `FavouriteButton`, `NotesEditor`, `ProgressBar`, `FilterPanel`, `RangeSlider`,
   `EpisodeGrid`, `EpisodeScoreHeatmap`, `AnimeSeasonComparison`, `ScreenSectionView`) must
   keep their existing exported props and dispatched events (new optional props allowed).

## 2. Global Design System & CSS Tokens (`frontend/src/app.css`)

### 2.1 Aesthetic Direction

- **Theme**: VisionOS / macOS Sonoma spatial glassmorphism, dark only.
- **Canvas Base**: Deep obsidian `#05060b` with fixed, non-interactive ambient radial light
  blooms behind the app shell and a subtle SVG fractal noise overlay (`opacity: 0.025`).
- **Typography**: System sans stack (`Inter`, `-apple-system`, `BlinkMacSystemFont`, …) for UI
  and a monospace stack (`JetBrains Mono`, `ui-monospace`, …) for numeric metrics,
  timestamps, episode codes (`S1E1`) and scores. No font downloads.

### 2.2 Unified Component Classes (`@layer components`)

Every card, control, popover and chip across all routes uses these tokens:

| Class | Use |
|---|---|
| `.glass-card` | Outer cards — 20px radius, specular 1px border, 36px blur |
| `.glass-card-interactive` | Hoverable cards (media cards, continue-watching) |
| `.glass-dock` | Floating navigation dock / mobile bar — 26px radius |
| `.glass-popover` | Dropdowns, popovers, tooltips — near-opaque to stop text bleed, 14px radius |
| `.glass-inset` | Inset wells (tracker bar, segmented switchers) — 14px radius |
| `.glass-control` | Buttons / triggers — 36px tall, 10px radius |
| `.glass-control-active` | Active / selected state of a control |
| `.btn-primary-action` | Primary CTA — indigo→violet gradient |
| `.meta-chip` | Genres, studios, companies, languages — 8px radius |
| `.bento-label` | Bento card section heading (11px uppercase, tracked) |
| `.glass-input` | Form inputs, selects, textareas |

The exact values live in `frontend/src/app.css` (source of truth once implemented).

## 3. Reusable 3D Tilt Action (`frontend/src/lib/actions/tilt.ts`)

A Svelte action providing mouse-tracking 3D perspective tilt and a radial specular glare
overlay for hero posters on detail pages (`/movies/[id]`, `/tv/[id]`, `/anime/[anilistId]`,
`/actors/[id]`, and season detail pages).

- Options: `maxTilt` (default 9°), `scale` (default 1.025), `perspective` (default 900px).
- Creates a `[data-tilt-glare]` child if absent (absolute, `pointer-events: none`,
  `border-radius: inherit`), fading in a radial white gradient that follows the cursor.
- Resets smoothly on `mouseleave`.
- Does nothing when `prefers-reduced-motion: reduce` matches.
- `update(options)` and `destroy()` supported; listeners removed on destroy.

## 4. App Shell & Navigation

### 4.1 `frontend/src/routes/+layout.svelte`

- Fixed ambient background (`pointer-events-none fixed inset-0 z-0 overflow-hidden`) with
  three blurred radial orbs (`indigo-600/15`, `sky-500/10`, `purple-600/10`, `blur-[110px]`).
- Desktop left padding clears the floating dock: collapsed `md:pl-24`, expanded
  `md:pl-[272px]`.
- `<Header />` and `<main>` wrapped in `relative z-10`.

### 4.2 Spatial Left Navigation Dock (`DesktopNav.svelte`)

- Floating dock: `hidden md:flex flex-col fixed left-3.5 top-3.5 bottom-3.5 z-40 glass-dock`
  with width `w-[68px]` (collapsed) / `w-60` (expanded).
- Groups:
  1. **Brand mark** — gradient squircle (`w-10 h-10 rounded-[14px] from-indigo-500
     to-purple-600`, glow, `border-white/25`) + "Monidio" when expanded.
  2. **Discovery & Catalog** — `/`, `/anime`, `/movies`, `/tv`.
  3. Divider `h-px bg-white/[0.08] my-1.5 mx-2`.
  4. **Tracking & Insights** — `/lists`, `/history`, `/calendar`, `/stats`.
  5. **System & Footer** (bottom) — Admin (`$isAdmin`, amber highlight), `FOOTER_NAV_ITEMS`,
     user identity + logout (`$currentUser?.logout_url ?? '/cdn-cgi/access/logout'`), and the
     expand/collapse button at the very bottom (no overhanging button).
- Active item: glowing left pill (`w-1 h-5 rounded-r bg-indigo-400 shadow-[0_0_8px_#818cf8]`),
  `bg-gradient-to-br from-indigo-500/25 to-purple-500/15`, `border-indigo-400/35`, white text.
- Collapsed: hover/focus shows a `.glass-popover` tooltip at `left-[calc(100%+12px)]`.

### 4.3 Mobile Navigation (`MobileNav.svelte`)

- Floating bar: `md:hidden fixed bottom-3 left-3 right-3 h-16 glass-dock rounded-[22px] z-40`.
- "More" drawer sheet: `.glass-popover rounded-t-[24px]`.
- `<main>` bottom padding clears the floating bar.

### 4.4 Header & Spotlight Search (`Header.svelte`)

- Sticky bar: `sticky top-0 z-30 h-16 px-4 md:px-8 bg-[#05060b]/70 backdrop-blur-xl
  border-b border-white/[0.06]`.
- Left breadcrumb: section title; on sub-routes (e.g. `/movies/123`, `/tv/1/season/2`) a
  clickable parent link plus the sub-page label (`Movies / Details`, `TV Shows / Season`).
- Centre search shell: `h-10 max-w-xl rounded-[12px] bg-[#0c0f1a]/90 border-white/12`,
  indigo search icon, placeholder "Search movies, TV shows, anime...", keycap
  `<kbd>` showing `ESC` when focused and `⌘K` / `Ctrl K` otherwise. `⌘K` / `Ctrl+K` focuses the
  input (window keydown handler).
- Live dropdown (`.glass-popover mt-2 rounded-[14px]`): poster thumb (`w-8 h-11
  rounded-[6px]`), title, `★ score`, glowing library status dot if tracked, right-aligned
  monospace `{year ?? 'TBA'} · {KIND}`.

## 5. Shared Tracking Components (`frontend/src/lib/components/tracking/`)

### 5.1 `StatusPicker.svelte`

- Trigger `.glass-control` with an 8px glowing dot + status label (`Add to Library` with a
  neutral dot when `null`) + chevron.
- Dots: `plan_to_watch` cyan-400, `watching` amber-400, `completed` emerald-400, `dropped`
  rose-400, each with a matching `shadow-[0_0_8px_…]` glow.
- Menu `.glass-popover w-52 p-1.5 mt-2 z-50`: allowed statuses with dot, label, check on the
  active one (`bg-indigo-500/20 border-indigo-400/30`); `Remove from Library` at the bottom
  when tracked.

### 5.2 `RatingInput.svelte` (10-star popover, no word labels)

- Keeps props (`mediaId`, `seasonNumber`, `episodeNumber`, `rating`, `label`) and the
  `change` event; adds optional `compact = false`.
- Trigger `.glass-control` (or `h-7 px-2.5 text-[11px]` when compact): gold star,
  `{label}:`, amber mono `{rating} / 10` or `Unrated`, chevron.
- Popover `.glass-popover w-[280px] p-3.5 z-50`: header (mono uppercase label left; amber
  `{hoverRating ?? rating} / 10` right), divider, 10 star buttons. Hover `N` lights `1..N`;
  click `N` → `PUT /api/v1/ratings` with `rating: N`, closes. `Clear rating` footer when
  rated → `DELETE /api/v1/ratings/{media_id}`.
- Keyboard: stars are buttons with `aria-label="Rate N out of 10"`; Escape closes.

### 5.3 `ListPicker.svelte`, `FollowToggle.svelte`, `FavouriteButton.svelte`

- Triggers `.glass-control`, active `.glass-control-active`; ListPicker menu
  `.glass-popover w-60 p-2 mt-2 z-50`.

### 5.4 `MediaCard.svelte`

- `.glass-card-interactive overflow-hidden rounded-[16px] flex flex-col group`.
- Poster `aspect-[2/3] relative overflow-hidden bg-[#080a12]`, hover zoom
  `group-hover:scale-[1.04] duration-500`.
- Overlaid badges: `bg-black/65 backdrop-blur-md border-white/15` pills.

### 5.5 `FilterPanel`, `RangeSlider`, `ProgressBar`, `NotesEditor`

- FilterPanel `.glass-card`, Reset `.glass-control`, Apply `.btn-primary-action`; genre pills
  `.meta-chip` / `.glass-control-active` when selected.
- ProgressBar track `bg-white/[0.08] border-white/[0.05] rounded-full`; fill indigo→purple
  gradient (watching) or emerald-400 (completed).
- NotesEditor textarea `.glass-input`, Save `.glass-control`.

## 6. Detail Pages — Hero & Bento Grid

Applies to `movies/[id]`, `tv/[id]`, `anime/[anilistId]`, `actors/[id]`,
`tv/[id]/season/[n]`, `anime/[anilistId]/season/[n]`.

### 6.1 Hero Card (`glass-card relative overflow-visible p-6 md:p-7`)

1. **Backdrop** (`backdrop_path` / `banner_image`) inside the card (`absolute inset-0
   rounded-[20px] overflow-hidden pointer-events-none z-0`), right-aligned image
   (`md:w-[72%] opacity-45`) faded by a horizontal and a bottom gradient into `#0b0e18`.
2. **Tilt poster**: `w-48 md:w-[230px] aspect-[2/3] rounded-[16px] border-white/15
   shadow-2xl relative` with `use:tilt`. No overlay buttons on the poster.
3. **Tracker bar** `.glass-inset p-2.5 relative z-30 flex flex-wrap gap-2.5`: StatusPicker,
   FollowToggle, RatingInput, ListPicker, and the primary `Mark Watched` / `+ Rewatch`
   (`.btn-primary-action`, `sm:ml-auto`).
4. **Community ratings row**: only rating badges (TMDB + IMDb for Movies/TV, MAL + AniList
   for Anime) as `.glass-control` links. Trailer and Reddit move to §6.2 card 3.
5. **Genres** as `.meta-chip`; synopsis below.

### 6.2 3-Column Bento Row (Movie, TV, Anime)

`grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch`; each card
`glass-card p-6 flex flex-col justify-start` (content top-aligned under `.bento-label`).

1. **Box Office** (Movies): Budget / Revenue rows; when both > 0, a divider and a
   `{(revenue / budget).toFixed(2)}x ROI` badge with a thin bar. **TV / Anime**: broadcast
   metrics (status, episodes, runtime, season/year, source).
2. **Production**: companies / studios / networks as `.meta-chip`, then countries.
3. **Audio & Languages** (spoken languages / origin country as `.meta-chip`), then
   **Watch & Discuss** (`pt-4 mt-4 border-t border-white/[0.07]`): `Watch Trailer` (if
   `trailer_url`) and `Reddit` (Google search scoped to Reddit) as `.glass-control` buttons.

## 7. Catalog, Discovery, Calendar, Stats & Utility Routes

1. **Discover home** (`routes/+page.svelte`): hero banner `.glass-card` with glow; Continue
   Watching `.glass-card-interactive p-4` with `.btn-primary-action` quick mark; Recent
   Activity and quick-nav cards `.glass-card`.
2. **Section views** (`ScreenSectionView.svelte`, `routes/anime/+page.svelte`): mode
   switcher `.glass-inset p-1` with `.glass-control-active` active tab; TMDB/IMDb source
   switch `.glass-card p-3`.
3. **Calendar**: period nav and view switcher `.glass-inset p-1`; month cells `.glass-card
   p-2.5 rounded-[16px]` (today `border-indigo-400/50 bg-indigo-500/10`); week/list day
   containers `.glass-card p-4`.
4. **Stats**: KPI, charts, heatmap, yearly recap `.glass-card p-6`. Chart.js: grid
   `rgba(255,255,255,0.06)`, ticks `#94a3b8`, Movies `#34d399`, TV `#818cf8`, Anime `#38bdf8`
   (0.85 alpha).
5. **Lists & History**: `.glass-card` and `.glass-control` throughout.
6. **Settings, Admin, About**: panels `.glass-card p-6`, inputs `.glass-input`, primary
   buttons `.btn-primary-action`. Preserve all required copy: 18+ discovery description,
   upload limits, Trakt anime skipped banner, backup 36 h warning, permanent user delete
   confirmation, TMDB/IMDb attribution.
