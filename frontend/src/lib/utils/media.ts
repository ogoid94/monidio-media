export type MediaKind = 'movie' | 'tv' | 'anime';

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
    const seasonNum = item.next_episode?.season_number ?? 1;
    return `/anime/${item.anilist_id}/season/${seasonNum}`;
  }
  return mediaHref(item);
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
  switch (status) {
    case 'watching':
      return 'Watching';
    case 'completed':
      return 'Completed';
    case 'plan_to_watch':
      return 'Plan to Watch';
    case 'dropped':
      return 'Dropped';
    default:
      return status.replace(/_/g, ' ');
  }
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

/** Turn a provider constant like "NOT_YET_RELEASED" into "Not Yet Released". */
export function titleCase(value: string | null | undefined): string {
  return (value ?? '')
    .toLowerCase()
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}
