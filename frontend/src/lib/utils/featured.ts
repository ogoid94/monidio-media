import { api, type LibraryEntryResponse, type ScreenCardItem } from '$lib/api';
import { formatIsoDateLong } from './dates';
import { mediaHref, tmdbImageUrl, type MediaKind } from './media';

/** One title in the carousel at the top of Home. */
export interface FeaturedSlide {
  key: string;
  label: string;
  kind: MediaKind;
  title: string;
  href: string;
  posterPath: string | null;
  backdropUrl: string | null;
  facts: string[];
  scores: string[];
  status: string | null;
  unreleased: boolean;
  tmdbId: number | null;
  /** Only for titles watched last: their library entry, for the next episode. */
  entry: LibraryEntryResponse | null;
}

const slideKey = (item: { kind: string; tmdb_id?: number | null; anilist_id?: number | null }) =>
  `${item.kind}:${item.kind === 'anime' ? item.anilist_id : item.tmdb_id}`;

const facts = (date: string | null | undefined, year: number | null | undefined, genres?: string[]) =>
  [formatIsoDateLong(date) ?? year?.toString(), genres?.slice(0, 3).join(', ')].filter(
    (fact): fact is string => !!fact
  );

const score = (source: string, value: number | null | undefined) =>
  value ? [`${source} ${value.toFixed(1)}`] : [];

export function trendingSlide(item: ScreenCardItem): FeaturedSlide {
  return {
    key: slideKey(item),
    label: item.kind === 'tv' ? 'Trending show' : 'Trending movie',
    kind: item.kind,
    title: item.title,
    href: mediaHref(item),
    posterPath: item.poster_path ?? null,
    backdropUrl: tmdbImageUrl(item.backdrop_path, 'w1280'),
    facts: facts(item.release_date, item.release_year, item.genres),
    scores: [...score('IMDb', item.imdb_rating), ...score('TMDB', item.tmdb_vote_average)],
    status: item.library_status ?? null,
    unreleased: item.is_unreleased,
    tmdbId: item.tmdb_id,
    entry: null
  };
}

/** What the library doesn't know about a title; without it the slide still works. */
async function details(entry: LibraryEntryResponse): Promise<Partial<FeaturedSlide>> {
  if (entry.kind === 'anime' && entry.anilist_id) {
    const { data } = await api.GET('/api/v1/anime/{anilist_id}', {
      params: { path: { anilist_id: entry.anilist_id } }
    });
    return data
      ? {
          backdropUrl: data.banner_image ?? null,
          facts: facts(data.start_date, data.season_year, data.genres),
          scores: [
            ...(data.anilist_average_score ? [`AniList ${data.anilist_average_score}%`] : []),
            ...score('MAL', data.mal_score)
          ]
        }
      : {};
  }
  if (!entry.tmdb_id) return {};
  const params = { path: { tmdb_id: entry.tmdb_id } };
  if (entry.kind === 'tv') {
    const { data } = await api.GET('/api/v1/tv/{tmdb_id}', { params });
    return data ? screenDetails(data, data.first_air_date) : {};
  }
  const { data } = await api.GET('/api/v1/movies/{tmdb_id}', { params });
  return data ? screenDetails(data, data.release_date) : {};
}

function screenDetails(
  data: {
    backdrop_path?: string | null;
    release_year?: number | null;
    genres?: string[];
    imdb_rating?: number | null;
    tmdb_vote_average?: number | null;
  },
  date: string | null | undefined
): Partial<FeaturedSlide> {
  return {
    backdropUrl: tmdbImageUrl(data.backdrop_path, 'w1280'),
    facts: facts(date, data.release_year, data.genres),
    scores: [...score('IMDb', data.imdb_rating), ...score('TMDB', data.tmdb_vote_average)]
  };
}

/** The titles watched last, without those already in the carousel (`skip`, their keys). */
export async function lastWatchedSlides(
  kinds: MediaKind[],
  count: number,
  skip: string[]
): Promise<FeaturedSlide[]> {
  if (kinds.length === 0) return [];
  const { data } = await api.GET('/api/v1/library', {
    params: {
      query: { kind: kinds, limit: count + skip.length + 4, sort_by: 'last_watched', sort_dir: 'desc' }
    }
  });
  const entries = (data?.items ?? [])
    .filter((e) => (e.play_count > 0 || e.episodes_watched > 0) && !e.is_adult)
    .filter((e) => !skip.includes(slideKey(e)))
    .slice(0, count);
  return Promise.all(
    entries.map(async (entry) => ({
      key: slideKey(entry),
      label: 'Last watched',
      kind: entry.kind,
      title: entry.title,
      href: mediaHref(entry),
      posterPath: entry.poster_path ?? null,
      backdropUrl: null,
      facts: facts(null, entry.release_year),
      scores: [],
      status: entry.status,
      unreleased: false,
      tmdbId: entry.tmdb_id ?? null,
      entry,
      ...(await details(entry).catch(() => ({})))
    }))
  );
}
