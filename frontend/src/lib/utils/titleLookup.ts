import { api } from '$lib/api';

export type TitleRef = { tmdbId: number } | { error: string };

/** Turn the id in a page address (a TMDB number or an IMDb "tt…" id) into a TMDB id. */
export async function resolveTitleId(rawId: string, section: 'movie' | 'tv'): Promise<TitleRef> {
  const name = section === 'movie' ? 'movie' : 'TV';
  if (!rawId.startsWith('tt')) {
    const tmdbId = Number(rawId);
    return tmdbId > 0 ? { tmdbId } : { error: `Invalid ${name} identifier.` };
  }
  const { data } = await api.GET('/api/v1/imdb/posters', {
    params: { query: { tconst: [rawId], section } }
  });
  const tmdbId = data?.posters?.[rawId]?.tmdb_id;
  return tmdbId
    ? { tmdbId }
    : { error: `IMDb title ${rawId} could not be matched with a TMDB ${name} entry.` };
}

/** The server redirects TV requests for known anime; returns the AniList id it went to. */
export function redirectedAnimeId(response: Response | undefined): string | null {
  return response?.url.match(/\/anime\/(\d+)/)?.[1] ?? null;
}
