import type { IngestionRunsResponse } from '$lib/api';
import type { MediaKind } from '$lib/utils/media';

export type Run = IngestionRunsResponse['items'][number];

/** Where the catalogue comes from: one row each on the Sources tab. */
export interface Source {
  name: string;
  use: string;
  /** Sections that stay empty without it. */
  kinds: MediaKind[];
  /** The job that loads it, and its `source` in the ingestion runs when it writes one. */
  job: string;
  run?: string;
  /** What to count in a run: keys that are added up, and the word after the number. */
  counts?: [string[], string];
  /** It can, or has to, be loaded from a file. */
  upload?: 'mal' | 'boardgames';
  uploadOnly?: boolean;
  /** Shown on the overview as long as it was never loaded. */
  whenEmpty?: string;
}

export const SOURCES: Source[] = [
  {
    name: 'AniList',
    use: 'Anime',
    kinds: ['anime'],
    job: 'anilist_ingest',
    run: 'anilist',
    counts: [['upserted'], 'anime'],
    whenEmpty: 'There are no anime yet'
  },
  {
    name: 'MyAnimeList',
    use: 'Scores of anime',
    kinds: ['anime'],
    job: 'mal_sync',
    run: 'mal',
    counts: [['upserted'], 'anime'],
    upload: 'mal',
    whenEmpty: 'Anime have no MyAnimeList score yet'
  },
  {
    name: 'AniBridge',
    use: 'Links between anime and TV',
    kinds: ['anime'],
    job: 'anibridge_sync',
    run: 'anibridge',
    counts: [['edges_imported'], 'links'],
    whenEmpty: 'Anime have no episode dates yet'
  },
  {
    name: 'TMDB',
    use: 'Movies and TV in your libraries',
    kinds: ['movie', 'tv'],
    job: 'tmdb_refresh_library'
  },
  {
    name: 'IMDb',
    use: 'Ratings of movies and TV',
    kinds: ['movie', 'tv'],
    job: 'imdb_refresh',
    run: 'imdb',
    counts: [['ratings'], 'ratings'],
    whenEmpty: 'Movies and TV have no IMDb rating yet'
  },
  { name: 'Open Library', use: 'Books in your libraries', kinds: ['book'], job: 'book_refresh' },
  { name: 'IGDB', use: 'Video games in your libraries', kinds: ['game'], job: 'game_refresh' },
  {
    name: 'BoardGameGeek',
    use: 'Board games',
    kinds: ['boardgame'],
    job: 'boardgame_import',
    run: 'boardgames',
    counts: [['added', 'updated'], 'games'],
    upload: 'boardgames',
    uploadOnly: true,
    whenEmpty: 'There are no board games yet'
  }
];

const OTHER_JOBS: Record<string, string> = {
  import_file: 'Import of a user',
  remote_sync: 'Stremio and Nuvio'
};

export const jobName = (type: string) =>
  SOURCES.find((s) => s.job === type)?.name ?? OTHER_JOBS[type] ?? type;
export const runName = (source: string) =>
  SOURCES.find((s) => s.run === source)?.name ?? source;

/** "852 anime", "No changes", or how it failed. */
export function describeRun(run: Run): string {
  if (run.status === 'failed') return firstLine(run.log_tail) || 'Failed';
  if (run.status !== 'done') return 'Running';
  const [keys, word] = SOURCES.find((s) => s.run === run.source)?.counts ?? [[], ''];
  const total = keys.reduce((sum, key) => sum + Number(run.counts?.[key] ?? 0), 0);
  return total ? `${total.toLocaleString()} ${word}` : 'No changes';
}

export const firstLine = (text: string | null | undefined) => (text ?? '').trim().split('\n')[0];
