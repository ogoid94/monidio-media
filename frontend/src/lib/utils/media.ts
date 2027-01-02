/** Tracked as a whole title: no seasons, episodes or "next" item. */
export type TitleKind = 'book' | 'boardgame' | 'game';
export type MediaKind = 'movie' | 'tv' | 'anime' | TitleKind;
export type LibraryStatus = 'watching' | 'completed' | 'plan_to_watch' | 'dropped';
/** Of books, board games and video games; separate from the status. */
export type Ownership = 'none' | 'owned' | 'wishlist';

/** Words for the entries in a title's history. */
export interface HistoryWords {
  one: string;
  many: string;
  /** What happened, e.g. "Watched". */
  done: string;
  /** Buttons to log the first one, another one, and to remove them. */
  log: string;
  again: string;
  remove: string;
}

interface KindInfo {
  /** One title, e.g. "Book". */
  label: string;
  /** The section, e.g. "Books". */
  section: string;
  icon: string;
  path: string;
  /** Names of the stored statuses in this section. */
  statuses: Record<LibraryStatus, string>;
  history: HistoryWords;
}

const WATCH_STATUSES = {
  watching: 'Watching',
  completed: 'Completed',
  plan_to_watch: 'Plan to Watch',
  dropped: 'Dropped'
};
const MIXED_STATUSES = {
  watching: 'In Progress',
  completed: 'Completed',
  plan_to_watch: 'Planned',
  dropped: 'Dropped'
};
const WATCHES = {
  one: 'watch',
  many: 'watches',
  done: 'Watched',
  log: 'Mark Watched',
  again: 'Rewatch',
  remove: 'Unwatch'
};

/** A section's name inside a sentence: "board games", but "TV shows". */
export const inSentence = (name: string) =>
  name.replace(/\b[A-Z](?=[a-z])/g, (letter) => letter.toLowerCase());

/** What the sections are called, in the order of the navigation. */
export const KINDS: Record<MediaKind, KindInfo> = {
  anime: {
    label: 'Anime',
    section: 'Anime',
    icon: 'anime',
    path: '/anime',
    statuses: WATCH_STATUSES,
    history: WATCHES
  },
  movie: {
    label: 'Movie',
    section: 'Movies',
    icon: 'movies',
    path: '/movies',
    statuses: WATCH_STATUSES,
    history: WATCHES
  },
  tv: {
    label: 'TV Series',
    section: 'TV Shows',
    icon: 'tv',
    path: '/tv',
    statuses: WATCH_STATUSES,
    history: WATCHES
  },
  book: {
    label: 'Book',
    section: 'Books',
    icon: 'book',
    path: '/books',
    statuses: {
      watching: 'Reading',
      completed: 'Read',
      plan_to_watch: 'Want to Read',
      dropped: 'Dropped'
    },
    history: {
      one: 'read',
      many: 'reads',
      done: 'Read',
      log: 'Mark as Read',
      again: 'Read Again',
      remove: 'Remove Reads'
    }
  },
  boardgame: {
    label: 'Board Game',
    section: 'Board Games',
    icon: 'dice',
    path: '/boardgames',
    statuses: {
      watching: 'Playing',
      completed: 'Played',
      plan_to_watch: 'Want to Play',
      dropped: 'Dropped'
    },
    history: {
      one: 'play',
      many: 'plays',
      done: 'Played',
      log: 'Log a Play',
      again: 'Log a Play',
      remove: 'Remove Plays'
    }
  },
  game: {
    label: 'Video Game',
    section: 'Video Games',
    icon: 'gamepad',
    path: '/games',
    statuses: {
      watching: 'Playing',
      completed: 'Completed',
      plan_to_watch: 'Want to Play',
      dropped: 'Dropped'
    },
    history: {
      one: 'playthrough',
      many: 'playthroughs',
      done: 'Completed',
      log: 'Mark Completed',
      again: 'Replayed',
      remove: 'Remove Playthroughs'
    }
  }
};

export const ALL_KINDS = Object.keys(KINDS) as MediaKind[];
export const WATCHED_KINDS: MediaKind[] = ['anime', 'movie', 'tv'];
export const TITLE_KINDS: TitleKind[] = ['book', 'boardgame', 'game'];

export const isTitleKind = (kind: string): kind is TitleKind =>
  (TITLE_KINDS as string[]).includes(kind);
/** Tracked per episode, so it has progress and a next episode. */
export const hasEpisodes = (kind: string) => kind === 'tv' || kind === 'anime';

export const kindLabel = (kind: string): string => KINDS[kind as MediaKind]?.label ?? kind;

/** "1 play", "3 plays" */
export function historyCount(kind: string, count: number): string {
  const { one, many } = KINDS[kind as MediaKind]?.history ?? WATCHES;
  return `${count} ${count === 1 ? one : many}`;
}

/** Tabs to switch between sections. */
export function kindTabs(kinds: MediaKind[]): { id: MediaKind | ''; label: string }[] {
  return [{ id: '', label: 'All' }, ...kinds.map((id) => ({ id, label: KINDS[id].section }))];
}

/** Status tabs and options in the words of a section, or neutral ones when sections are mixed. */
export function statusOptions(kind: MediaKind | '' = ''): { id: LibraryStatus; label: string }[] {
  const labels = kind ? KINDS[kind].statuses : MIXED_STATUSES;
  return (Object.keys(labels) as LibraryStatus[]).map((id) => ({ id, label: labels[id] }));
}

export function parseKind(value: string | null): MediaKind | '' {
  return ALL_KINDS.find((kind) => kind === value) ?? '';
}

export function parseLibraryStatus(value: string | null): LibraryStatus | '' {
  return statusOptions().find((s) => s.id === value)?.id ?? '';
}

export function tmdbImageUrl(
  path: string | null | undefined,
  size: 'w200' | 'w300' | 'w500' | 'w780' | 'w1280' | 'original' = 'w200'
): string | null {
  if (!path) return null;
  return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/${size}${path}`;
}

export function mediaHref(item: {
  kind: string;
  tmdb_id?: number | null;
  anilist_id?: number | null;
  external_id?: string | null;
  tconst?: string | null;
  imdb_id?: string | null;
  season_number?: number | null;
}): string {
  if (isTitleKind(item.kind)) {
    return item.external_id ? `${KINDS[item.kind].path}/${item.external_id}` : '#';
  }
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

export const LIBRARY_STATUS_DOT: Record<string, string> = {
  plan_to_watch: 'bg-cyan-400',
  watching: 'bg-amber-400',
  completed: 'bg-emerald-400',
  dropped: 'bg-slate-400'
};

/** The symbol of each status (Icons.svelte): one meaning each, so that it needs no words. */
export const LIBRARY_STATUS_ICON: Record<string, string> = {
  plan_to_watch: 'bookmark',
  watching: 'bookmark-filled',
  completed: 'check',
  dropped: 'x'
};

export const LIBRARY_STATUS_TEXT: Record<string, string> = {
  plan_to_watch: 'text-cyan-400',
  watching: 'text-amber-400',
  completed: 'text-emerald-400',
  dropped: 'text-slate-400'
};

export const OWNERSHIP_LABELS: Record<Ownership, string> = {
  none: 'Not owned',
  owned: 'Owned',
  wishlist: 'Wishlist'
};

export function formatLibraryStatus(status: string, kind: string): string {
  return KINDS[kind as MediaKind]?.statuses[status as LibraryStatus] ?? titleCase(status);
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
