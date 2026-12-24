import { goto } from '$app/navigation';

/** Change filters in the address without adding a step to the browser history. Empty values are removed. */
export function setUrlParams(changes: Record<string, string | number | null>): void {
  const params = new URLSearchParams(window.location.search);
  for (const [name, value] of Object.entries(changes)) {
    if (value === null || value === '') params.delete(name);
    else params.set(name, String(value));
  }
  const search = params.size > 0 ? `?${params}` : '';
  if (search !== window.location.search) {
    void goto(search || window.location.pathname, {
      replaceState: true,
      noScroll: true,
      keepFocus: true
    });
  }
}

/** Number from the address, or null when it is missing or out of range. */
export function urlNumber(value: string | null, min: number, max: number): number | null {
  const number = Number(value || NaN);
  return number >= min && number <= max ? number : null;
}
