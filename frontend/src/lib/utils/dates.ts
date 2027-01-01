/** Today as YYYY-MM-DD on the user's clock (toISOString would give the UTC day). */
export function todayIso(): string {
  return toDatetimeLocalValue(new Date().toISOString()).slice(0, 10);
}

export function formatIsoDateLong(d: string | null | undefined): string | null {
  if (!d) return null;
  try {
    const dt = new Date(d.includes('T') ? d : `${d}T00:00:00`);
    if (isNaN(dt.getTime())) return d;
    return dt.toLocaleDateString('en-US', {
      year: 'numeric',
      month: 'long',
      day: 'numeric'
    });
  } catch {
    return d;
  }
}

export function formatShortDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    return new Date(iso.includes('T') ? iso : `${iso}T00:00:00`).toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric'
    });
  } catch {
    return null;
  }
}

export function getRelativeDayKey(dateStr: string | null | undefined): string {
  if (!dateStr) return 'Unknown Date';
  try {
    const iso = dateStr.includes('T') ? dateStr.slice(0, 10) : dateStr;
    const parts = iso.split('-').map(Number);
    if (parts.length === 3 && !parts.some(isNaN)) {
      const d = new Date(parts[0], parts[1] - 1, parts[2]);
      const today = new Date();
      today.setHours(0, 0, 0, 0);

      const targetMid = new Date(parts[0], parts[1] - 1, parts[2], 0, 0, 0, 0);
      const diffDays = Math.round((targetMid.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));

      if (diffDays === 0) return 'Today';
      if (diffDays === 1) return 'Tomorrow';
      if (diffDays === -1) return 'Yesterday';

      return d.toLocaleDateString('en-US', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: d.getFullYear() !== today.getFullYear() ? 'numeric' : undefined
      });
    }

    const fallbackDate = new Date(dateStr);
    return isNaN(fallbackDate.getTime())
      ? dateStr.slice(0, 10)
      : fallbackDate.toLocaleDateString('en-US', {
          weekday: 'short',
          month: 'short',
          day: 'numeric'
        });
  } catch {
    return dateStr.slice(0, 10);
  }
}

export function toDatetimeLocalValue(isoString: string | null | undefined): string {
  if (!isoString) return '';
  const d = new Date(isoString);
  if (isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function formatTimeAgo(dateStr: string | null | undefined): string {
  if (!dateStr) return '';
  const diffMs = Date.now() - new Date(dateStr).getTime();
  const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
  if (diffHours < 1) return 'Just now';
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays === 1) return 'Yesterday';
  return `${diffDays}d ago`;
}

export function computeAge(
  birthday: string | null | undefined,
  deathday?: string | null
): number | null {
  if (!birthday) return null;
  try {
    const birth = new Date(`${birthday}T00:00:00`);
    const end = deathday ? new Date(`${deathday}T00:00:00`) : new Date();
    let age = end.getFullYear() - birth.getFullYear();
    const m = end.getMonth() - birth.getMonth();
    if (m < 0 || (m === 0 && end.getDate() < birth.getDate())) {
      age--;
    }
    return age >= 0 ? age : null;
  } catch {
    return null;
  }
}

export function isAirDateReleased(
  airDate: string | null | undefined,
  defaultWhenMissing = false
): boolean {
  if (!airDate) return defaultWhenMissing;
  return airDate <= todayIso();
}

export function getDaysUntilAirDate(airDate: string | null | undefined): number | null {
  if (!airDate) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const target = new Date(`${airDate.slice(0, 10)}T00:00:00`);
  if (isNaN(target.getTime())) return null;
  const diff = target.getTime() - today.getTime();
  const days = Math.ceil(diff / (1000 * 60 * 60 * 24));
  return days >= 0 ? days : null;
}

/** Short amount, e.g. "$910M" or "$1.2B". */
export function formatUsdCurrency(amount: number | null | undefined): string | null {
  if (!amount || amount <= 0) return null;
  return `$${formatCompact(amount)}`;
}

/** Format a watch duration, e.g. "45 min", "6 h 20 min" or "42 h". */
export function formatMinutes(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return hours >= 10 || rest === 0 ? `${Math.round(minutes / 60)} h` : `${hours} h ${rest} min`;
}

/** Short number for cards, e.g. "980" or "12.3K". */
export function formatCompact(value: number): string {
  // "8.3K", but "621K": the decimal of a large number only takes space
  const long = value >= 100_000 && value < 1_000_000;
  return value.toLocaleString('en-US', {
    notation: 'compact',
    maximumFractionDigits: long ? 0 : 1
  });
}

export const MONTH_NAMES = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');

/** Label for a statistics period, e.g. "2026-09" → "Sep 2026" and "2026-W42" → "W42 2026". */
export function formatPeriod(period: string): string {
  const [year, part] = period.split('-');
  if (!part) return year;
  return `${part.startsWith('W') ? part : MONTH_NAMES[Number(part) - 1]} ${year}`;
}

/** Compact duration for statistics, e.g. "95h 53m". */
export function formatHours(minutes: number): string {
  const rounded = Math.max(0, Math.round(minutes));
  const hours = Math.floor(rounded / 60);
  const rest = rounded % 60;
  if (hours === 0) return `${rest}m`;
  return rest === 0 ? `${hours.toLocaleString()}h` : `${hours.toLocaleString()}h ${rest}m`;
}

/** Release year; some board games are older than our calendar, e.g. "2200 BC". */
export function formatYear(year: number | null | undefined): string {
  if (year == null) return 'TBA';
  return year < 0 ? `${-year} BC` : String(year);
}
