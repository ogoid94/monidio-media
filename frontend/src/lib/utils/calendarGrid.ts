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

export type CalendarPeriod = Pick<
  CalendarResponse,
  'today' | 'reference_date' | 'start_date' | 'end_date'
>;

/** The month or week around `anchor`, and the loaded period while no day was asked for. */
export function calendarPeriod(
  data: CalendarResponse | null,
  view: 'month' | 'week' | 'list',
  anchor: string,
  today: string
): CalendarPeriod | null {
  if (!anchor || view === 'list') return data;
  const weekdayIndex = (new Date(`${anchor}T12:00:00Z`).getUTCDay() + 6) % 7;
  const monday = addDaysIso(anchor, -weekdayIndex);
  return { today, reference_date: anchor, start_date: monday, end_date: addDaysIso(monday, 6) };
}

/** "January" or "Dec 28 – Jan 3", with the year only when it is not the current one. */
export function formatCalendarPeriodHeading(
  data: CalendarPeriod | null,
  activeView: 'month' | 'week' | 'list'
): string {
  if (activeView === 'list') return 'Coming up';
  if (!data) return 'Release Calendar';
  const format = (iso: string, options: Intl.DateTimeFormatOptions) =>
    new Date(`${iso}T12:00:00Z`).toLocaleDateString('en-US', { ...options, timeZone: 'UTC' });
  const last = activeView === 'month' ? data.reference_date : data.end_date;
  const year = last.slice(0, 4) === data.today.slice(0, 4) ? undefined : 'numeric';
  if (activeView === 'month') return format(last, { month: 'long', year });
  const day = { month: 'short', day: 'numeric' } as const;
  return `${format(data.start_date, day)} – ${format(last, { ...day, year })}`;
}

/** "Today", "Tomorrow", "Tue 5" or, in another month, "Feb 5". */
export function formatShortDay(iso: string, today: string): string {
  if (iso === today) return 'Today';
  if (iso === addDaysIso(today, 1)) return 'Tomorrow';
  const date = new Date(`${iso}T12:00:00Z`);
  return iso.slice(0, 7) === today.slice(0, 7)
    ? `${WEEKDAYS[(date.getUTCDay() + 6) % 7]} ${date.getUTCDate()}`
    : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
}

export function formatCalendarBadge(item: CalendarReleaseItem): string {
  if (item.kind === 'movie') return 'Movie Release';
  if (item.kind === 'game') return 'Game Release';
  return epCode(item.season_number, item.episode_number) || 'Next Airing';
}
