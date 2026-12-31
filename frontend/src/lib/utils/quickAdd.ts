import { api } from '$lib/api';
import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
import { toast } from '$lib/stores/toast';
import { errorDetail } from './action';
import { formatLibraryStatus, type LibraryStatus, type MediaKind } from './media';

interface QuickAdd {
  kind: MediaKind;
  title: string;
  mediaId?: string | null;
  externalId?: string | null;
  tmdbId?: number | null;
  anilistId?: number | null;
}

/** Give a title from a list a status, adding it to the library if needed. Null when it failed. */
export async function quickAdd(
  item: QuickAdd,
  status: LibraryStatus
): Promise<{ status: string; mediaId: string } | null> {
  const { kind, title, mediaId, externalId, tmdbId, anilistId } = item;
  try {
    const { data, error, response } = await api.POST('/api/v1/library/quick', {
      body: {
        kind,
        media_id: mediaId ?? undefined,
        external_id: externalId ?? undefined,
        tmdb_id: kind !== 'anime' && tmdbId && tmdbId > 0 ? tmdbId : undefined,
        anilist_id: kind === 'anime' && anilistId && anilistId > 0 ? anilistId : undefined,
        status
      }
    });
    if (!response.ok || !data) {
      toast.error(errorDetail(error) ?? `Could not update "${title}" (${response.status})`);
      return null;
    }
    syncMediaStatusInDiscoverState({
      mediaId: data.media_id,
      tmdbId: data.tmdb_id,
      anilistId: data.anilist_id,
      externalId: data.external_id,
      kind,
      status: data.status
    });
    toast.success(`"${title}" → ${formatLibraryStatus(data.status, kind)}`);
    return { status: data.status, mediaId: data.media_id };
  } catch {
    toast.error(`Failed to update "${title}"`);
    return null;
  }
}
