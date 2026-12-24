import type { EpisodeRangeSpan } from '$lib/api';

export function epCode(
  seasonNumber: number | null | undefined,
  episodeNumber: number | null | undefined,
  prefix = 'Ep '
): string {
  if (seasonNumber != null && episodeNumber != null) {
    return `S${seasonNumber}E${episodeNumber}`;
  }
  if (episodeNumber != null) {
    return `${prefix}${episodeNumber}`;
  }
  return '';
}

export function formatEpisodeSpans(
  spans?: EpisodeRangeSpan[] | null,
  prefix = 'Episodes'
): string {
  if (!spans || spans.length === 0) return 'Unmapped';
  const body = spans
    .map((s) =>
      s.end === null || s.end === undefined
        ? `${s.start}+`
        : s.start === s.end
          ? `${s.start}`
          : `${s.start}–${s.end}`
    )
    .join(', ');
  return prefix ? `${prefix} ${body}` : body;
}

export function episodeInSpans(epNum: number, spans?: EpisodeRangeSpan[] | null): boolean {
  if (!spans || spans.length === 0) return false;
  return spans.some((s) => epNum >= s.start && (s.end == null || epNum <= s.end));
}

/** Scroll to an episode row and highlight it for a moment. */
export function scrollToEpisode(episodeNumber: number): void {
  const row = document.getElementById(`episode-${episodeNumber}`);
  if (!row) return;
  row.scrollIntoView({ behavior: 'smooth', block: 'center' });
  row.classList.add('ring-2', 'ring-indigo-500');
  setTimeout(() => row.classList.remove('ring-2', 'ring-indigo-500'), 2000);
}
