import { api } from '$lib/api';
import { errorDetail } from './action';
import { animeCard, screenCard, titleCard } from './cards';
import type { MediaKind } from './media';

export type SearchCard =
  | ReturnType<typeof animeCard>
  | ReturnType<typeof screenCard>
  | ReturnType<typeof titleCard>;

export type SearchResult = { cards: SearchCard[] } | { error: string };

/** Search one section by title. Never throws. */
export async function searchSection(kind: MediaKind, q: string, limit = 36): Promise<SearchResult> {
  try {
    const { cards, error } = await request(kind, q, limit);
    return cards ? { cards } : { error: errorDetail(error) ?? 'Search failed.' };
  } catch {
    return { error: 'Search failed. Check your connection.' };
  }
}

async function request(kind: MediaKind, q: string, limit: number) {
  const search = { params: { query: { mode: 'search' as const, q } } };
  switch (kind) {
    case 'movie': {
      const { data, error } = await api.GET('/api/v1/movies', search);
      return { cards: data?.items?.map((i) => screenCard(i, 'movie')), error };
    }
    case 'tv': {
      const { data, error } = await api.GET('/api/v1/tv', search);
      return { cards: data?.items?.map((i) => screenCard(i, 'tv')), error };
    }
    case 'anime': {
      const { data, error } = await api.GET('/api/v1/anime', { params: { query: { q, limit } } });
      return { cards: data?.items?.map((i) => animeCard(i)), error };
    }
    case 'book': {
      const { data, error } = await api.GET('/api/v1/books', { params: { query: { q } } });
      return { cards: data?.items?.map(titleCard), error };
    }
    case 'boardgame': {
      const { data, error } = await api.GET('/api/v1/boardgames', { params: { query: { q } } });
      return { cards: data?.items?.map(titleCard), error };
    }
    case 'game': {
      const { data, error } = await api.GET('/api/v1/games', search);
      return { cards: data?.items?.map(titleCard), error };
    }
  }
}

const plain = (text: string) =>
  text
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
const withoutArticle = (text: string) => text.replace(/^(the|an?) /, '');

/** 0 for a title that is exactly `q`, 1 for one with `q` in it, 2 for the rest. */
function matchRank(title: string, q: string): number {
  const [name, wanted] = [plain(title), plain(q)];
  if (withoutArticle(name) === withoutArticle(wanted)) return 0;
  return name.includes(wanted) ? 1 : 2;
}

/**
 * Search several sections for a dropdown, showing each result as soon as it arrives.
 * `onUpdate` gets the best matches first, and equally good ones in the order of `kinds`; the returned function cancels the rest.
 */
export function searchAsYouType(
  kinds: MediaKind[],
  q: string,
  perSection: number,
  onUpdate: (cards: SearchCard[], searching: boolean) => void
): () => void {
  const isExact = (card: SearchCard) => matchRank(card.title, q) === 0;
  const results = new Map<MediaKind, SearchCard[]>();
  let open = kinds.length;
  let cancelled = false;
  if (open === 0) onUpdate([], false); // every section is hidden

  const timers = kinds.map((kind) =>
    setTimeout(
      async () => {
        const result = await searchSection(kind, q, perSection);
        if (cancelled) return;
        open -= 1;
        // Within a section its own order counts, but an exact match is never cut off
        const cards = 'cards' in result ? result.cards : [];
        results.set(
          kind,
          [...cards.filter(isExact), ...cards.filter((c) => !isExact(c))].slice(0, perSection)
        );
        onUpdate(
          kinds
            .flatMap((k) => results.get(k) ?? [])
            .sort((a, b) => matchRank(a.title, q) - matchRank(b.title, q)),
          open > 0
        );
      },
      // Open Library allows few requests, so books wait until the typing has stopped
      kind === 'book' ? 800 : 250
    )
  );
  return () => {
    cancelled = true;
    timers.forEach(clearTimeout);
  };
}
