import createClient from 'openapi-fetch';
import type { paths, components } from './schema';

/**
 * Type-safe API client configured for same-origin requests.
 * In development, Vite dev server proxies requests to backend http://localhost:8000.
 * In production, FastAPI serves the SPA from the same port.
 */
export const api = createClient<paths>({
  baseUrl: ''
});

// Re-export paths and components
export type { paths, components } from './schema';

// Convenience schema aliases
export type UserResponse = components['schemas']['UserResponse'];
export type UserSettingsResponse = components['schemas']['UserSettingsResponse'];
export type UserSettingsUpdate = components['schemas']['UserSettingsUpdate'];
export type LanesStatusResponse = components['schemas']['LanesStatusResponse'];
export type BackupHistoryResponse = components['schemas']['BackupHistoryResponse'];
export type EnqueueJobRequest = components['schemas']['EnqueueJobRequest'];
export type EnqueueJobResponse = components['schemas']['EnqueueJobResponse'];
export type AdminUserItem = components['schemas']['AdminUserItem'];
export type AdminUsersResponse = components['schemas']['AdminUsersResponse'];
export type AdminUserUpdate = components['schemas']['AdminUserUpdate'];
export type FailedJobItem = components['schemas']['FailedJobItem'];
export type JobFailuresResponse = components['schemas']['JobFailuresResponse'];
export type HealthResponse = components['schemas']['HealthResponse'];
export type CacheMetrics = components['schemas']['CacheMetrics'];
export type AnimeCardItem = components['schemas']['AnimeCardItem'];
export type AnimeCatalogResponse = components['schemas']['AnimeCatalogResponse'];
export type AnimeRecommendationItem = components['schemas']['AnimeRecommendationItem'];
export type AnimeRecommendationsResponse = components['schemas']['AnimeRecommendationsResponse'];
export type AnimeDetailResponse = components['schemas']['AnimeDetailResponse'];
export type AnimeTagItem = components['schemas']['AnimeTagItem'];
export type RelatedAnimeItem = components['schemas']['RelatedAnimeItem'];
export type IngestionRunItem = components['schemas']['IngestionRunItem'];
export type IngestionRunsResponse = components['schemas']['IngestionRunsResponse'];
export type ScreenCardItem = components['schemas']['ScreenCardItem'];
export type ScreenPageResponse = components['schemas']['ScreenPageResponse'];
export type ScreenRecommendationItem = components['schemas']['ScreenRecommendationItem'];
export type ScreenRecommendationsResponse = components['schemas']['ScreenRecommendationsResponse'];
export type ExternalRatingItem = components['schemas']['ExternalRatingItem'];
export type WatchProvidersResponse = components['schemas']['WatchProvidersResponse'];
export type MovieDetailResponse = components['schemas']['MovieDetailResponse'];
export type ShowDetailResponse = components['schemas']['ShowDetailResponse'];
export type ActorCreditItem = components['schemas']['ActorCreditItem'];
export type PersonDetailResponse = components['schemas']['PersonDetailResponse'];
export type SeasonSummaryItem = components['schemas']['SeasonSummaryItem'];
export type SeasonDetailResponse = components['schemas']['SeasonDetailResponse'];
export type EpisodeItem = components['schemas']['EpisodeItem'];
export type TmdbOverrideItem = components['schemas']['TmdbOverrideItem'];
export type TmdbOverrideCreate = components['schemas']['TmdbOverrideCreate'];
export type TmdbOverridesResponse = components['schemas']['TmdbOverridesResponse'];
export type LibraryEntryResponse = components['schemas']['LibraryEntryResponse'];
export type LibraryPageResponse = components['schemas']['LibraryPageResponse'];
export type LibraryTimeLeftResponse = components['schemas']['LibraryTimeLeftResponse'];
export type TimeLeftItem = components['schemas']['TimeLeftItem'];
export type LibraryQuickUpsertRequest = components['schemas']['LibraryQuickUpsertRequest'];
export type LibraryBulkActionRequest = components['schemas']['LibraryBulkActionRequest'];
export type ListBulkRemoveRequest = components['schemas']['ListBulkRemoveRequest'];
export type BulkActionResponse = components['schemas']['BulkActionResponse'];
export type WatchEventResponse = components['schemas']['WatchEventResponse'];
export type WatchEventsPageResponse = components['schemas']['WatchEventsPageResponse'];
export type RatingResponse = components['schemas']['RatingResponse'];
export type ListSummaryResponse = components['schemas']['ListSummaryResponse'];
export type ListItemResponse = components['schemas']['ListItemResponse'];
export type ListItemsPageResponse = components['schemas']['ListItemsPageResponse'];
export type MediaTrackingStateResponse = components['schemas']['MediaTrackingStateResponse'];
export type ImportRunResponse = components['schemas']['ImportRunResponse'];
export type ImportRunsListResponse = components['schemas']['ImportRunsListResponse'];
export type ImportCounts = components['schemas']['ImportCounts'];
export type ImportReport = components['schemas']['ImportReport'];
export type ImportDecisionEntry = components['schemas']['ImportDecisionEntry'];
export type ImdbPosterItem = components['schemas']['ImdbPosterItem'];
export type ImdbPostersResponse = components['schemas']['ImdbPostersResponse'];
export type AnimeTmdbComparisonResponse = components['schemas']['AnimeTmdbComparisonResponse'];
export type EpisodeRangeSpan = components['schemas']['EpisodeRangeSpan'];
export type TmdbShowComparisonItem = components['schemas']['TmdbShowComparisonItem'];
export type AnimeComparisonEntryItem = components['schemas']['AnimeComparisonEntryItem'];
export type TmdbSeasonComparisonItem = components['schemas']['TmdbSeasonComparisonItem'];
export type ComparisonShowMetadata = components['schemas']['ComparisonShowMetadata'];
export type ComparisonMainSeasonItem = components['schemas']['ComparisonMainSeasonItem'];
export type ComparisonSeasonPartItem = components['schemas']['ComparisonSeasonPartItem'];
export type ComparisonSpecialsSeason = components['schemas']['ComparisonSpecialsSeason'];
export type OtherRelatedAnimeEntry = components['schemas']['OtherRelatedAnimeEntry'];
export type AnimeFranchisePartItem = components['schemas']['AnimeFranchisePartItem'];
export type AnimeFranchiseCollection = components['schemas']['AnimeFranchiseCollection'];
export type TmdbEpisodeComparisonItem = components['schemas']['TmdbEpisodeComparisonItem'];
export type MappedEpisodeRef = components['schemas']['MappedEpisodeRef'];
export type CalendarReleaseItem = components['schemas']['CalendarReleaseItem'];
export type CalendarDayBucket = components['schemas']['CalendarDayBucket'];
export type CalendarResponse = components['schemas']['CalendarResponse'];
export type StatsResponse = components['schemas']['StatsResponse'];
export type WatchTimeTotals = components['schemas']['WatchTimeTotals'];
export type SectionWatchTime = components['schemas']['SectionWatchTime'];
export type TimePeriodBucket = components['schemas']['TimePeriodBucket'];
export type StatsBreakdowns = components['schemas']['StatsBreakdowns'];
export type BreakdownItem = components['schemas']['BreakdownItem'];
export type RatingsStats = components['schemas']['RatingsStats'];
export type RatingBucketItem = components['schemas']['RatingBucketItem'];
export type ProviderRatingComparison = components['schemas']['ProviderRatingComparison'];
export type SectionCompletionItem = components['schemas']['SectionCompletionItem'];
export type StreakAndHeatmapStats = components['schemas']['StreakAndHeatmapStats'];
export type HeatmapDayItem = components['schemas']['HeatmapDayItem'];
export type PeopleStats = components['schemas']['PeopleStats'];
export type PersonStatItem = components['schemas']['PersonStatItem'];
export type YearlyRecapStats = components['schemas']['YearlyRecapStats'];
export type RecapTopTitleItem = components['schemas']['RecapTopTitleItem'];
export type PeriodActivitySummary = components['schemas']['PeriodActivitySummary'];
export type ActivitySummaryStats = components['schemas']['ActivitySummaryStats'];
export type ScreenTimeDayBucket = components['schemas']['ScreenTimeDayBucket'];
export type ScreenTimeHourBucket = components['schemas']['ScreenTimeHourBucket'];
export type ScreenTimePeriodStats = components['schemas']['ScreenTimePeriodStats'];
export type ScreenTimeStats = components['schemas']['ScreenTimeStats'];
