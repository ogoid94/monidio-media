import {
  api,
  type BoardGameDetailResponse,
  type BookDetailResponse,
  type GameDetailResponse
} from '$lib/api';
import { errorDetail } from './action';
import { formatIsoDateLong, formatShortDate, formatYear } from './dates';
import type { TitleKind } from './media';

/** What the detail page shows, the same for books, board games and video games. */
export interface TitleDetail {
  mediaId: string;
  title: string;
  posterPath: string | null;
  /** Short line under the title, e.g. "1965 · 604 pages". */
  summary: string[];
  peopleLabel: string;
  people: string[];
  description: string | null;
  tags: string[];
  facts: { label: string; value: string }[];
  /** More chips, e.g. mechanics or platforms. */
  groups: { label: string; items: string[] }[];
  score: { source: string; value: number; votes: number | null } | null;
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

const year = (value: number | null | undefined) => (value == null ? null : formatYear(value));

function fromBook(book: BookDetailResponse): TitleDetail {
  return {
    mediaId: book.media_id,
    title: book.title,
    posterPath: book.poster_path ?? null,
    summary: compact([year(book.release_year), book.pages ? `${book.pages} pages` : null]),
    peopleLabel: 'By',
    people: book.authors ?? [],
    description: book.description ?? null,
    tags: [],
    facts: [],
    groups: [],
    score: null,
    isUnreleased: false,
    platforms: [],
    source: 'Open Library',
    sourceUrl: book.source_url,
    sourceNote: null
  };
}

function fromBoardGame(game: BoardGameDetailResponse): TitleDetail {
  const players = range(game.min_players, game.max_players);
  const minutes = range(game.min_playtime, game.max_playtime);
  const facts = [
    { label: 'Players', value: players },
    { label: 'Best with', value: game.best_players },
    { label: 'Play time', value: minutes && `${minutes} min` },
    { label: 'Age', value: game.min_age ? `${game.min_age}+` : null },
    { label: 'Complexity', value: game.weight ? `${game.weight.toFixed(1)} / 5` : null },
    { label: 'Average rating', value: game.average_rating?.toFixed(1) },
    { label: 'BGG rank', value: game.overall_rank ? `#${game.overall_rank}` : null },
    {
      label: `Rank in ${year(game.release_year)}`,
      value: game.year_rank ? `#${game.year_rank}` : null
    }
  ];
  return {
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
    tags: game.categories ?? [],
    facts: facts.filter((f): f is { label: string; value: string } => Boolean(f.value)),
    groups: [{ label: 'Mechanics', items: game.mechanics ?? [] }],
    score: game.geek_rating
      ? { source: 'BGG', value: game.geek_rating, votes: game.users_rated ?? null }
      : null,
    isUnreleased: false,
    platforms: [],
    source: 'BoardGameGeek',
    sourceUrl: game.source_url,
    sourceNote: `Ratings and rank as of ${formatShortDate(game.updated_at)}`
  };
}

function fromGame(game: GameDetailResponse): TitleDetail {
  return {
    mediaId: game.media_id,
    title: game.title,
    posterPath: game.poster_path ?? null,
    summary: compact([
      game.release_date
        ? `${game.is_unreleased ? 'Releases' : 'Released'} ${formatIsoDateLong(game.release_date)}`
        : year(game.release_year)
    ]),
    peopleLabel: 'Developed by',
    people: game.developers ?? [],
    description: game.summary ?? null,
    tags: game.genres ?? [],
    facts: [],
    groups: [{ label: 'Platforms', items: game.platforms ?? [] }],
    score:
      game.score != null
        ? { source: 'IGDB', value: game.score, votes: game.rating_count ?? null }
        : null,
    isUnreleased: game.is_unreleased ?? false,
    platforms: game.platforms ?? [],
    source: 'IGDB.com',
    sourceUrl: game.source_url ?? null,
    sourceNote: null
  };
}
