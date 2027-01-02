# Open questions

Agents: add new questions here (with a suggested default) instead of guessing.

| # | Question | Suggested default |
|---|---|---|
| Q5 | **Anime from Stremio add-ons with Kitsu IDs** (e.g. "Anime Kitsu") are listed as not matched. Support them? | Only if you use such an add-on: AniBridge has no Kitsu IDs, so another mapping file would be needed. |

## Decisions log

### 2027-01-02 — Everyday-use review

| ID | Topic | Decision |
|---|---|---|
| R141 | Everyday-use review | Approved by Diogo. **Random Pick** in the Library picks from all titles that match the filters, not only the ones loaded so far, and leaves out the wishlist unless the Owned filter asks for it (`GET /api/v1/library/random`); amends R131. **Search as you type** shows a title that is exactly the search first, then titles that contain it, then the rest; within a section the source's own order stays. In the box that adds titles to a list, a click on the whole row adds the title and Escape closes the results. **Confirm buttons** wait 8 seconds for the second click instead of 4. **Calendar:** days without a picture have no dark shade. |

### 2027-01-02 — Design review

| ID | Topic | Decision |
|---|---|---|
| R139 | Design review | Chosen by Diogo. **Search and filters:** on computers they stand on the right above the titles on every page, as in the Library (R131), with the filters in use below them. **List button:** a favourite shows the list symbol with a small heart instead of only a heart, because the button opens all lists. |

### 2027-01-01 — Continue Watching order and Anime start

| ID | Topic | Decision |
|---|---|---|
| R135 | Order of Continue Watching | Asked for by Diogo, like Trakt: the title watched last comes first. Plays without a date (MAL and Stremio imports) no longer count as watched on the day of the import; titles with only such plays go last. A title in Watching without any play counts from the moment it got that status. Titles with an episode to watch still stand before those that are up to date (R122), also on Home when many are up to date, and the other choice in Settings (last added first) stays. |
| R136 | Anime opens on Discover | Asked for by Diogo: Anime opens on Discover like Movies and TV Shows, instead of on Trending, also after Trending was open earlier in the same visit. |

### 2027-01-01 — Administration, Settings, About and menu

Each chosen by Diogo out of five designs.

| ID | Topic | Decision |
|---|---|---|
| R127 | Administration | Five tabs instead of one long page: Overview, Sources, Runs, Users and System, with the open tab in the address. The overview has four tiles (jobs, last backup, API keys, failed), what needs the admin, and the latest runs. A job counts as failed only while its last finished run failed (`GET /api/v1/admin/latest-runs`); imports and syncs of users are left out, because users see those themselves. Sources has one row per source with its last result and Run or Upload. |
| R128 | Settings | One line per setting with its value on the right, in three groups: General, Watching, Apps and data. A click opens a menu or window. Every change is saved at once, so there is no Save button; when saving fails, the old value comes back. |
| R129 | About | A tile per data source, which opens its website, the required TMDB and IMDb sentences, and what is new in each version. The texts are in `frontend/src/lib/changes.ts`; every version with a new feature adds an entry, versions with only fixes don't. Keyboard shortcuts show only on computers. |
| R130 | Menu | Amends R111 and R116, in three rounds: first sections that unfold in a wide panel, then four mixes of tabs and a left bar, then five ways to group the user's own pages. On computers a narrow bar on the left has the sections, with a name below each symbol, and can't be collapsed. The title and tabs of a page stand in the header. Watching, Lists, Library, History, Calendar and Stats are tiles in the menu of the user's initial, above Settings; the number on the initial is the titles to continue plus the releases of today. On phones, More has one line per page, with the number of titles being watched, of lists, and of releases today. |
| R133 | Franchise and related entries | Asked for by Diogo: the franchise and the other related entries on anime pages start with their first row, and an arrow at the right of the heading opens and closes the rest. The movies of a collection work the same way. A card never shows more watched episodes than AniList counts. |
| R134 | Going back keeps the random order | Asked for by Diogo, amends R102. Going back from a title shows the same titles in the same order in Movies, TV Shows and Anime, with filters in use too, and also when the page of the title was refreshed. |
| R137 | Height and swipe of the phone menus | Asked for by Diogo. More and Filters open at the same height on phones, 82% of the screen, and the rows of More share it. Short menus (status, score, account) stay as high as their content. Swiping down starts without a jump, the dark layer fades along with the finger, and the menu slides off the screen at the speed of the finger instead of fading out halfway. |
| R140 | Containers without root rights | Approved by Diogo. `migrate`, `app`, `worker` and `backup` run as the user `monidio` (10001), so a break-in to the app has no root rights inside its container. Each container starts as root only to give the files in its volumes to that user, because older versions wrote them as root; it then drops the root rights. An existing install needs no step on the server. Going back to an older version also works, because root can read every file. The database password stays: the database publishes no port. |
| R138 | For You uses the whole library | Approved by Diogo, amends R70. The taste came from the 15 strongest likes and 20 dislikes, with ties settled by database ID; now every like and dislike counts. **Season scores:** the rounded average of a show's seasons, without specials, stands in when the show itself has no score. Episode scores are still not used. **Shows being watched:** a like of weight 0.8 from 3 episodes on, when unscored. **Recent watches:** a title watched today weighs 1.5 times as much, and the extra halves every 180 days; unknown dates get no extra. **Similar titles:** looked up for 8 likes (15 for anime), drawn anew each day (UTC) with the best-liked ones ahead, so the suggestions change daily. |
| R132 | Weekly refresh | Asked for by Diogo: a switch in Settings refreshes AniList, AniBridge, MyAnimeList and IMDb every Sunday at 03:00, in the time zone of the admin who switched it on. It applies to the whole app, so only admins see it, and it is off until switched on. The daily AniList and AniBridge runs stay. Replaces R4 and R52 for MAL and IMDb. |

### 2027-01-01 — Simpler covers and title pages

| ID | Topic | Decision |
|---|---|---|
| R113 | Simpler title pages | Asked for by Diogo, because the page of a title was too busy on phones. Removed: the tagline, the words before dates, and Where to Watch with its country setting (T-17, R77). The summary is closed to three lines, the cast follows it, and the cover is as big as in the lists. Genres are a line of text instead of labels. **Covers:** the status is a symbol in its colour instead of a check for every status: bookmark (planned), filled bookmark (watching), check (completed), X with a grey cover (dropped). **Buttons of a title**, chosen out of four designs: one big button in the colour of the status, one for lists, and three dots with the rest. **Scores**, chosen the same way: a small grid of logos and numbers below the user's own score, without vote counts. **Facts**, chosen the same way: four tiles instead of the three sections Box Office, Production and Audio & Languages. **Scenes during or after the credits**, chosen the same way: a yellow line beside the poster instead of labels. |
| R114 | New designs for phones | Each chosen by Diogo out of four designs. **Bottom bar:** it shows symbols, and only the open section shows its name, in a crimson squircle. The sections and their order stay the same (R81). **Filters:** only the tabs stand above the titles. Filters and Shuffle (the sort order for video games) float above the bottom bar, and Hide is at the top of the filter menu. **Season page:** the title opens a menu with all seasons (it replaces the links to the previous and next one), the scores stand beside the poster, and one button shows the progress and marks the rest; the user's score is a star, and watching again, Reddit and Unwatch are behind the dots. **Episodes:** a checklist with one line per episode: number, name, score (IMDb, else TMDB) and a tick. Only the next episode shows its picture; a tap on a line opens the picture, summary, both scores, the user's score, Reddit, Rewatch and Unwatch. The tick of a watched episode opens the line instead of removing the watch. **Recent Activity:** one row per title, with the episodes watched within a week of the latest one. **Upcoming This Week:** the next seven days in a row, instead of the rest of the calendar week, with a dot for each release and the releases of the chosen day below. |
| R115 | Clean look on computers | Chosen by Diogo ("All four"). **Covers:** the coloured corner with the status symbol replaces the "Plan to Watch" label, and one line with the year and the score replaces the lines with genres, votes and both scores. **Filters and tabs:** no boxes; the tabs stand on the left, and Filters and Shuffle (the sort order for video games) on the right. Hide is in the filter window. **Season page:** the scores of the episodes stand beside them from 1280 px. **Boxes:** none around Recent Activity, Upcoming, the progress and Next Up, nor around the controls of Library, Continue Watching and Calendar. |
| R116 | Account menu on top | Chosen by Diogo out of five designs. The user's initial replaces the light/dark button and opens light or dark, Settings, Admin, About and Sign out, on phones and computers. On phones it slides up like the other menus, and back closes it. More on phones only holds places to go. |
| R117 | Open episode | Asked by Diogo: a click anywhere on an open episode closes it, except on its buttons. The next episode starts fully open and collapses the same way; marking it watched closes it and opens the one after it. |
| R118 | Less clutter on anime pages and covers | Asked for by Diogo. **Covers:** no place numbers ("#1") in Trending and Board Games; the order stays the same. Ranks from BoardGameGeek stay on a board game's own page. **Title pages:** the progress of a show or anime takes the whole width beside or below the cover. **Anime seasons:** the AniBridge version, date and refresh error are gone; the Admin page still shows failed syncs. |
| R119 | Giving a score | Chosen by Diogo out of four designs: ten numbers in two rows of five instead of ten stars; one tap gives the score. |
| R120 | List of seasons | Chosen by Diogo out of four designs for anime, and used for TV shows too: one row per season without boxes, with the year, the episodes, the user's score and one score of a site (IMDb, else TMDB, MyAnimeList or AniList). A watched season has a green tick at the far right, after the arrow of a season with parts, so that all ticks stand in one line, and only a season in progress has a progress line. All scores are on the page of the season. |
| R121 | Top of Board Games | Chosen by Diogo out of four designs: like Movies, only the tabs stand above the titles. Filters holds the category, players, play time, complexity and year, next to the sort order. Search (on phones) and adding a game are buttons beside the title. |
| R122 | Continue Watching on computers | Chosen by Diogo out of five designs: "Ready to watch" shows wide pictures with the next episode, and "Up to date" is one row of small covers. Following only and Forgotten are in Filters, next to the sort order. Forgotten titles keep the cards with the drop button. Phones keep their cards. |
| R123 | Lists | Chosen by Diogo out of five designs, for phones and computers: one row of covers per list, Favourites first. A click on the name opens the list on its own page, where titles are added, moved and removed. |
| R124 | History | Chosen by Diogo out of five designs: on computers each day is a row, with the day on the left and its titles beside it. The dates below the week bar are gone on all sizes. |
| R125 | Calendar | Chosen by Diogo out of five designs, for phones and computers: covers fill the days of the month, stand below their day in the week (beside it on phones), and form a grid in the list. The period is the title. Filter holds the section and, in the list, how many days to look ahead. A click on a day of the month opens its releases. |
| R126 | Larger text and covers on computers | Asked for by Diogo: text is about one pixel larger on computers, with nothing below 11 px, and the covers and wide pictures on Home are bigger and grow with the window. Phones keep their sizes. |
| R131 | Library | Chosen by Diogo out of five designs, for phones and computers, and also used for My Library in each section. The four statuses are tiles with their number and the two covers changed last; a tap shows only that status, a second tap shows everything. Filters holds Following only, Unrated and Owned (on phones also the sort order), and "…" holds the table, Select and Random Pick, which floats next to Filters on phones. `GET /api/v1/library/summary?kind=` returns the numbers and covers. |

### 2026-12-31 — Reel theme

| ID | Topic | Decision |
|---|---|---|
| R111 | Reel theme | Chosen by Diogo out of six designs, to give the app its own look. Warm black and crimson, posters without a frame, wide heavy titles, squircle buttons, labels, tabs and cards (asked for by Diogo on 2027-01-01; artwork keeps 6 px corners); light and dark as before (R69, R98). **Font:** amends R64. Archivo is bundled and served by the app itself, because no system font has the wide titles; nothing is loaded from other sites. **Menu:** amends R81 and R90. From 1024 px the menu is a panel on the left that can be collapsed to icons; a row at the top was tried first, and Diogo preferred the side. Phones keep the bottom bar. **Home:** from 1024 px it opens with a carousel of up to six big titles instead of the welcome card with the date and shortcuts: two trending shows, two trending movies (neither completed nor dropped) and the two titles of Continue Watching that were watched last. Lists are not offered there, because they only take stored titles. **Width:** pages use the whole window on computers, with more titles in a row instead of empty sides. Rows that scroll sideways run to the edges of the page and don't snap. **Phones:** two posters in a row, with the quick add button as a corner of the cover in the colour of the status (chosen by Diogo out of four designs on 2027-01-01), tabs without a box, and one row of chips instead of boxes of filters; asked for by Diogo with Trakt and Showly as examples, not as a copy. **Logo:** amends R67, same shape in the new colours. **Charts:** movies red, TV amber, anime blue. |

### 2026-12-31 — App version

| ID | Topic | Decision |
|---|---|---|
| R110 | App version | The About page shows the version of the running app, starting at 1.0.0. It is `version` in `frontend/package.json`, built into the frontend, and every merge to main raises it: the last number for fixes, the middle one for new features. It is part of the merged change instead of being counted from Git, because the Docker build has no Git history. The versions in `backend/pyproject.toml` and the API schema are not used. |

### 2026-12-31 — MyAnimeList file

| ID | Topic | Decision |
|---|---|---|
| R112 | MAL file instead of the AniList file | Amends R57 and R101. The upload on the Admin page takes MyAnimeList scores and member counts, because `mal_sync` only reads the seasons since last year. AniList needs no file: `anilist_ingest` downloads the dataset without an account. Its upload stays available through the API only. |

### 2026-12-31 — Fixes after the code review

| ID | Topic | Decision |
|---|---|---|
| R106 | Fixes after the code review | **Delete All Data** also disconnects Stremio and Nuvio. Before, the sync still knew the deleted history and never brought it back, not even after connecting again. **Backups:** old files are only deleted after a successful backup. **AniList:** a first load that stopped halfway is repeated (NF-8). **Sync:** one title without an answer from Cinemeta or TMDB no longer stops everything else from being sent (SY-9). **Trakt:** of several lists with the same name, the oldest gets the imported titles. **Statistics:** an episode that IMDb lists twice counts once, with the entry that has more votes. |
| R107 | Settings through Portainer | Adds to R105 and R60. Portainer builds from GitHub, where `compose.override.yaml` doesn't exist. `compose.portainer.yaml`, added to the stack as a second file, passes on the settings typed into the stack and publishes port 8020 instead of 8000 (or `PORT`), because Portainer often uses 8000 itself. `ENV` and `DEV_AUTH_EMAIL` can't be set this way, so the server never runs without login by accident. `compose.yaml` stays free of variables. |
| R108 | `docker-compose.yml` | `compose.yaml` is now called `docker-compose.yml`, the name Portainer expects by default. Docker Compose still reads `compose.override.yaml` next to it. |
| R109 | Updates through Portainer | `compose.portainer.yaml` sets `pull_policy: build` for the four services built from this repository. Without it, **Pull and redeploy** can keep running the old version. |

### 2026-12-29 — One settings file

| ID | Topic | Decision |
|---|---|---|
| R105 | `compose.override.yaml` replaces `.env` | Amends R72 and R95. All keys and settings are in one Docker Compose file, copied from `compose.override.example.yaml`. Git ignores it, so keys never reach GitHub and `git pull` doesn't conflict. A `.env` file is no longer read. The database login is fixed in `compose.yaml`, because the database is only reachable inside Docker. |

### 2026-12-26 — Discover, owned titles, logos and covers

| ID | Topic | Decision |
|---|---|---|
| R104 | Logos, trailer and board game covers | Amends T-13 and S-9. MDBList ratings show the logo of their site instead of its name (the name is the tooltip), and trailer buttons the YouTube logo. The logos are drawn in the app from Simple Icons (CC0). RogerEbert.com has no free logo, so it gets a thumbs-up. Board game boxes have no common shape: every cover gets the same square frame, filled with a blurred copy of the picture, so nothing is cut off. |
| R103 | Owned | Adds S-18 and removes ownership from PRD §12. One field with No, Yes and Wishlist, because a title that is owned isn't on the wishlist any more. It is no status: a game can be owned and unplayed, or played and not owned. A title without an answer shows "Owned?", because a preset "No" looked like the user had chosen it. |
| R102 | Random mix in Discover | Adds D-12, amends D-6 and D-8. Discover always showed the same titles, which for Movies and TV were almost those of Trending. It now opens with a random mix; all other sort orders are still there. "Load More" on the Anime page now keeps the filters the list was made with, as Movies and TV do. |

### 2026-12-25 — Stremio and Nuvio, anime file, device theme

| ID | Topic | Decision |
|---|---|---|
| R101 | Anime catalogue from a file | Adds an upload to PRD §10. The Admin page takes the AniList dataset as CSV or ZIP, so nothing has to be downloaded from Kaggle. It uses the job `anilist_ingest`; limit 1 GB, because the dataset is over 400 MB. |
| R100 | AniBridge: TVDB shows and movies | Answers Q3, amends I-10. The sync now also stores the mappings to TVDB shows and TMDB movies. Anime movies in Trakt exports land on their AniList entry, and IMDb IDs of Stremio and Nuvio, which count episodes like TVDB, are matched correctly. |
| R99 | Stremio and Nuvio | Adds PRD §14, amends I-5 and §12. Both directions, additions only: a wrong guess can never delete a history. Sending is off until the user switches it on. No webhooks, scrobbling or add-ons: polling every 30 minutes needs no setup and no public address. |
| R98 | Theme follows the device | Amends R69. "Device" (formerly System) is the default and reacts at once when the device changes. The header button only switches between light and dark; choosing the device's own mode follows the device again. A choice made before this version is forgotten once. |

### 2026-12-25 — First use on a real computer

| ID | Topic | Decision |
|---|---|---|
| R97 | Video game filters and display | Amends S-11. IGDB calls "Action", "Horror" or "Open world" themes, not genres, so both can be filtered, included or excluded; several of them must all apply, as for Movies and TV. Platforms match any. Filters now also apply to a search, and its results can be sorted. The sort order sits next to the filters and applies at once. |
| R96 | Board games: whole file, subdomains, ranks | Amends S-8, S-9 and R85. The limit of games per year is gone: every game in the CSV is imported, except expansions. BGG's subdomains and the rank within each are read from both file layouts. A file without ranks still works: the order is then the geek rating. |
| R95 | API key test | Amends R72. "Configured" said nothing about a wrong key, and MDBList problems were invisible because its ratings are simply left out. The Admin page now tests each key and says what is wrong. `.env.example` no longer has `#` in front of the optional keys: values typed after it were ignored. The worker's log no longer contains TMDB addresses, which include the key. |

### 2026-12-24 — Anime in Trakt imports, HowLongToBeat

| ID | Topic | Decision |
|---|---|---|
| R94 | Games with the same name | Answers Q4, amends I-11. Backlog rows of HowLongToBeat have no platform, so the best known game is used if it has at least ten times as many IGDB ratings as every other game of that name. The report names each title decided this way; without such a difference it stays ambiguous. |
| R93 | HowLongToBeat with a real export | Answers Q2, amends I-11. Hours under "Main + Sides", "Co-Op" and "Multi-Player" and the "Retired Notes" are imported too, and reviews are always read as 0–100. Editions and collections are found: an edition is saved as its main game, because the app has no editions. |
| R92 | HowLongToBeat | Adds I-11 and completion times to S-11. Import by uploading the site's export file, matched with IGDB by exact title. Completion times on the game page come from IGDB users (`game_time_to_beats`), so they differ from the numbers on HowLongToBeat, which is never contacted. |
| R91 | Trakt anime | Supersedes R29 and amends AN-SEG-4, I-7; adds I-10. Trakt episodes are saved on their AniList entry through the AniBridge mapping; anything without an exact match stays in the report. Because both imports now reach the same entries, MAL and Trakt watches of one episode count once: Trakt's exact time wins, and MAL adds nothing that is already logged. Watchlist and lists hold whole shows, so the show's first entry is used. |

### 2026-12-24 — Retest of the whole app

| ID | Topic | Decision |
|---|---|---|
| R90 | Fixes after retesting all sections | **Simultaneous changes:** one user's tracking changes run one after the other (advisory lock, DATA_MODEL §6), so a double tap no longer fails with an error. **TMDB problems:** a TMDB outage answers 502 and an unknown title 404, and detail pages show that message instead of "not found". Malformed page cursors return 400 everywhere. **Undo** (Home, Continue Watching, Calendar, History) puts back the status and the follow setting. Removing the last watch of a movie, show or anime by any other way still takes it out of the library, unless it has notes. **Settings:** the form can be used once the saved settings have loaded, and a failed save keeps what was entered. **Start without internet:** new containers no longer download development tools when they start. Cards without a poster are readable in the light theme, and the side menu fits windows from 600 px height. |

### 2026-12-24 — Books, board games and video games

| ID | Topic | Decision |
|---|---|---|
| R83 | New sections | Adds PRD §13 (S-1–S-17) and milestones M10–M12; amends PRD §1, §3, §4, §10, §12. Books and board games stay basic on purpose; video games get Discover, Trending and the Calendar. |
| R84 | Books: Open Library | Chosen over Hardcover: no key and no expiring token. It allows 1 request/s (3/s when identified) and asks for batch requests instead of many single ones, so refreshes are batched and `books` is part of the backup. |
| R85 | Board games: uploaded CSV | BoardGameGeek doesn't allow scraping and its API needs an approved token, so the app never contacts it. An admin uploads a CSV. `boardgames` is part of the backup because it can't be downloaded again. Covers are links to the image in the file; a title tile is shown when it fails. |
| R86 | Video games: IGDB | Free for non-commercial use; storing data locally is allowed. Needs a Twitch developer app (`IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET`). |
| R87 | One ID field in the API | The three new kinds use `external_id` in API responses and quick add, instead of one field per provider. |
| R88 | Screens of the new sections | Where all sections are mixed, the statuses are called In Progress / Completed / Planned / Dropped. Home has a "Reading & Playing" block next to Continue Watching, which stays limited to movies, TV and anime. On phones the bottom bar shows Home and the first three visible sections; the others are under More. `GET /library` accepts several kinds. |
| R89 | Fixes after testing the new sections | Watch dates must be between 1900 and 2100: a half-typed year was saved, and year 1 broke the Stats page (all sections). Several identical requests at once (a double tap) save a book, board game or video game once. Malformed page cursors return 400 instead of 500. Covers that can't be loaded show the section's icon in every list. |

### 2026-12-24 — Cloudflare setup check

| ID | Topic | Decision |
|---|---|---|
| R82 | Updates reach phones | Pages, `sw.js` and the manifest are sent with `Cache-Control: no-cache`; files with a content hash (`_app/immutable`) are kept for a year, icons for a day. Before, an installed app could keep opening the version from before an update (NF-2). Still no offline caching. The README lists the Tunnel and Access steps. |

### 2026-12-24 — Phone and installed-app check

| ID | Topic | Decision |
|---|---|---|
| R81 | Phone and PWA polish (NF-2) | Screens narrower than 1024 px (phones in both orientations, portrait tablets) use the phone layout with the bottom bar; the side menu starts at 1024 px. The strip behind the iPhone clock stays dark in both themes, and content keeps clear of the notch in landscape. When the server can't be reached or the Cloudflare Access login has expired, a message with a **Reload** button stays until the connection is back, because an installed app has no reload button. Touch screens: buttons are at least 36 px, text fields 16 px, small print 1 px larger, rating stars in two rows of five, and menus scroll out from behind the bottom bar. Larger logo in the Android icon; no dark edge around the logo on light backgrounds. |

### 2026-12-24 — Third test round

| ID | Topic | Decision |
|---|---|---|
| R80 | Tracking fixes | "Mark All Watched" works on shows that are not in the library yet. Watching only a special adds the show to the library (T-14). Anime episodes count as aired once AniList's airing time has passed, instead of after the next daily sync. Marking a whole season skips episodes that have not aired and accepts up to 2 000 episodes. **Anime seasons:** the next-episode link on Continue Watching opens the season that holds that episode; TMDB episodes without an AniList match can't be tracked (they used to be saved on the open entry); a season made of several entries has no rating of its own, because ratings belong to one entry (T-4); an entry that TMDB does not have gets its own episode list inside its franchise. A TMDB score of 0 means "no votes yet" and is not shown or averaged. |

### 2026-12-24 — Second test round

| ID | Topic | Decision |
|---|---|---|
| R79 | Fixes and small UX wins | Season pages: marking an episode offers to mark the skipped earlier ones (T-2), and a button jumps to the next unwatched episode. Values the database can't store (invalid characters, huge numbers or dates) return 422 instead of 500. The watch-time chart keeps periods without watches. Anime pages no longer repeat franchise titles under "Other Related Entries". "Today" follows the user's clock, not UTC. History and the activity heatmap start the week on Monday, like the calendar. On phones the cast is a row that scrolls sideways and Stats is more compact. |

### 2026-12-24 — Full refactor

| ID | Topic | Decision |
|---|---|---|
| R78 | Refactor | No new features, database changes or API routes. Unused code removed, per-title queries batched (library, export, calendar, stats, IMDb Discover), large pages split into shared components. Small UI changes that came with it: the libraries inside Anime, Movies and TV have the same search and "Following only" switch as `/library`; "mark next" on Continue Watching has Undo like Home; failed list and season actions show an error; preferences saved in Settings apply on a new device from the first page, not only after opening Settings. `package-lock.json` regenerated so `npm ci` also works with npm 10 (the image build uses npm 11, which accepted the old file). |

### 2026-12-24 — Where to watch

| ID | Topic | Decision |
|---|---|---|
| R77 | Where to watch | **Removed from the app on 2027-01-01** (see R113); the endpoint stays. Adds T-17 and removes streaming availability from PRD §12. `GET /api/v1/watch-providers/{kind}/{tmdb_id}` returns the TMDB (JustWatch) offers for the country in `user_settings.preferences.watch_region` (default `CH`). Loaded separately from the detail page, so it never delays it; cached per title and country, not stored. TMDB only links to its own offers page, not directly to each service. |

### 2026-12-23 — UI and workflow audit

| ID | Topic | Decision |
|---|---|---|
| R74 | Audit fixes | Removing a title from the library also deletes its watch history, for one title (after a second click) and in bulk (as its dialog already said); ratings and lists are kept. "Unwatch all" also needs a second click. Failed actions on detail pages show an error. Detail pages have one "Back" button that returns to the previous page. History (`kind`, `q`) and the library "Unrated" switch (`unrated`) filter on the server. Calendar items carry `is_watched` and `can_mark_watched`. The home page is called "Home" in the navigation. Removed tracking and refresh code that looked up AniBridge rows under a provider name (`tmdb`) that never exists; anime air dates still come from TMDB live or from stored shows (R62). |
| R75 | Movie Completed logs a watch | Setting a movie to Completed (status menu, quick add or bulk) logs one watch dated now if it has none, so it counts in History and Stats, like TV and anime. Imports are unchanged. |
| R76 | Watching a Dropped title | Logging a watch moves a Dropped title back to Watching (or Completed when it is finished). Rating it or removing a watch does not, and the follow setting is kept. |

### 2026-12-23 — Time left & forgotten shows

| ID | Topic | Decision |
|---|---|---|
| R73 | Time left & forgotten shows | Adds T-15 and T-16. Computed on request by one query (`app/tracking/time_left.py`, `GET /api/v1/library/time-left`); no new tables. Forgotten = 60 days, fixed. Caught-up shows are not forgotten. `GET /api/v1/library?forgotten=true` filters the list. |

### 2026-12-23 — API key status on the Admin page

| ID | Topic | Decision |
|---|---|---|
| R72 | API key status | API keys stay in `.env` (not editable in the app, not stored in the database). `GET /api/v1/admin/api-keys` and the Admin page show only whether the TMDB and MDBList keys are configured. |

### 2026-12-23 — MDBList ratings on anime pages

| ID | Topic | Decision |
|---|---|---|
| R71 | MDBList ratings on anime detail pages | Amends R68. Anime detail pages (`/anime/[anilistId]`) show the MDBList ratings of the TMDB show matched via AniBridge, labelled "Whole show" because every season shares them. Returned in `show_metadata.external_ratings` of the existing TMDB comparison endpoint; same API key, cache and `show_mdblist_ratings` preference. Anime without a TMDB show match (e.g. movies) show no extra ratings. |

### 2026-12-13 — Lightweight "For You" recommendations

| ID | Topic | Decision |
|---|---|---|
| R70 | Re-scope lightweight For You recommendations | Supersedes R61 and amends PRD §3, §7, §12 and ARCHITECTURE §6, §8. Re-scoped lightweight, on-the-fly hybrid seed + taste profile recommendations per section (`GET /api/v1/anime/for-you`, `GET /api/v1/movies/for-you`, `GET /api/v1/tv/for-you`), exposed as a **"For You"** tab (`?tab=for-you`) alongside Discover, Trending, and My Library on `/anime`, `/movies`, and `/tv`. Seeds combine high-rated (`>= 7`), favourited, and completed titles; dropped and low-rated (`<= 4`) titles penalize matching genres/tags/studios; all tracked titles are excluded; anime/adult segregation and sequel-prequel rules are enforced; cards include a short `"Because you liked X"` (or `"Matches your taste: ..."`) reason; users with `< 3` rated/completed/favourited titles in a section see an empty-state prompt. Cached in-process (`for_you_recs`, `maxsize=200, ttl=900`). Keeps no dismissals table, no DB migrations, no LLMs/embeddings, and no precomputed recommendation tables. |

### 2026-12-13 — Light / Dark / System theme mode

| ID | Topic | Decision |
|---|---|---|
| R69 | Light / Dark / System theme mode | Supersedes the dark-only restriction from R64/R65. Added user-selectable **System / Light / Dark** appearance mode (`frontend/src/lib/stores/theme.ts`, header quick toggle + Settings Appearance selector), persisted client-side in browser `localStorage` (`monidio_theme`) with `prefers-color-scheme` system default and no-FOUC inline `<script>` in `app.html`. Kept frontend-only (no `user_settings.theme` DB column restored). |

### 2026-12-13 — Optional MDBList detail-page ratings

| ID | Topic | Decision |
|---|---|---|
| R68 | Optional MDBList ratings on Movie/TV detail pages | Added optional `MDBLIST_API_KEY` config in `.env` and `MdblistClient` (`app/screen/mdblist.py`) with a 24 h `mdblist_ratings` `BoundedTTLCache` (`maxsize=2000`). Enriches only Movie (`/movies/[id]`) and TV Show (`/tv/[id]`) main detail pages with non-duplicate critic/community ratings (Rotten Tomatoes, RT Audience, Metacritic, MC User, Letterboxd, Trakt, Roger Ebert), degrading gracefully to `[]` on missing key, timeout, or upstream errors. Excluded from TV season pages, Anime pages, Discover, Trending, Search, and bulk ingestion. Added per-user `show_mdblist_ratings` preference (default `true`) in `user_settings.preferences` and `/settings`. |

### 2026-11-22 — branding, mobile header & IMDb Discover filtering

| ID | Topic | Decision |
|---|---|---|
| R67 | Monidio Media branding, mobile header & IMDb Discover filtering | Replaced placeholder sparkle icons and PWA assets (`logo-mark.png`, `icon.svg`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png`, `favicon.png`) with the Monidio Media stacked-play logo. Simplified `<Header />` to display only the logo mark + `"Monidio Media"` wordmark (removing redundant section breadcrumbs) and added mobile-only auto-hide on scroll down / reveal on scroll up. Amended PRD **D-10**: `execute_imdb_discovery()` now resolves TMDB `/find` mappings server-side in bounded batches before returning a page, filtering out confirmed anime (AN-SEG-1/2/3 + AniBridge) and confirmed unmatched (`tmdb_id IS NULL`) entries (such as unmatched anime like `tt38268282`), with 30-day negative re-check and graceful fallback when TMDB `/find` transiently fails. |

### 2026-11-22 — mobile UX & online-only PWA

| ID | Topic | Decision |
|---|---|---|
| R66 | Mobile UX & online-only PWA | App is installable as an **online-only PWA** (`manifest.webmanifest`, `sw.js` network-only pass-through, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `icon.svg`, `favicon.png`, `viewport-fit=cover`, `crossorigin="use-credentials"` manifest link). No offline caching of HTML or `/api/` responses (preserving PRD NF-2, PRD §12, and Cloudflare Access JWT safety). Mobile UX enhancements: `16px` input font size below `sm` (`.glass-input` `text-base sm:text-xs`), safe-area insets on header/dock/drawer, active indicator on MobileNav `More` button + drawer scroll lock, inline mobile `SpotlightSearch` overlay, viewport-clamped `StatusPicker`/`RatingInput`/`ListPicker` popovers (`computePopoverOffset`), touch-disabled `use:tilt`, horizontal-scroll tab strips, and mobile layout cleanup across detail heroes, episode cards, sliders, filter headers, lists, history, settings, and admin. |

### 2026-10-29 — schema & architecture cleanup

| ID | Topic | Decision |
|---|---|---|---|
| R65 | Schema & contract cleanup | Forward migration `0011_schema_cleanup` drops unused columns `users.data_version`, `media.data_version`, `user_settings.theme`, and `user_settings.default_page` (superseding R5, R39, R55, and the unused-column retention note in R64), updates `ix_list_items_list_position` to `(list_id, position, media_id)`, and adds missing lookup/trigram indexes (`ix_shows_tvdb_id`, `ix_imdb_tmdb_map_tmdb_lookup`, `ix_anime_entries_title_native_trgm`, `ix_imdb_titles_original_title_trgm`) for zero ORM/Alembic drift. `backup.sh` excludes transient `jobs` rows (`--exclude-table-data=jobs`); `app` explicitly runs `--workers 1`; `X-Dev-Auth-Email` is documented alongside `DEV_AUTH_EMAIL` for non-production auth bypass; Unified Discover retains `TMDB_TO_IMDB_GENRE_MAP` (removing `TMDB↔IMDb genre mapping` from PRD §12). Superseded routes `GET /api/v1/imdb/{section}/discover`, `POST /api/v1/imdb/{tconst}/library`, and `POST/DELETE /api/v1/favourites` are retired (while keeping `GET /api/v1/imdb/posters`). |

### 2026-10-22 — UI revamp

| ID | Topic | Decision |
|---|---|---|
| R64 | Spatial glass UI revamp | Frontend restyled per `docs/UI_REVAMP_SPEC.md` (4 phases, frontend only, no API changes). App is **dark-only**: Settings theme picker removed and `user_settings.theme` no longer applied by the frontend (column subsequently dropped in R65). **System fonts only** (no web-font downloads or bundled fonts). Tilt effect respects `prefers-reduced-motion`; rating popover is keyboard operable |

### 2026-10-12 — code-review decisions pass

The 29 code-review decisions were checked against R1–R48. Items 1–29 match R1–R29; where a
later decision refined one, the later decision stays. Only these changes were made:

| # | Topic | Decision |
|---|---|---|
| R49 | MAL job name | `mal_refresh` renamed to **`mal_sync`** (official MAL API v2, `MAL_CLIENT_ID`; stores only mal_id, score, members, URL). Amends R28 |
| R50 | lxml | lxml **kept only for the MAL XML user import** (`resolve_entities=False`, `no_network=True`). BeautifulSoup and the scraper stay removed. Amends R28 |
| R51 | User delete dialog | Admin delete confirmation warns that deletion is permanent; a deleted user still allowed by Access returns as a fresh empty user. Amends R10 |
| R52 | PRD §12 wording | Stays "scheduled **bulk** ingestion jobs (AniList dataset, MAL, IMDb)". `tmdb_refresh_library` and `anilist_airing` stay scheduled daily |
| R53 | `anilist_airing` | Stays required in M7: daily at 04:30 plus an admin button ("optional" = small extra job, not a feature flag) |
| R54 | Live lists | R43 (server-side page assembly) stays and supersedes R11's lazy fill-in of visible cards |
| R55 | `data_version` scope | R39 stays: lists don't bump it |
| R56 | Repo layout | Rule files moved from `rules/` to `.agents/rules/`; `docs/AGENTS.md` merged into the root `AGENTS.md` (Git section) and deleted |
| R57 | MAL data scraper | `mal_sync` uses `httpx` + `beautifulsoup4` on MAL's seasonal HTML pages (`https://myanimelist.net/anime/season/{year}/{season}`) with 2–4s polite jitter, exponential backoff on 403/429/5xx, and 5-strike abort. Initial historical stats seeded via `backend/scripts/seed_mal_csv.py`. Supersedes R28, R49, and R50 |
| R58 | AniList sync architecture | Switch `anilist_ingest` to one-time Kaggle baseline seed + daily incremental AniList GraphQL sync. Drop `anilist_airing` and `anime_airing_state`; write directly to `anime_entries`. Schedule `anilist_ingest` daily at 04:30. Drop trending fallback season logic. Supersedes R45, R52, R53 |
| R59 | AniBridge mappings | Daily bulk sync (04:45) of AniBridge mappings.json into anibridge_dataset_meta and anibridge_mappings; in-place season comparison navigation on anime detail; whole-show comparison scope; admin manual trigger |
| R60 | Docker Compose Port Mapping | App service publishes port `8000:8000` on host to allow direct local access and testing. Amends NF-4 compose port restriction |
| R61 | De-scope M6 Recommendations | Entire M6 recommendations feature (personal and starter recommendations, `for-you` endpoints, seed extraction, scoring algorithms, dismissals endpoints, and UI recommendations tabs and preference panels) de-scoped and removed per user decision. M6 marked as dropped/out of scope. |
| R62 | Calendar views & TMDB anime dates | Calendar supports Month, Week (vertical list layout), and List (release-days only with posters) views without a timezone badge in the header. Anime calendar items use TMDB episode air dates via AniBridge mappings (`anibridge_mappings`) instead of AniList weekly estimates. Amends C-3, C-4 |
| R63 | More Like This & Actor detail page | Movie, TV, and Anime detail pages include a "More Like This" section (TMDB `recommendations`/`similar` for Movies/TV filtered by anime/adult/talk-show rules; `anime_recommendations` + genre fallback for Anime). New `/actors/[id]` (`GET /api/v1/actors/{person_id}`) displays TMDB person biography, photo, metadata, and starred Movies/TV with client-side "Load More" pagination. |

### 2026-10-12 — second review (real bugs)

| # | Topic | Decision |
|---|---|---|
| R42 | Backup status | `backup` records every attempt in `backup_runs` via psql; admin reads the table; warning if last success > 36 h or last attempt failed; `pg_restore --list` check; restore smoke test in M0 |
| R43 | Anime on live lists | Server-side page assembly: full pages of 20, `tmdb_external` resolved before returning, cursor on last consumed upstream item, max 5 upstream pages / 3 s per request. Client-side removal dropped |
| R44 | For You cold start + seeds | Superseded by R61 (recommendations de-scoped) |
| R45 | Airing data ownership | New `anime_airing_state` table written only by `anilist_airing`; `anime_entries` only by `anilist_ingest`; `anime_view` prefers airing state. Replaces the "newer than dataset row" rule and `airing_refreshed_at` |
| R46 | Concurrent imports | `pg_advisory_xact_lock(hashtext('import'), user_id)` around reconciliation |
| R47 | Migrations | One-shot `migrate` service; app/worker/backup depend on it completing; app and worker check the revision at startup and never migrate |
| R48 | Enqueue race | Partial unique index on `jobs(type)` for queued/running (except `import_file`); `INSERT … ON CONFLICT DO NOTHING`; admin → 409 |

### 2026-10-12 — second review (cheap improvements)

| # | Topic | Decision |
|---|---|---|
| R32 | Job lanes | `bulk` lane concurrency 1 (AniList, MAL, IMDb); `other` lane concurrency 2 (TMDB refresh, AniList airing, imports). Lane derived from job type |
| R33 | Job leases | `jobs.lease_token` (new UUID per claim); heartbeat and finish require it; 0 rows updated → runner stops and rolls back. Heartbeat runs separately; CPU parsing in `asyncio.to_thread`. Handlers safe to run twice |
| R34 | In-memory caches | `cachetools.TTLCache` with fixed `maxsize` per cache (ARCHITECTURE §6); stats on admin page |
| R35 | For You deadline | Superseded by R61 (recommendations de-scoped) |
| R36 | IMDb → TMDB mapping | Only results matching the IMDb section's kind; first of that kind; "no match" re-checked after 30 days |
| R37 | Adult content | TMDB always `include_adult=false`; IMDb Discover + anime follow `show_adult`; imports ignore it; already tracked titles always visible |
| R38 | Indexes | Tracking and anime-discover indexes added to DATA_MODEL (starting set, confirm with `EXPLAIN ANALYZE`) |
| R39 | `data_version` scope | Bumped by library, watch event, and rating writes; **not** by lists (amended by R61) |
| R40 | Uploads | 50 MB; 500 MB / 1 000 files decompressed; unsafe paths rejected; random stored names; deleted on job end; 24 h sweep |
| R41 | Failure tests | Spread across M0–M9 in ROADMAP (new column) instead of only M9 |

### 2026-10-12 — architecture review

| # | Topic | Decision |
|---|---|---|
| R1 | catalog ↔ screen boundary | `catalog` creates identity rows only; `screen.service.ensure_stored()` stores TMDB details |
| R2 | AniList media rows | `ingestion` may import `catalog.service`; `bulk_upsert_anime()` returns media_ids |
| R3 | What stores TMDB titles | Library, list, rating, watch history (amended by R61) |
| R4 | APScheduler | Runs in worker, only enqueues jobs. PRD §12 now excludes scheduled *bulk* ingestion only |
| R5 | Cross-process cache invalidation | `users.data_version` bumped on user-data writes (scope narrowed by R39) |
| R6 | Undated rewatches | `watch_events.play_index` in the unique key |
| R7 | Same play from several sources | De-duplicated at import time: skip if same position within ±1 h (any source). No stats dedupe |
| R8 | Events without library entry | First event/rating auto-creates library entry (movies Completed, else Watching) |
| R9 | Ambiguous MAL id | Skipped and reported as "ambiguous" |
| R10 | User deletion | ON DELETE CASCADE; re-login recreates an empty user if Access still allows it. Delete dialog warns it is permanent (R51) |
| R11 | TMDB imdb_id / anime keyword on live lists | `tmdb_external` cache; AN-SEG-2 immediately, keyword + IMDb rating lazily for visible cards. **Superseded by R43** (server-side page assembly, R54) |
| R12 | TMDB refresh | No `/changes`. Followed/airing daily, other stored titles weekly; `append_to_response` |
| R13 | Unrated seeds | Superseded by R61 (recommendations de-scoped) |
| R14 | Scoring formula | Superseded by R61 (recommendations de-scoped) |
| R15 | `min_score` (Movies/TV) | Superseded by R61 (recommendations de-scoped) |
| R16 | Genres in preferences | Superseded by R61 (recommendations de-scoped) |
| R17 | Prequel rule | Superseded by R61 (recommendations de-scoped) |
| R18 | IMDb reload | Load into `*_new`, build indexes, rename swap (replaces DELETE + COPY) |
| R19 | Weighted rating | Precomputed `wr` column during `imdb_refresh`, indexed per section |
| R20 | Pagination | Keyset on `(sort_value, tconst)` |
| R21 | Stuck jobs | `heartbeat_at`; requeue after 10 min silence; failed after 3 attempts |
| R22 | Postgres / kagglehub | `maintenance_work_mem=256MB`; `KAGGLEHUB_CACHE` on `downloads`, cleaned after run |
| R23 | CF_Authorization cookie | Not accepted; header only |
| R24 | Admins | `ADMIN_EMAILS` env var; "first user = admin" removed |
| R25 | User identity | Identified by email; JWT `sub` stored (`users.cf_sub`) |
| R26 | Backups | `backup` sidecar, nightly pg_dump (catalog tables schema-only), 14 days. NF-1 raised to ~2.6 GB |
| R27 | Anime airing data | `anilist_ingest` stays primary; `anilist_airing` GraphQL job for followed airing entries, delivered in M7 |
| R28 | MAL data | MAL API v2 only (job renamed `mal_sync`, R49); scraper dropped, BeautifulSoup4 removed; lxml kept only for MAL XML import (R50) |
| R29 | Trakt anime | Still skipped; prominent warning + count in report. **Superseded by R91** |
| R30 | Docs | Rewritten as proper multi-line markdown; memory checks moved into M1/M2 |
| R31 | Small fixes | Logout URL includes team domain; MAL date-only → 12:00 user tz; XML parsed without entity resolution |

### Earlier decisions

| Topic | Decision |
|---|---|
| Auth | Cloudflare Access is the only authentication |
| Media identity | One media table; all user data references media_id; positions as (season, episode) |
| Anime storage | AniList and MAL written directly to Postgres by worker jobs; no SQLite |
| AniList loader | Rebuilt in the app; full batch upsert every run (no hashing, staging or version check) |
| IMDb Discover | Source switch in Discover tab; title.basics (6 types, ≥ 100 votes); year only; posters via TMDB /find (cached map); some anime accepted; add via TMDB mapping; weighted-rating sort |
| IMDb | title.ratings + title.basics + title.episode, ≥ 100 votes, on demand, episode ratings |
| Recommendations | De-scoped and dropped (R61) |
| Preferences | One JSON object in user_settings |
| Bulk data jobs | AniList dataset, MAL, IMDb on demand from Admin |
| AniList list import | Not supported; Trakt and MAL only |
| MAL list On-Hold | Imported as Watching |
| Voice actors | Not stored |
| Not interested | Dropped with recommendations (R61) |
| Earlier simplifications | CF Access auth, per-entry anime tracking, single notes field, Favourites as built-in list + no tags, store only library TMDB titles |
| Kept | "Most recent change wins", full stats, TV season ratings, full Trakt import, override admin screen, APScheduler |
| Kaggle credentials | `calebmwelsh/anilist-anime-dataset` is a public Kaggle dataset requiring zero credentials or account setup; `KAGGLE_USERNAME` and `KAGGLE_KEY` are optional. |
