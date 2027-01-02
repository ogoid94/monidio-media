/** An address from another service, only if it opens a website and not e.g. `javascript:`. */
export const webUrl = (url: string | null | undefined): string | null =>
  url && /^https?:\/\//i.test(url) ? url : null;
