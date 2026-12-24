import type { CalendarResponse, CalendarReleaseItem } from '$lib/api';
import { epCode } from './episodes';

export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] as const;

export function addMonthsIso(isoDate: string, delta: number): string {
  const [y, m] = isoDate.split('-').map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return d.toISOString().slice(0, 10);
}

export function addDaysIso(isoDate: string, delta: number): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + delta);
  return d.toISOString().slice(0, 10);
}

export function formatFullDayLabel(isoDate: string): string {
  const d = new Date(`${isoDate}T12:00:00Z`);
  return d.toLocaleDateString('en-US', {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC'
  });
}

export function formatCalendarPeriodHeading(
  data: CalendarResponse | null,
  activeView: 'month' | 'week' | 'list'
): string {
  if (!data) return 'Release Calendar';
  if (activeView === 'month') {
    const d = new Date(`${data.reference_date}T12:00:00Z`);
    return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  }
  const s = new Date(`${data.start_date}T12:00:00Z`);
  const e = new Date(`${data.end_date}T12:00:00Z`);
  const sLabel = s.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const eLabel = e.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC'
  });
  return `${sLabel} – ${eLabel}`;
}

export function formatCalendarBadge(item: CalendarReleaseItem): string {
  if (item.kind === 'movie') return 'Movie Release';
  if (item.kind === 'game') return 'Game Release';
  return epCode(item.season_number, item.episode_number) || 'Next Airing';
}
