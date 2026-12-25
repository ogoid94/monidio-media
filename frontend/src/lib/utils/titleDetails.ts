import {
  api,
  type BoardGameDetailResponse,
  type BookDetailResponse,
  type GameDetailResponse
} from '$lib/api';
import { errorDetail } from './action';
import { formatIsoDateLong, formatShortDate, formatYear } from './dates';
import type { TitleKind } from './media';

interface Fact {
  label: string;
  value: string;
}

/** What the detail page shows, the same for books, board games and video games. */
export interface TitleDetail {
  mediaId: string;
  title: string;
  posterPath: string | null;
  backdropPath: string | null;
  /** Remake, expansion, ...; null for a normal title. */
  type: string | null;
  /** Short line under the title, e.g. "1965 · 604 pages". */
  summary: string[];
  peopleLabel: string;
  people: string[];
  description: string | null;
  tags: string[];
  facts: Fact[];
  /** Places in the rankings of BoardGameGeek. */
  rankings: Fact[];
  /** More chips, e.g. mechanics or platforms. */
  groups: { label: string; items: string[] }[];
  /** Community scores; the first one links to the source. */
  scores: { source: string; value: number; votes: number | null }[];
  trailerUrl: string | null;
  screenshots: { thumbnail_url: string; url: string }[];
  isUnreleased: boolean;
  platforms: string[];
  source: string;
  sourceUrl: string | null;
  sourceNote: string | null;
}

export async function loadTitleDetail(
  kind: TitleKind,
  externalId: string
): Promise<{ detail: TitleDetail } | { error: string }> {
  const params = { path: { external_id: externalId } };
  try {
    if (kind === 'book') {
      const { data, error } = await api.GET('/api/v1/books/{external_id}', { params });
      return data ? { detail: fromBook(data) } : failure(error);
    }
    if (kind === 'boardgame') {
      const { data, error } = await api.GET('/api/v1/boardgames/{external_id}', { params });
      return data ? { detail: fromBoardGame(data) } : failure(error);
    }
    const { data, error } = await api.GET('/api/v1/games/{external_id}', { params });
    return data ? { detail: fromGame(data) } : failure(error);
  } catch {
    return { error: 'Could not load this page. Check your connection.' };
  }
}

const failure = (error: unknown) => ({ error: errorDetail(error) ?? 'Title not found.' });

const compact = (values: (string | null | false | undefined)[]) =>
  values.filter((v): v is string => Boolean(v));

/** "2–4", "3" or "from 2", null when unknown. */
function range(min: number | null | undefined, max: number | null | undefined): string | null {
  if (min == null && max == null) return null;
  if (min == null) return `up to ${max}`;
  if (max == null) return `from ${min}`;
  return min === max ? String(min) : `${min}–${max}`;
}

const known = (facts: { label: string; value: string | null | undefined | false }[]): Fact[] =>
  facts.filter((fact): fact is Fact => Boolean(fact.value));

const score = (source: string, value: number | null | undefined, votes?: number | null) =>
  value == null ? [] : [{ source, value, votes: votes ?? null }];

/** Everything only some of the sections have. */
const NOTHING_MORE = {
  backdropPath: null,
  type: null,
  tags: [],
  facts: [],
  rankings: [],
  groups: [],
  scores: [],
  trailerUrl: null,
  screenshots: [],
  isUnreleased: false,
  platforms: [],
  sourceNote: null
};

const year = (value: number | null | undefined) => (value == null ? null : formatYear(value));

function fromBook(book: BookDetailResponse): TitleDetail {
  return {
    ...NOTHING_MORE,
    mediaId: book.media_id,
    title: book.title,
    posterPath: book.poster_path ?? null,
    summary: compact([year(book.release_year), book.pages ? `${book.pages} pages` : null]),
    peopleLabel: 'By',
    people: book.authors ?? [],
    description: book.description ?? null,
    source: 'Open Library',
    sourceUrl: book.source_url
  };
}

function fromBoardGame(game: BoardGameDetailResponse): TitleDetail {
  const players = range(game.min_players, game.max_players);
  const minutes = range(game.min_playtime, game.max_playtime);
  const subdomains = game.subdomains ?? [];
  const rank = (value: number | null | undefined) => (value ? `#${value.toLocaleString()}` : null);
  return {
    ...NOTHING_MORE,
    mediaId: game.media_id,
    title: game.title,
    posterPath: game.poster_path ?? null,
    summary: compact([
      year(game.release_year),
      players && `${players} ${players === '1' ? 'player' : 'players'}`,
      minutes && `${minutes} min`
    ]),
    peopleLabel: 'Designed by',
    people: game.designers ?? [],
    description: game.description ?? game.short_description ?? null,
    tags: subdomains.map((s) => s.name),
    facts: known([
      { label: 'Players', value: players },
      { label: 'Best with', value: game.best_players },
      { label: 'Play time', value: minutes && `${minutes} min` },
      { label: 'Age', value: game.min_age ? `${game.min_age}+` : null },
      { label: 'Complexity', value: game.weight ? `${game.weight.toFixed(1)} / 5` : null },
      { label: 'Average rating', value: game.average_rating?.toFixed(1) }
    ]),
    rankings: known([
      { label: 'Overall', value: rank(game.overall_rank) },
      ...subdomains.map((s) => ({ label: s.name, value: rank(s.rank) })),
      { label: `Games of ${year(game.release_year)}`, value: rank(game.year_rank) }
    ]),
    groups: [
      { label: 'Categories', items: game.categories ?? [] },
      { label: 'Mechanics', items: game.mechanics ?? [] }
    ],
    scores: score('BGG', game.geek_rating, game.users_rated),
    source: 'BoardGameGeek',
    sourceUrl: game.source_url,
    sourceNote: `Ratings and ranks as of ${formatShortDate(game.updated_at)}`
  };
}

function fromGame(game: GameDetailResponse): TitleDetail {
  const list = (values: string[] | undefined) => (values ?? []).join(', ');
  return {
    ...NOTHING_MORE,
    mediaId: game.media_id,
    title: game.title,
    posterPath: game.poster_path ?? null,
    backdropPath: game.backdrop_path ?? null,
    type: game.game_type ?? null,
    summary: compact([
      game.release_date
        ? `${game.is_unreleased ? 'Releases' : 'Released'} ${formatIsoDateLong(game.release_date)}`
        : year(game.release_year)
    ]),
    peopleLabel: 'Developed by',
    people: game.developers ?? [],
    description: game.summary ?? null,
    tags: game.genres ?? [],
    facts: known([
      { label: 'Publisher', value: list(game.publishers) },
      { label: 'Series', value: list(game.series) },
      { label: 'Modes', value: list(game.game_modes) },
      { label: 'Perspective', value: list(game.perspectives) }
    ]),
    groups: [
      { label: 'Platforms', items: game.platforms ?? [] },
      { label: 'Themes', items: game.themes ?? [] }
    ],
    scores: [
      ...score('IGDB', game.score, game.rating_count),
      ...score('Critics', game.critic_score, game.critic_count),
      ...score('Players', game.player_score, game.player_count)
    ],
    trailerUrl: game.trailer_url ?? null,
    screenshots: game.screenshots ?? [],
    isUnreleased: game.is_unreleased ?? false,
    platforms: game.platforms ?? [],
    source: 'IGDB.com',
    sourceUrl: game.source_url ?? null
  };
}
