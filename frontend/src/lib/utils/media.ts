export type MediaKind = 'movie' | 'tv' | 'anime';
export type LibraryStatus = 'watching' | 'completed' | 'plan_to_watch' | 'dropped';

export const LIBRARY_STATUSES: { id: LibraryStatus; label: string }[] = [
  { id: 'watching', label: 'Watching' },
  { id: 'completed', label: 'Completed' },
  { id: 'plan_to_watch', label: 'Plan to Watch' },
  { id: 'dropped', label: 'Dropped' }
];

export const KIND_TABS: { id: MediaKind | ''; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'anime', label: 'Anime' },
  { id: 'movie', label: 'Movies' },
  { id: 'tv', label: 'TV Shows' }
];

export function parseKind(value: string | null): MediaKind | '' {
  return KIND_TABS.find((t) => t.id === value)?.id ?? '';
}

export function parseLibraryStatus(value: string | null): LibraryStatus | '' {
  return LIBRARY_STATUSES.find((s) => s.id === value)?.id ?? '';
}

export function tmdbImageUrl(
  path: string | null | undefined,
  size: 'w200' | 'w300' | 'w500' | 'original' = 'w200'
): string | null {
  if (!path) return null;
  return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/${size}${path}`;
}

export function mediaHref(item: {
  kind: string;
  tmdb_id?: number | null;
  anilist_id?: number | null;
  tconst?: string | null;
  imdb_id?: string | null;
  season_number?: number | null;
}): string {
  if (item.kind === 'anime') {
    if (!item.anilist_id) return '#';
    return item.season_number != null
      ? `/anime/${item.anilist_id}/season/${item.season_number}`
      : `/anime/${item.anilist_id}`;
  }
  const tc = item.tconst ?? item.imdb_id ?? null;
  if (item.kind === 'movie') {
    if (item.tmdb_id) return `/movies/${item.tmdb_id}`;
    if (tc) return `/movies/${tc}`;
    return '#';
  }
  if (item.kind === 'tv') {
    if (item.tmdb_id) {
      return item.season_number != null
        ? `/tv/${item.tmdb_id}/season/${item.season_number}`
        : `/tv/${item.tmdb_id}`;
    }
    if (tc) return `/tv/${tc}`;
    return '#';
  }
  return '#';
}

export function nextEpisodeHref(item: {
  kind: string;
  tmdb_id?: number | null;
  anilist_id?: number | null;
  next_episode?: { season_number?: number | null; episode_number: number } | null;
}): string {
  if (item.kind === 'tv' && item.tmdb_id && item.next_episode?.season_number != null) {
    return `/tv/${item.tmdb_id}/season/${item.next_episode.season_number}`;
  }
  if (item.kind === 'anime' && item.anilist_id) {
    // The season page finds the TMDB season that holds this AniList episode
    return `/anime/${item.anilist_id}/season/1?ep=${item.next_episode?.episode_number ?? 1}`;
  }
  return mediaHref(item);
}

/** Aired episodes of an anime, null when unknown (same rule as AIRED_ANIME_EPISODES_SQL). */
export function airedAnimeEpisodes(anime: {
  status?: string | null;
  episodes?: number | null;
  next_airing_episode?: number | null;
  next_airing_at?: string | null;
}): number | null {
  const upcoming = anime.status === 'RELEASING' || anime.status === 'NOT_YET_RELEASED';
  if (upcoming && anime.next_airing_episode != null) {
    const nextHasAired = anime.next_airing_at != null && new Date(anime.next_airing_at) <= new Date();
    const aired = Math.max(0, anime.next_airing_episode - (nextHasAired ? 0 : 1));
    return anime.episodes ? Math.min(aired, anime.episodes) : aired;
  }
  return anime.status === 'NOT_YET_RELEASED' ? 0 : (anime.episodes ?? null);
}

export function libraryKindLabel(kind: string): string {
  if (kind === 'tv') return 'TV Series';
  if (kind === 'anime') return 'Anime';
  return 'Movie';
}

export const LIBRARY_STATUS_DOT: Record<string, string> = {
  plan_to_watch: 'bg-cyan-400 shadow-[0_0_8px_#22d3ee]',
  watching: 'bg-amber-400 shadow-[0_0_8px_#fbbf24]',
  completed: 'bg-emerald-400 shadow-[0_0_8px_#34d399]',
  dropped: 'bg-rose-400 shadow-[0_0_8px_#fb7185]'
};

export function formatLibraryStatus(status: string): string {
  return LIBRARY_STATUSES.find((s) => s.id === status)?.label ?? status.replace(/_/g, ' ');
}

export function computePopoverOffset(
  triggerEl: HTMLElement | null | undefined,
  popoverWidth: number,
  margin = 12
): number {
  if (!triggerEl || typeof window === 'undefined') return 0;
  const rect = triggerEl.getBoundingClientRect();
  const vw = window.innerWidth;
  if (rect.left + popoverWidth + margin > vw) {
    return Math.max(margin - rect.left, vw - margin - popoverWidth - rect.left);
  }
  if (rect.left < margin) {
    return margin - rect.left;
  }
  return 0;
}

/** Svelte action: scroll a menu that just opened out from behind the phone's bottom bar. */
export function reveal(node: HTMLElement): void {
  node.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

/** Turn a provider constant like "NOT_YET_RELEASED" into "Not Yet Released". */
export function titleCase(value: string | null | undefined): string {
  return (value ?? '')
    .toLowerCase()
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}
