<script lang="ts">
  import { formatCompact, formatShortDate, formatYear, todayIso } from '$lib/utils/dates';
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import {
    KINDS,
    LIBRARY_STATUS_DOT,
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
  import { isPhone } from '$lib/utils/overlay';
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
  export let votes: number | null = null;
  export let isAdult = false;
  export let rank: number | null = null;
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

  const SCORE_SOURCE: Partial<Record<MediaKind, string>> = { boardgame: 'BGG', game: 'IGDB' };
  /** For the narrow cards on phones. */
  const SHORT_STATUS: Record<string, string> = { completed: 'Done', plan_to_watch: 'Planned' };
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

  // Phones have room for one short line: where you are, or else the score
  $: phoneState = !status
    ? OWNERSHIP_LABELS[ownership]
    : nextEpisode && status === 'watching'
      ? epCode(nextEpisode.season_number, nextEpisode.episode_number)
      : (SHORT_STATUS[status] ?? formatLibraryStatus(status, kind));
  $: phoneScore =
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

  function handleCardClick(e: MouseEvent) {
    if (selectable) {
      e.preventDefault();
      dispatch('toggleSelect');
    }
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
  <a
    {href}
    target={!selectable && href.startsWith('http') ? '_blank' : undefined}
    rel={!selectable && href.startsWith('http') ? 'noopener noreferrer' : undefined}
    on:click={handleCardClick}
    class="flex flex-col flex-1 rounded-[6px] {selected
      ? 'ring-2 ring-accent-400 ring-offset-4 ring-offset-[var(--canvas-bg)]'
      : ''}"
    data-media-id={mediaId ?? undefined}
  >
    <div class="{square ? 'aspect-square' : 'aspect-[2/3]'} relative overflow-hidden rounded-[6px] bg-[#181213]">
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
          sizes="(max-width: 1023px) 31vw, 240px"
          alt={title}
          loading="lazy"
          decoding="async"
          referrerpolicy="no-referrer"
          on:error={() => (posterFailed = true)}
          class="w-full h-full object-cover transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
        />
      {:else}
        <div
          data-on-dark
          class="w-full h-full flex flex-col items-center justify-center p-4 text-center bg-gradient-to-br from-[#33191e] via-[#241b1d] to-[#181213] gap-2"
        >
          <div
            class="w-11 h-11 rounded-[6px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400"
          >
            <Icon name={KINDS[kind].icon} className="w-5 h-5" />
          </div>
          <span class="text-[11px] font-medium text-slate-400 line-clamp-2 px-1">{title}</span>
          <span class="text-[10px] text-slate-500">
            {isTitleKind(kind) ? 'No Cover' : 'No Poster'}
          </span>
        </div>
      {/if}

      <!-- Status (on phones below the cover, so that nothing hides the artwork) -->
      {#if status}
        <span
          data-on-dark
          title={formatLibraryStatus(status, kind)}
          class="absolute top-2 left-2 h-6 px-2.5 rounded-[4px] hidden md:inline-flex items-center gap-1.5 text-[10px] leading-none font-semibold text-slate-100 bg-[#120e0f]/85 border border-white/15"
        >
          <span class="w-1.5 h-1.5 rounded-full shrink-0 {LIBRARY_STATUS_DOT[status] ?? 'bg-slate-400'}"></span>
          <span>{formatLibraryStatus(status, kind)}</span>
        </span>
      {/if}

      <!-- Rank Badge (Bottom Left on poster, lifted slightly above 3px progress bar when present) -->
      {#if rank != null}
        <span
          data-on-dark
          class="absolute left-2 {hasProgressBar
            ? 'bottom-2.5'
            : 'bottom-2'} h-6 px-2 rounded-[4px] bg-[#120e0f]/85 border border-white/15 hidden md:inline-flex items-center text-[10px] font-bold text-slate-100 leading-none"
        >
          #{rank}
        </span>
      {/if}

      <!-- Owned or on the wishlist (Bottom Left, where ranked lists show the rank) -->
      {#if ownership !== 'none' && rank == null}
        <span
          data-on-dark
          class="absolute left-2 bottom-2 h-6 px-2.5 rounded-[4px] border hidden md:inline-flex items-center text-[10px] font-semibold leading-none {ownership ===
          'owned'
            ? 'bg-emerald-950/90 border-emerald-400/40 text-emerald-200'
            : 'bg-amber-950/90 border-amber-400/40 text-amber-200'}"
        >
          {OWNERSHIP_LABELS[ownership]}
        </span>
      {/if}

      <!-- Adult Badge (Bottom Right on poster) -->
      {#if isAdult}
        <span
          data-on-dark
          class="absolute right-2 {hasProgressBar
            ? 'bottom-2.5'
            : 'bottom-2'} h-6 px-2 rounded-[4px] bg-rose-600/90 border border-white/20 inline-flex items-center text-[10px] font-bold text-white leading-none"
        >
          18+
        </span>
      {/if}

      <!-- Selection Indicator -->
      {#if selectable}
        <span
          data-on-dark
          class="absolute top-2 right-2 w-6 h-6 rounded-full border flex items-center justify-center text-xs leading-none font-bold transition-colors {selected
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

    <div class="pt-2 md:pt-2.5 flex-1 flex flex-col justify-between gap-1 md:gap-1.5">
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
        <p class="max-md:hidden text-[11px] text-slate-400 mt-0.5 truncate" title={tags.join(', ') || undefined}>
          {released}{tags.length > 0 ? ` · ${tags.slice(0, 2).join(', ')}` : ''}
        </p>
        {#if details}
          <p class="max-md:hidden text-[11px] text-slate-400 mt-0.5 truncate" title={details}>{details}</p>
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

      <!-- Phones: two short lines beside the button -->
      <div
        class="md:hidden text-[11px] leading-[1.3] text-slate-400 {canQuickAdd
          ? 'pr-9 min-h-9'
          : ''} flex flex-col justify-center"
      >
        <span class="truncate">
          {#if rank != null}<span class="font-bold text-slate-200">#{rank}{' '}</span>{/if}{released}
        </span>
        {#if status || ownership !== 'none'}
          <span class="flex items-center gap-1 font-semibold text-slate-200 min-w-0">
            {#if status}
              <span class="w-1.5 h-1.5 rounded-full shrink-0 {LIBRARY_STATUS_DOT[status] ?? 'bg-slate-400'}"></span>
            {/if}
            <span class="truncate">{phoneState}</span>
          </span>
        {:else if isUnreleased}
          <span class="truncate">Soon</span>
        {:else if phoneScore}
          <span class="truncate font-semibold text-slate-200">{phoneScore}</span>
        {/if}
      </div>

      <div class="hidden md:flex items-center justify-between text-[11px] text-slate-300">
        {#if isUnreleased}
          <span class="text-slate-500 text-[10px] font-medium">Unreleased</span>
        {:else if rating != null}
          <span class="text-amber-400 font-semibold flex items-center gap-1">
            <span>★</span> {rating} <span class="text-[10px] text-slate-500">/ 10</span>
          </span>
        {:else if kind === 'anime'}
          <div class="flex items-center gap-1.5 sm:gap-2 flex-wrap">
            {#if anilistScore != null}
              <span class="flex items-center gap-1.5 text-sky-300 font-semibold text-[11px]" title="AniList Score">
                <Icon name="anilist" className="w-5 h-5 shrink-0" />
                <span>{anilistScore}%</span>
              </span>
            {/if}
            {#if malScore != null}
              <span class="flex items-center gap-1.5 text-slate-200 font-semibold text-[11px]" title="MyAnimeList Score">
                <Icon name="mal" className="w-5 h-5 shrink-0" />
                <span>{malScore.toFixed(2)}</span>
              </span>
            {/if}
            {#if anilistScore == null && malScore == null}
              <span class="text-slate-500 text-[10px] font-medium">Unrated</span>
            {/if}
          </div>
        {:else if tmdbRating != null || imdbRating != null}
          <div class="flex items-center justify-start gap-1.5 sm:gap-2.5 flex-wrap">
            {#if tmdbRating != null}
              <span class="flex items-center gap-1.5 text-cyan-300 font-semibold text-[11px]" title="TMDB Rating">
                <Icon name="tmdb" className="w-5 h-3.5 shrink-0" />
                <span>{tmdbRating.toFixed(1)}</span>
              </span>
            {/if}
            {#if imdbRating != null}
              <span class="flex items-center gap-1.5 text-amber-400 font-semibold text-[11px]" title="IMDb Rating">
                <Icon name="imdb" className="w-7 h-3.5 shrink-0" />
                <span>{imdbRating.toFixed(1)}</span>
              </span>
            {/if}
          </div>
        {:else if score != null}
          <span class="text-cyan-300 font-semibold" title="{SCORE_SOURCE[kind]} rating">
            <span class="text-[10px] text-slate-400 font-medium">{SCORE_SOURCE[kind]}</span>
            {score.toFixed(1)}
          </span>
        {:else}
          <span class="text-slate-500 text-[10px] font-medium">Unrated</span>
        {/if}

        {#if votes && rating == null && !isUnreleased}
          <span
            class="text-slate-400 text-[10px] font-medium"
            title="{votes.toLocaleString('en-US')} votes">{formatCompact(votes)} votes</span
          >
        {/if}
        {#if progressText}
          <span class="text-slate-400 text-[10px] font-medium">{progressText}</span>
        {:else if nextEpisode && status !== 'dropped'}
          <span class="text-accent-300 text-[10px] font-semibold">
            Next: {epCode(nextEpisode.season_number, nextEpisode.episode_number)}
          </span>
        {:else if hasEpisodes(kind) && status === 'watching' && episodesWatched > 0}
          <span class="text-slate-400 text-[10px] font-medium">Up to date</span>
        {:else if hasEpisodes(kind) && (episodesWatched > 0 || totalEpisodes != null)}
          <span class="text-slate-400 text-[10px] font-medium">
            {#if totalEpisodes != null && totalEpisodes > 0}
              {totalEpisodes} eps
            {:else}
              {episodesWatched} eps
            {/if}
          </span>
        {/if}
      </div>
    </div>
  </a>

  {#if canQuickAdd}
    <!-- On phones the button stands below the artwork, in the corner of the card -->
    <div class="absolute z-20 right-0 bottom-0 md:bottom-auto md:top-2 md:right-2">
      <button
        type="button"
        data-on-dark={$isPhone ? undefined : true}
        disabled={savingQuick}
        on:click={() => (quickMenuOpen = !quickMenuOpen)}
        aria-label={status ? `Change status for ${title}` : `Quick add ${title}`}
        title={status ? 'Change library status' : 'Quick add to library'}
        aria-haspopup="menu"
        aria-expanded={quickMenuOpen}
        class="quick-add {status ? 'text-accent-300' : 'text-slate-200'} {quickMenuOpen
          ? 'md:!opacity-100 md:!bg-accent-600'
          : ''}"
      >
        {#if savingQuick}
          <Icon name="loader" className="w-4 h-4 md:w-3.5 md:h-3.5 animate-spin" />
        {:else}
          <Icon name={status ? 'check' : 'plus'} className="w-4 h-4 md:w-3.5 md:h-3.5" />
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
                <span class="w-2 h-2 rounded-full shrink-0 {LIBRARY_STATUS_DOT[opt.id]}"></span>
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
  {/if}
</div>
