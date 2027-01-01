import type { WatchEventResponse } from '$lib/api';
import { epCode } from './episodes';

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

export interface ActivityGroup {
  /** The latest event of the title. */
  latest: WatchEventResponse;
  /** Different episodes; 0 for a movie, a book or a game. */
  episodes: number;
  /** Such as "S1E3" or, for episodes in a row, "S1E3–5". */
  codes: string[];
}

const timeOf = (e: WatchEventResponse) => Date.parse(e.watched_at ?? e.created_at);

/** One entry per title, the latest first. A title's episodes count when they were watched within
 * a week of its latest one. `events` come latest first. */
export function groupActivity(events: WatchEventResponse[], limit: number): ActivityGroup[] {
  const byTitle = new Map<string, WatchEventResponse[]>();
  for (const event of events) {
    const group = byTitle.get(event.media_id);
    if (!group) byTitle.set(event.media_id, [event]);
    else if (timeOf(group[0]) - timeOf(event) < WEEK_MS) {
      group.push(event);
    }
  }
  return [...byTitle.values()]
    .slice(0, limit)
    .map((group) => ({ latest: group[0], ...episodeRanges(group) }));
}

/** The episodes as ranges, the last watched first. */
function episodeRanges(events: WatchEventResponse[]): { episodes: number; codes: string[] } {
  // Position in the history of each episode of each season
  const seasons = new Map<number | null, Map<number, number>>();
  events.forEach(({ season_number, episode_number }, position) => {
    if (episode_number == null) return;
    const season = season_number ?? null;
    const episodes = seasons.get(season) ?? new Map<number, number>();
    if (!episodes.has(episode_number)) episodes.set(episode_number, position);
    seasons.set(season, episodes);
  });

  let count = 0;
  const ranges: { code: string; position: number }[] = [];
  for (const [season, episodes] of seasons) {
    const numbers = [...episodes.keys()].sort((a, b) => a - b);
    count += numbers.length;
    for (let i = 0; i < numbers.length; i++) {
      const first = numbers[i];
      let position = episodes.get(first)!;
      while (numbers[i + 1] === numbers[i] + 1) {
        i++;
        position = Math.min(position, episodes.get(numbers[i])!);
      }
      const last = numbers[i];
      ranges.push({ code: epCode(season, first) + (last > first ? `–${last}` : ''), position });
    }
  }
  return {
    episodes: count,
    codes: ranges.sort((a, b) => a.position - b.position).map((range) => range.code)
  };
}
