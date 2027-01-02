import createClient from 'openapi-fetch';
import type { paths, components } from './schema';
import { toast } from '$lib/stores/toast';

/**
 * Type-safe API client configured for same-origin requests.
 * In development, Vite dev server proxies requests to backend http://localhost:8000.
 * In production, FastAPI serves the SPA from the same port.
 */
export const api = createClient<paths>({
  baseUrl: ''
});

// An expired Cloudflare Access login redirects API calls to another site, which the browser reports
// as a network error. Reloading opens the login page; an installed app has no reload button.
let lostToast: number | null = null;

function setReachable(reachable: boolean): void {
  if (reachable && lostToast !== null) {
    toast.dismiss(lostToast);
    lostToast = null;
  } else if (!reachable && lostToast === null) {
    lostToast = toast.error("Can't reach the server. Check your connection or sign in again.", {
      durationMs: 0,
      action: { label: 'Reload', onClick: () => window.location.reload() }
    });
  }
}

const UNREACHABLE = 'X-Unreachable';

api.use({
  onResponse: ({ response }) => {
    if (!response.headers.has(UNREACHABLE)) setReachable(response.status !== 401);
  },
  // Without an answer, requests end like with an error of the server instead of throwing. So every
  // page handles both in the same place, and none is left loading.
  onError: () => {
    setReachable(false);
    return Response.json(
      { detail: "Can't reach the server." },
      { status: 503, headers: { [UNREACHABLE]: '1' } }
    );
  }
});

// Re-export paths and components
export type { paths, components } from './schema';

// Short names for the schemas the app uses
export type UserResponse = components['schemas']['UserResponse'];
export type LanesStatusResponse = components['schemas']['LanesStatusResponse'];
export type LatestRunsResponse = components['schemas']['LatestRunsResponse'];
export type BackupHistoryResponse = components['schemas']['BackupHistoryResponse'];
export type ApiKeyItem = components['schemas']['ApiKeyItem'];
export type AdminUserItem = components['schemas']['AdminUserItem'];
export type JobFailuresResponse = components['schemas']['JobFailuresResponse'];
export type CacheMetrics = components['schemas']['CacheMetrics'];
export type AnimeCardItem = components['schemas']['AnimeCardItem'];
export type AnimeRecommendationItem = components['schemas']['AnimeRecommendationItem'];
export type AnimeDetailResponse = components['schemas']['AnimeDetailResponse'];
export type IngestionRunsResponse = components['schemas']['IngestionRunsResponse'];
export type ScreenCardItem = components['schemas']['ScreenCardItem'];
export type ScreenRecommendationItem = components['schemas']['ScreenRecommendationItem'];
export type ExternalRatingItem = components['schemas']['ExternalRatingItem'];
export type MovieDetailResponse = components['schemas']['MovieDetailResponse'];
export type ShowDetailResponse = components['schemas']['ShowDetailResponse'];
export type ActorCreditItem = components['schemas']['ActorCreditItem'];
export type PersonDetailResponse = components['schemas']['PersonDetailResponse'];
export type SeasonDetailResponse = components['schemas']['SeasonDetailResponse'];
export type EpisodeItem = components['schemas']['EpisodeItem'];
export type TmdbOverrideItem = components['schemas']['TmdbOverrideItem'];
export type LibraryStatusSummary = components['schemas']['LibraryStatusSummary'];
export type LibraryEntryResponse = components['schemas']['LibraryEntryResponse'];
export type LibraryTimeLeftResponse = components['schemas']['LibraryTimeLeftResponse'];
export type TimeLeftItem = components['schemas']['TimeLeftItem'];
export type TitleCardItem = components['schemas']['TitleCardItem'];
export type BookDetailResponse = components['schemas']['BookDetailResponse'];
export type BoardGameCreate = components['schemas']['BoardGameCreate'];
export type BoardGameDetailResponse = components['schemas']['BoardGameDetailResponse'];
export type BoardGameSubdomain = components['schemas']['Subdomain'];
export type GameDetailResponse = components['schemas']['GameDetailResponse'];
export type GameFiltersResponse = components['schemas']['GameFiltersResponse'];
export type TitleSectionStats = components['schemas']['TitleSectionStats'];
export type WatchEventResponse = components['schemas']['WatchEventResponse'];
export type ListSummaryResponse = components['schemas']['ListSummaryResponse'];
export type ListItemResponse = components['schemas']['ListItemResponse'];
export type MediaTrackingStateResponse = components['schemas']['MediaTrackingStateResponse'];
export type ConnectionResponse = components['schemas']['ConnectionResponse'];
export type ImportRunResponse = components['schemas']['ImportRunResponse'];
export type AnimeTmdbComparisonResponse = components['schemas']['AnimeTmdbComparisonResponse'];
export type EpisodeRangeSpan = components['schemas']['EpisodeRangeSpan'];
export type ComparisonSeasonPartItem = components['schemas']['ComparisonSeasonPartItem'];
export type TmdbEpisodeComparisonItem = components['schemas']['TmdbEpisodeComparisonItem'];
export type MappedEpisodeRef = components['schemas']['MappedEpisodeRef'];
export type CalendarReleaseItem = components['schemas']['CalendarReleaseItem'];
export type CalendarDayBucket = components['schemas']['CalendarDayBucket'];
export type CalendarResponse = components['schemas']['CalendarResponse'];
export type StatsResponse = components['schemas']['StatsResponse'];
export type BreakdownItem = components['schemas']['BreakdownItem'];
export type HeatmapDayItem = components['schemas']['HeatmapDayItem'];
export type ScreenTimePeriodStats = components['schemas']['ScreenTimePeriodStats'];
export type AnimeFranchisePartItem = components['schemas']['AnimeFranchisePartItem'];
export type OtherRelatedAnimeEntry = components['schemas']['OtherRelatedAnimeEntry'];
