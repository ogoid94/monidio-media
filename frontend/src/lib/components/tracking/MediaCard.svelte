<script lang="ts">
  import { formatShortDate, formatYear, todayIso } from '$lib/utils/dates';
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import {
    KINDS,
    LIBRARY_STATUS_ICON,
    LIBRARY_STATUS_TEXT,
    OWNERSHIP_LABELS,
    formatLibraryStatus,
    hasEpisodes,
    isTitleKind,
    mediaHref,
    statusOptions,
    tmdbImageUrl,
    type LibraryStatus,
    type MediaKind,
    type Ownership
  } from '$lib/utils/media';
  import { quickAdd } from '$lib/utils/quickAdd';
  import { epCode } from '$lib/utils/episodes';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import BoxCover from './BoxCover.svelte';
  import Cover from './Cover.svelte';

  export let mediaId: string | null = null;
  export let kind: MediaKind;
  export let title: string;
  /** Author of a book, developer of a video game, players and play time of a board game. */
  export let subtitle: string | null = null;
  /** Genres or subdomains, shown after the year. */
  export let tags: string[] = [];
  /** One more line: platforms of a video game, ranks of a board game. */
  export let details: string | null = null;
  export let releaseYear: number | null = null;
  export let posterPath: string | null = null;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  /** ID of a book, board game or video game. */
  export let externalId: string | null = null;
  export let tconst: string | null = null;
  export let status: string | null = null;
  export let rating: number | null = null;
  export let tmdbRating: number | null = null;
  export let imdbRating: number | null = null;
  export let malScore: number | null = null;
  export let anilistScore: number | null = null;
  /** BGG or IGDB rating on a 0-10 scale. */
  export let score: number | null = null;
  export let isAdult = false;
  export let episodesWatched = 0;
  export let totalEpisodes: number | null = null;
  export let nextEpisode: { season_number?: number | null; episode_number: number } | null = null;
  export let airingStatus: string | null = null;
  /** Plays or hours played, shown instead of episodes. */
  export let progressText: string | null = null;
  export let reason: string | null = null;
  /** Books, board games and video games of the user's library. */
  export let ownership: Ownership = 'none';
  /** A square picture, for lists that only have board games. */
  export let square = false;

  /** Optional full release date (YYYY-MM-DD) for precise same-year unreleased detection. */
  export let releaseDate: string | null = null;
  /** Explicit server-provided flag; when null the card derives it from the other props. */
  export let isUnreleasedOverride: boolean | null = null;

  export let selectable = false;
  export let selected = false;
  export let enableQuickAdd = true;

  const dispatch = createEventDispatcher<{
    toggleSelect: void;
    statusUpdated: { status: string; mediaId: string };
  }>();

  const today = todayIso();
  const currentYear = new Date().getFullYear();

  let quickMenuOpen = false;
  let savingQuick = false;

  $: isUnreleased =
    isUnreleasedOverride != null
      ? isUnreleasedOverride
      : // Books and board games can be tracked before their release year
        kind !== 'book' &&
        kind !== 'boardgame' &&
        (airingStatus === 'NOT_YET_RELEASED' ||
          airingStatus === 'NOT_YET_AIRED' ||
          airingStatus === 'not_yet_released' ||
          (releaseDate != null && releaseDate !== '' && releaseDate > today) ||
          (releaseDate == null && releaseYear != null && releaseYear > currentYear));

  $: released =
    kind === 'game' && isUnreleased && releaseDate
      ? formatShortDate(releaseDate)
      : releaseYear == null && isTitleKind(kind) && kind !== 'game'
        ? 'Year unknown'
        : formatYear(releaseYear);

  $: href = mediaHref({
    kind,
    tmdb_id: tmdbId,
    anilist_id: anilistId,
    external_id: externalId,
    tconst
  });
  $: posterUrl = tmdbImageUrl(posterPath, 'w500');
  /** A smaller picture for small cards, when TMDB has one. */
  $: posterSet = posterUrl?.includes('/t/p/w500/')
    ? `${posterUrl.replace('/w500/', '/w342/')} 342w, ${posterUrl} 500w`
    : undefined;
  // Covers of board games are links to another site and can stop working
  let posterFailed = false;
  $: if (posterUrl) posterFailed = false;
  $: canQuickAdd =
    enableQuickAdd &&
    !selectable &&
    (mediaId != null ||
      (isTitleKind(kind)
        ? externalId != null
        : kind === 'anime'
          ? anilistId != null && anilistId > 0
          : tmdbId != null && tmdbId > 0));

  $: quickStatuses = statusOptions(kind).filter((s) => !isUnreleased || s.id === 'plan_to_watch');
  $: hasProgressBar = hasEpisodes(kind) && Boolean(totalEpisodes) && episodesWatched > 0;
  $: progressPercent =
    hasProgressBar && totalEpisodes
      ? Math.min(100, Math.round((episodesWatched / totalEpisodes) * 100))
      : 0;
  $: progressBarColor =
    status === 'completed' || progressPercent === 100
      ? 'bg-emerald-400'
      : status === 'dropped'
        ? 'bg-slate-400'
        : 'bg-accent-400';

  // One short line below the title. The corner of the cover already shows the status
  $: state =
    nextEpisode && status === 'watching'
      ? epCode(nextEpisode.season_number, nextEpisode.episode_number)
      : ownership !== 'none'
        ? OWNERSHIP_LABELS[ownership]
        : '';
  $: scoreText =
    rating != null
      ? `★ ${rating}`
      : kind === 'anime'
        ? anilistScore != null
          ? `★ ${anilistScore}%`
          : malScore != null
            ? `★ ${malScore.toFixed(1)}`
            : ''
        : (imdbRating ?? tmdbRating ?? score) != null
          ? `★ ${(imdbRating ?? tmdbRating ?? score ?? 0).toFixed(1)}`
          : '';

  $: facts = [released, isUnreleased ? 'Soon' : scoreText]
    .filter(Boolean)
    .join(' · ');

  function handleCardClick(e: MouseEvent) {
    if (selectable) {
      e.preventDefault();
      dispatch('toggleSelect');
    }
  }

  /** While titles are selected, a card is a checkbox. */
  function handleCardKeydown(e: KeyboardEvent) {
    if (!selectable || (e.key !== ' ' && e.key !== 'Enter')) return;
    e.preventDefault();
    dispatch('toggleSelect');
  }

  async function applyQuickStatus(newStatus: LibraryStatus) {
    if (savingQuick) return;
    savingQuick = true;
    const saved = await quickAdd(
      { kind, title, mediaId, externalId, tmdbId, anilistId },
      newStatus
    );
    savingQuick = false;
    if (!saved) return;
    ({ status, mediaId } = saved);
    quickMenuOpen = false;
    dispatch('statusUpdated', saved);
  }
</script>

<div
  class="relative flex flex-col flex-1 group transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] {quickMenuOpen
    ? 'z-30'
    : 'hover:z-10'}"
>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <a
    href={selectable ? undefined : href}
    role={selectable ? 'checkbox' : undefined}
    aria-checked={selectable ? selected : undefined}
    aria-label={selectable ? title : undefined}
    tabindex={selectable ? 0 : undefined}
    target={!selectable && href.startsWith('http') ? '_blank' : undefined}
    rel={!selectable && href.startsWith('http') ? 'noopener noreferrer' : undefined}
    on:click={handleCardClick}
    on:keydown={handleCardKeydown}
    class="{selectable ? 'cursor-pointer' : ''} flex flex-col flex-1 rounded-[6px] {selected
      ? 'ring-2 ring-accent-400 ring-offset-4 ring-offset-[var(--canvas-bg)]'
      : ''}"
    data-media-id={mediaId ?? undefined}
  >
    <div class="{square ? 'aspect-square' : 'aspect-[2/3]'} relative overflow-hidden rounded-[6px] bg-[#181213] {status ===
      'dropped'
        ? 'grayscale opacity-50'
        : ''}">
      {#if posterUrl && !posterFailed && kind === 'boardgame'}
        <BoxCover
          url={posterUrl}
          alt={title}
          on:error={() => (posterFailed = true)}
          imageClass="transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
        />
      {:else if posterUrl && !posterFailed}
        <img
          src={posterUrl}
          srcset={posterSet}
          sizes="(max-width: 639px) 46vw, (max-width: 1023px) 31vw, 290px"
          alt={title}
          loading="lazy"
          decoding="async"
          referrerpolicy="no-referrer"
          on:error={() => (posterFailed = true)}
          class="w-full h-full object-cover transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
        />
      {:else}
        <div
          class="cover-empty w-full h-full flex flex-col items-center justify-center p-4 text-center gap-2"
        >
          <div
            class="w-11 h-11 squircle bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400"
          >
            <Icon name={KINDS[kind].icon} className="w-5 h-5" />
          </div>
          <span class="text-[11px] font-medium text-slate-400 line-clamp-2 px-1">{title}</span>
          <span class="text-[10px] text-slate-500">
            {isTitleKind(kind) ? 'No Cover' : 'No Poster'}
          </span>
        </div>
      {/if}

      <!-- Adult Badge (Bottom Right on poster) -->
      {#if isAdult}
        <span
          data-on-dark
          class="absolute right-2 {hasProgressBar
            ? 'bottom-2.5'
            : 'bottom-2'} h-6 px-2 squircle-sm bg-rose-600/90 border border-white/20 inline-flex items-center text-[10px] font-bold text-white leading-none"
        >
          18+
        </span>
      {/if}

      <!-- Selection Indicator -->
      {#if selectable}
        <span
          data-on-dark
          class="absolute top-2 right-2 w-6 h-6 squircle border flex items-center justify-center text-xs leading-none font-bold transition-colors {selected
            ? 'bg-accent-500 border-accent-300 text-white'
            : 'bg-[#120e0f]/80 border-white/30 text-transparent'}"
        >
          ✓
        </span>
      {/if}

      <!-- In-card Edge-to-Edge 3px Progress Bar (Bottom of poster image) -->
      {#if hasProgressBar && totalEpisodes}
        <div class="absolute bottom-0 left-0 right-0 h-[3px] bg-black/55">
          <div
            class="{progressBarColor} h-full transition-all duration-300 ease-out"
            style="width: {progressPercent}%;"
          ></div>
        </div>
      {/if}
    </div>

    <div class="pt-2 md:pt-2.5 flex-1 flex flex-col gap-1">
      <div>
        <h3 class="text-[13px] md:text-sm font-bold text-slate-100 line-clamp-2 group-hover:text-accent-300 transition-colors leading-snug">
          {title}
        </h3>
        {#if subtitle}
          <p class="text-[11px] text-slate-300 mt-0.5 truncate max-md:line-clamp-2 max-md:whitespace-normal" title={subtitle}>
            <!-- A word joiner keeps "60–120 min" on one line -->
            {subtitle.replaceAll('–', '–\u2060')}
          </p>
        {/if}
        {#if reason}
          <p
            class="max-md:hidden text-[10px] leading-snug text-accent-300/90 mt-1 truncate"
            title={reason}
          >
            {reason}
          </p>
        {/if}
      </div>

      <!-- One line: the next episode or ownership first, the rest in the tooltip. At the bottom, so
           that it stands at the same height on all cards of a row -->
      <p
        class="mt-auto text-[11px] md:text-xs leading-[1.3] text-slate-400 truncate"
        title={[...tags, details, progressText].filter(Boolean).join(' · ') || undefined}
      >
        {#if state}<span class="font-semibold text-slate-200">{state}</span>{facts && ' · '}{/if}{facts}
      </p>
    </div>
  </a>

  {#if canQuickAdd}
    <!-- The button fills the top corner of the cover, in the colour of the status -->
    <div class="absolute z-20 top-0 right-0">
      <button
        type="button"
        data-on-dark
        data-status={status}
        disabled={savingQuick}
        on:click={() => (quickMenuOpen = !quickMenuOpen)}
        aria-label={status
          ? `Change status for ${title}: ${formatLibraryStatus(status, kind)}`
          : `Quick add ${title}`}
        title={status ? 'Change library status' : 'Quick add to library'}
        aria-haspopup="menu"
        aria-expanded={quickMenuOpen}
        class="quick-add {quickMenuOpen ? '!opacity-100' : ''}"
      >
        {#if savingQuick}
          <Icon name="loader" className="w-[18px] h-[18px] animate-spin" />
        {:else}
          <Icon name={status ? (LIBRARY_STATUS_ICON[status] ?? 'check') : 'plus'} className="w-[18px] h-[18px]" />
        {/if}
      </button>

      {#if quickMenuOpen}
        <Sheet {title} role="menu" width={160} align="right" on:close={() => (quickMenuOpen = false)}>
          <div slot="header" class="flex items-center gap-3 min-w-0">
            <Cover path={posterPath} {kind} className="w-11 h-16 rounded-[6px] shrink-0" />
            <div class="min-w-0">
              <p class="text-base font-bold text-white line-clamp-2 leading-snug">{title}</p>
              <p class="text-xs text-slate-400 mt-0.5">{released}</p>
            </div>
          </div>
          {#each quickStatuses as opt (opt.id)}
            <button
              type="button"
              role="menuitemradio"
              aria-checked={status === opt.id}
              disabled={savingQuick}
              on:click={() => applyQuickStatus(opt.id)}
              class="menu-item {status === opt.id
                ? 'bg-accent-500/20 border-accent-400/30 text-white font-semibold'
                : 'border-transparent text-slate-200 hover:bg-white/[0.06]'}"
            >
              <span class="flex items-center gap-2.5">
                <Icon
                  name={LIBRARY_STATUS_ICON[opt.id]}
                  className="w-[18px] h-[18px] md:w-4 md:h-4 shrink-0 {LIBRARY_STATUS_TEXT[opt.id]}"
                />
                {opt.label}
              </span>
              {#if status === opt.id}
                <Icon name="check" className="w-3.5 h-3.5 text-accent-300" />
              {/if}
            </button>
          {/each}
        </Sheet>
      {/if}
    </div>
  {:else if status && !selectable}
    <span
      data-on-dark
      data-status={status}
      title={formatLibraryStatus(status, kind)}
      class="quick-add !absolute z-20 top-0 right-0 pointer-events-none"
    >
      <Icon name={LIBRARY_STATUS_ICON[status] ?? 'check'} className="w-[18px] h-[18px]" />
      <span class="sr-only">{formatLibraryStatus(status, kind)}</span>
    </span>
  {/if}
</div>
