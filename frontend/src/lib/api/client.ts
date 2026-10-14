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
export type HealthResponse = components['schemas']['HealthResponse'];
export type CacheMetrics = components['schemas']['CacheMetrics'];
export type AnimeCardItem = components['schemas']['AnimeCardItem'];
export type AnimeCatalogResponse = components['schemas']['AnimeCatalogResponse'];
export type AnimeDetailResponse = components['schemas']['AnimeDetailResponse'];
export type AnimeTagItem = components['schemas']['AnimeTagItem'];
export type RelatedAnimeItem = components['schemas']['RelatedAnimeItem'];
export type IngestionRunItem = components['schemas']['IngestionRunItem'];
export type IngestionRunsResponse = components['schemas']['IngestionRunsResponse'];
