# Monidio Media — UI Specification

**Current look: Reel (R111, 2026-12-31).** It replaced the colours, font, corners, navigation and Home
of the glass design below; §2 and §4 describe Reel. Where the older sections still name indigo, violet,
glows or larger corners, Reel's tokens apply. Class names kept their `glass-` prefix.

Status: approved 2026-10-22 (R64). Implemented phase by phase on `feat/ui-revamp`:

| Phase | Scope | Section |
|---|---|---|
| 1 | Design tokens, tilt action, app shell (layout, desktop dock, mobile nav, header/search) | §2–§4 |
| 2 | Shared tracking components | §5 |
| 3 | Detail pages (hero, tilt poster, fact tiles) | §6 |
| 4 | Discovery, catalog, calendar, stats, lists, history, settings, admin, about | §7 |

Decisions taken when adopting this spec (R64, updated by R69):

- **Light / Dark / System mode (R69).** Originally dark-only under R64/R65; updated to support **Device** (default, follows `prefers-color-scheme` live, R98), **Light**, and **Dark** themes persisted in browser `localStorage` (`monidio_appearance`) without restoring `user_settings.theme` in Postgres.
- **One bundled font (R111).** Archivo with its width axis (`@fontsource-variable/archivo`), served by the app; no downloads from other sites.
- **Accessibility.** The tilt action is disabled under `prefers-reduced-motion: reduce`; the
  10-star rating popover is keyboard operable and labelled (frontend rules: labels on inputs).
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
   (`MediaCard`, `StatusPicker`, `RatingInput`, `ListPicker`, `TrackingBar`,
   `NotesEditor`, `ProgressBar`, `FilterPanel`, `RangeSlider`,
   `EpisodeScoreHeatmap`, `AnimeSeasonComparison`, `ScreenSectionView`) must
   keep their existing exported props and dispatched events (new optional props allowed).

## 2. Global Design System & CSS Tokens (`frontend/src/app.css`)

### 2.1 Aesthetic Direction

- **Theme**: warm black (`#120e0f`) and warm white modes via `html.dark` / `html.light` (`Device | Light | Dark`, R69, R98). Flat surfaces, no glows; blur only on floating chrome.
- **Colours** (`tailwind.config.js`): `accent` is crimson (400 `#f2415a`, 500 `#d62a43`, 600 `#c9233c`; white text needs 500 or darker), `slate` is a warm grey. A filled `accent` means selected or the main action, a switched-on button is a lighter neutral, `rose` means danger.
- **Typography**: Archivo. Page titles and the featured title are wide (`font-stretch` 115–118%) and black. Labels are in sentence case. Monospace only for key caps and technical values on the Admin page.
- **Corners**: squircles for buttons, tabs, fields, menus and cards (`.squircle`), smaller ones for
  labels and the tabs inside a strip (`.squircle-sm`). The classes of 2.x that draw a control already have
  them. Sizes: `--squircle` and `--squircle-sm` in `app.css`. Browsers without `corner-shape` (Safari,
  Firefox) show round corners instead. Artwork keeps plain 6 px corners; switches, progress bars and
  dots stay round.

### 2.2 Unified Component Classes (`@layer components`)

Rules for phones (below 1024 px unless noted):

- **Text:** `text-xs` is 14 px, `text-sm` 16, `text-base` 17 and `text-lg` 19 (13, 15, 17 and 19 px on
  computers), set by variables in `app.css`; no text below 13 px (11 px on computers). Titles in cards
  and rows take two lines before they are cut.
- **Rows that scroll sideways** (tabs, sort and filter controls) fade out at the right end while there is more
  (`edgeFade.ts`).
- **Scores:** `.score-row` shows the scores of a title as logo and number without boxes
  (`Score.svelte`), four in a row below 640 px, with the user's own score on a line above. Votes and
  the scale are in the tooltip.
- **Sideways rows:** use `.rail`. It runs to the edges of the screen or card.
- **Menus and windows:** always `Sheet.svelte`. On phones it slides up from the bottom and closes with
  the back button, a swipe down, the X or a tap outside. The long menus (More and Filters) pass `tall` and
  share one height, 82% of the screen; short ones are as high as their content (R137). A swipe moves the
  menu and the dark layer with the finger, and the menu leaves at the speed of the finger
  (`utils/swipe.ts`). On computers it is a popover or a centred window. The back button works through a step in the browser history (`utils/overlay.ts`). The
  search on phones uses the same step.
- **Poster cards:** nothing but the 18+ badge covers the artwork. Status, owned and the plus
  button stand below it.
- **Long lists:** the next titles load shortly before the end scrolls into view (`nearEnd`); the
  Load More button stays for when that fails.
- **Top of a title's page:** the title stands beside the poster, everything else below both.
- **Seasons of an anime:** parts are rows with a line between them, not boxes inside boxes.

Every card, control, popover and chip across all routes uses these tokens:

| Class | Use |
|---|---|
| `.glass-card` | Outer cards — 6px radius, 1px border, flat background |
| `.glass-card-interactive` | Hoverable cards (media cards, continue-watching) — scoped transform, border-color, background-color, and box-shadow transitions |
| `.bottom-bar` | Full-width bottom bar on phones |
| `.glass-popover` | Dropdowns, popovers, tooltips — opaque to stop text bleed, 6px radius |
| `.glass-inset` | Inset wells (tracker bar, segmented switchers) — 6px radius |
| `.glass-control` | Buttons / triggers — 36px tall, 6px radius |
| `.glass-control-active` | Filled crimson for a selected tab or filter; on a `.glass-control` or `.meta-chip` a lighter neutral |
| `.btn-primary-action` | Primary CTA — filled crimson |
| `.meta-chip` | Genres, studios, companies, languages — 6px radius |
| `.bento-label` | Bento card section heading (13px, sentence case) |
| `.glass-input` | Form inputs, selects, textareas (`color-scheme: dark`, `text-base sm:text-xs` to prevent iOS Safari focus zoom, border/shadow-only transition to prevent backdrop-filter focus flash) |

The exact values live in `frontend/src/app.css` (source of truth once implemented).

## 3. Reusable 3D Tilt Action (`frontend/src/lib/actions/tilt.ts`)

A Svelte action providing mouse-tracking 3D perspective tilt and a radial specular glare
overlay for hero posters on detail pages (`/movies/[id]`, `/tv/[id]`, `/anime/[anilistId]`,
`/actors/[id]`, and season detail pages).

- Options: `maxTilt` (default 9°), `scale` (default 1.025), `perspective` (default 900px).
- Creates a `[data-tilt-glare]` child if absent (absolute, `pointer-events: none`,
  `border-radius: inherit`), fading in a radial white gradient that follows the cursor.
- Resets smoothly on `mouseleave`.
- Does nothing when `prefers-reduced-motion: reduce` or `(hover: none), (pointer: coarse)` matches (preventing stuck tilt after touch taps).
- `update(options)` and `destroy()` supported; listeners removed on destroy.

## 4. App Shell & Navigation

### 4.1 Header (`Header.svelte`)

- Sticky bar: on computers the title and tabs of the page (4.2), search and the user's initial, which opens the account menu on every size: light or
  dark, Settings, Admin, About and Sign out (R116). Below 1024 px it starts with the logo; from
  1024 px that is in the side panel.
- See-through while the featured titles of Home are behind it (`featuredOnTop` in `stores/ui.ts`).
- On phones it hides on scroll down and returns on scroll up; the search button opens
  `SpotlightSearch` over the whole width.
- Search: `⌘K` / `Ctrl+K` focuses, `Esc` or a click outside closes. Results show poster, title,
  score, library status, year and kind.

### 4.2 Side panel (`SidePanel.svelte`)

- The main menu from 1024 px (R130): a narrow bar over the full height on the left with the logo and
  the visible sections, each a symbol with its name below (`.panel-link`). The open one has a crimson tint.
- The title and tabs of a page stand in the header: put them in `ui/PageTop.svelte`, or use the
  action `toHeader` on other elements. On phones they stay at the top of the page.
- The user's own pages (Watching, Lists, Library, History, Calendar, Stats) are tiles in the account
  menu, each with a few words from `stores/waiting.ts`.
- `--panel-width` on `.app-shell` is its width (0 on phones). Anything that spans the page uses
  `calc(100vw - var(--panel-width))`.

### 4.3 Phones (`MobileNav.svelte`)

- Full-width bottom bar below 1024 px (R81): Home, the first three visible sections and More, which
  opens a sheet with one line per other section and page (`.more-row`, R130). Watching, Lists and
  Calendar have a number. The page behind doesn't scroll while it is open.
- The bar has symbols only. The open section is a crimson squircle with its name beside the symbol
  (`.nav-pill-on`, R114); the other names are only there for screen readers.
- The header has the logo, a search field and the account menu; the name is only on computers.
- Tabs under a page title stand without a box; the open one is a tinted squircle (`.page-tabs`, on
  computers too, R115). Controls above a list stand
  in one row that scrolls sideways (`.control-row`, or `.rail` in `SectionPage`), without a card
  (`.flat-phone`), so that the titles start high on the screen.
- The sections of a title's page have a line between them instead of a box around each
  (`.flat-section`).
- On a title's page the cover is as wide as in a list (`.cover-half`), with the date, length, genres
  and scenes in the credits beside it. The summary shows three lines until it is clicked (`Overview.svelte`). The cast comes next.
- `<main>` keeps clear of the bar and the safe area (`safe-pb-main`).

### 4.4 Width and rows

- Pages have no maximum width; only forms and long texts do. `.media-grid`, `.media-grid-compact`,
  `.row-grid` (wide cards) and `.wide-grid` (wide pictures) add columns as the window grows. Phones
  show two posters in a row.
- `Rail.svelte` is every row that scrolls sideways (shelves, Continue Watching, cast, screenshots). It
  reaches the edges of the page, or of its card with `inset`, and does not snap. Once it comes near the
  screen all its pictures load. With a mouse it has arrows at the ends that
  move it by the cards that fit.
- `ResultsGrid.svelte` shows an error above the titles when a new filter fails, and below them when
  loading more fails.

## 5. Shared Tracking Components (`frontend/src/lib/components/tracking/`)

### 5.1 `StatusPicker.svelte`

- Trigger `.status-button`: the symbol and name of the status on its colour, with the number of watches
  from the second one; crimson `Add to Library` when `null`.
- Symbols and colours: `LIBRARY_STATUS_ICON`, `LIBRARY_STATUS_TEXT`; `[data-status]` sets `--status`.
- Menu in a `Sheet` (see 2.2): allowed statuses with symbol, label, check on the
  active one (`bg-indigo-500/20 border-indigo-400/30`); `Remove from Library` at the bottom
  when tracked (calls `POST /api/v1/watch-events/unwatch` with `{ media_id }` before
  `DELETE /api/v1/library/{media_id}` so all watched episodes/plays are cleared).

### 5.2 `RatingInput.svelte` (ten numbers, no word labels)

- Keeps props (`mediaId`, `seasonNumber`, `episodeNumber`, `rating`, `label`) and the
  `change` event; adds optional `compact = false`.
- Trigger `.glass-control` (or `h-7 px-2.5 text-[11px]` when compact): gold star,
  `{label}:`, amber mono `{rating} / 10` or `Unrated`, chevron.
- Ten numbers in a `Sheet` (280 px wide on computers), two rows of five (`.score-button`, R119). The
  header has the label on the left and the saved score on the right. A click on `N` sends
  `PUT /api/v1/ratings` with `rating: N` and closes. `Clear score` below when rated →
  `DELETE /api/v1/ratings/{media_id}`.
- Keyboard: the numbers are buttons with `aria-label="Rate N out of 10"`; Escape closes.

### 5.3 `TrackingBar.svelte`

- One row without a box: `StatusPicker`, `ListPicker` (the list icon, with a small heart on it for a favourite) and three dots,
  whose menu holds mark as watched or watch again, follow, owned and wishlist, and unwatch.

### 5.4 `MediaCard.svelte`

- The line with the year and the score stands at the bottom, at the same height on all cards of a row.
- A cover without a picture (`.cover-empty`) is light in the light theme. Small covers that stand alone
  (`Cover.svelte` with `name`) show the title instead of the section's icon.
- Poster with 6 px corners and the text below it, without a box (R111).
- Poster `aspect-[2/3] relative overflow-hidden bg-[#080a12]`, hover zoom
  `group-hover:scale-[1.04] duration-500`, `loading="lazy" decoding="async"`.
- The only badge on the cover is 18+ (`bg-rose-600/90`).
- The quick add button fills the top right corner of the cover (`.quick-add`), on computers too (R115); there
  a title that is not in the library shows it on hover. Its symbol
  and colour are the status: planned a cyan bookmark, watching a filled amber bookmark, completed a green
  check, dropped a grey X on a faded cover without colour; dark with a plus when the title is not in the
  library (`LIBRARY_STATUS_ICON`). The menu shows the same symbols. Below the cover stand the title in two
  lines and one line with the next episode, the year and the score.

### 5.5 `FilterPanel`, `RangeSlider`, `ProgressBar`, `NotesEditor`

- FilterPanel: **Filters**, with the number in use, and Shuffle or the sort order (`.filter-dock`). On phones they are
  one crimson button that floats above the bottom bar (R114); on computers they stand at the end of the row of tabs
  (`.page-tools`), at the right, with the filters in use below (R115, R139). Filters opens a `Sheet modal` with Hide at the top; closing it
  applies what was changed.
  It goes in the `filters` slot of `SectionPage`.
  Board Games uses it too, with its search and add buttons in the `title-actions` slot (R121).
- `SeasonRow`, `SeasonPartRow`: the seasons of a show or anime in a `.season-list`, without boxes (R120).
- Reset `.glass-control`, Apply `.btn-primary-action`; genre pills
  `.meta-chip` / `.glass-control-active` when selected.
- RangeSlider uses `touch-none` on the track and larger thumbs (`w-5 h-5 sm:w-4 sm:h-4`) on touch screens.
- ProgressBar track `bg-white/[0.08] border-white/[0.05] rounded-full`; fill crimson (watching) or emerald-400 (completed).
- NotesEditor textarea `.glass-input`, Save `.glass-control`.
- EpisodeScoreHeatmap stands beside the episodes from 1280 px (`.season-columns`, R115), else above them.
  Its tiles use dark translucent glass tints (`bg-emerald-500/20`,
  `bg-emerald-500/14`, `bg-teal-500/14`, `bg-sky-500/14`, `bg-amber-500/14`,
  `bg-orange-500/14`, `bg-rose-500/15`) with glowing borders and light text.

## 6. Detail Pages — Hero & Facts

Applies to `movies/[id]`, `tv/[id]`, `anime/[anilistId]`, `actors/[id]`,
`tv/[id]/season/[n]`, `anime/[anilistId]/season/[n]`.

### 6.1 Hero Card (`glass-card relative z-20 overflow-visible p-4 sm:p-6 md:p-7`)

1. **Backdrop** (`backdrop_path` / `banner_image`) inside the card (`absolute inset-0
   rounded-[20px] overflow-hidden pointer-events-none z-0`), right-aligned image
   (`md:w-[72%] opacity-45`) faded by a horizontal and a bottom gradient into `#0b0e18`.
2. **Tilt poster**: `w-36 sm:w-44 md:w-[230px]` (or `w-28 sm:w-36 md:w-44` when compact)
   `aspect-[2/3] rounded-[16px] border-white/15 shadow-2xl relative` with `use:tilt`
   (disabled on touch/coarse pointers). No overlay buttons on the poster.
3. **Tracker bar**: see 5.3. On season detail pages (`tv/[id]/season/[n]` and
   `anime/[anilistId]/season/[n]`), the Reddit season discussion link is a compact icon-only
   `.glass-control !w-9 !px-0` button (`sm:ml-auto`), and watched episode badges (`✓ Watched` /
   `✓ {count}×`) sit in the episode's top header row next to the title rather than between the
   action buttons. Season pages use `SeasonMenu` (title that changes the season) and `SeasonActions` (progress
   button, score, menu). Home uses `TitleRow` and `WeekStrip` (R114). Episodes
   (`EpisodeRowCard`) are a checklist whose lines open; the next one starts open (R114, R117).
4. **Community ratings row**: only rating badges (TMDB + IMDb for Movies/TV, MAL + AniList
   for Anime) as `.glass-control` links. Trailer and Reddit move to §6.2 card 3.
5. **Genres** as `.meta-chip`; synopsis below.

### 6.2 Facts (Movie, TV, Anime)

`FactTiles.svelte`: up to four `.glass-inset` tiles (two in a row on phones, one row on computers), each a
label, a value and a line of smaller facts. Movies: box office with its ratio to the budget, budget, makers
and countries, languages. TV: first aired, episodes, makers, languages. Anime: season, episodes, makers,
source. Unknown facts have no tile. The trailer and Reddit buttons stand below.

## 7. Catalog, Discovery, Calendar, Stats & Utility Routes

1. **Home** (`routes/+page.svelte`): from 1024 px a carousel of big titles (`FeaturedCarousel.svelte`, slides
   from `utils/featured.ts`), then Continue Watching, Reading & Playing and the shelves. Phones start with
   Continue Watching.
   - Up to six: the first two trending shows, the first two trending movies (without completed and dropped
     ones, or those among the last two) and the two titles of Continue Watching that were watched
     last. Hidden sections are left out.
   - It changes every 6 seconds; the bar of the shown title fills up until then. It waits while the
     pointer is on the title's buttons, while the keyboard is in the carousel, while the browser
     tab is hidden and while something is saved. Arrows, bars and a stop button; with reduced motion it
     starts stopped.
   - Buttons: Mark Watched and Plan to Watch, or the next episode of a title in progress.
   - Continue Watching is a row of wide pictures (`UpNextCard.svelte`) with progress and what is left.
     `WideCover.svelte` shows the backdrop, or the whole poster on a blurred copy; History uses it too.
   - Backdrop over the full width; a title without one gets its poster, blurred.
2. **Section views** (`ScreenSectionView.svelte`, `routes/anime/+page.svelte`): mode
   switcher `.glass-inset p-1` with `.glass-control-active` active tab; unified filter panel
   (`.glass-card`) with dual rating/vote thresholds (TMDB + IMDb for Movies/TV, AniList + MAL
   for Anime) and `Hide unreleased` checkbox.
3. **Calendar** (R125): the period is the page title, with arrows and a Filter button. Month: `.calendar-month`
   with covers in `.calendar-day`; week: `.calendar-week`; list: `.calendar-list`, both with
   `CalendarCover.svelte`.
4. **Stats**: KPI, charts, heatmap, yearly recap `.glass-card p-6`. Chart.js: grid
   `rgba(255,255,255,0.06)`, warm grey ticks, Movies `#d62a43`, TV `#e3a23c`, Anime `#4f9fb8`.
5. **Lists & History** (R123, R124): `/lists` has one `Rail` of `CoverLink.svelte` per list, and `/lists/[id]`
   one list with its rows. History has one `.history-day` per day below the sticky `.week-bar`.
   Library (R131) is `LibraryView.svelte` with `LibraryTiles.svelte` (`.status-tile`) above the titles.
   Continue Watching on computers (R122) uses `.up-next-grid` and a `Rail` of `CoverLink.svelte`.
6. **Settings, Admin, About** (R127 to R129): lists of `.line-row` without boxes, `.soft-tile` for
   the few tiles. A setting is a `ChoiceSetting` (a few choices, also on and off) or a `SettingRow`
   with its own content, and saves through `stores/settings.ts`. Preserve all required copy: 18+ discovery description,
   upload limits, Trakt anime skipped banner, backup 36 h warning, permanent user delete
   confirmation, TMDB/IMDb attribution.
