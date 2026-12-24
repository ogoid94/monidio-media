export const DEFAULT_WATCH_REGION = 'CH';

/** Countries offered in Settings for "Where to watch". */
const REGION_CODES = (
  'AR AT AU BE BG BR CA CH CL CO CR CY CZ DE DK EC EE EG ES FI FR GB GR HK HR HU ID IE IL IN IS IT ' +
  'JP KR LI LT LU LV MA MT MX MY NL NO NZ PE PH PL PT RO RS SA SE SG SI SK TH TR TW UA US UY VE ZA'
).split(' ');

export function regionName(code: string): string {
  try {
    return new Intl.DisplayNames(['en'], { type: 'region' }).of(code) ?? code;
  } catch {
    return code;
  }
}

export const WATCH_REGIONS = REGION_CODES.map((code) => ({ code, name: regionName(code) })).sort(
  (a, b) => a.name.localeCompare(b.name)
);
