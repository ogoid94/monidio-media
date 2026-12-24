import { api, type LibraryEntryResponse } from '$lib/api';
import { toast } from '$lib/stores/toast';
import { epCode } from './episodes';

interface QuickWatch {
  mediaId: string;
  title: string;
  seasonNumber?: number | null;
  episodeNumber?: number | null;
  /** Called after the watch is logged, and again after an undo. */
  onChange: (watched: boolean) => unknown;
}

/** Log a watch dated now, with an Undo in the toast. */
export async function quickWatch(item: QuickWatch): Promise<void> {
  const code = epCode(item.seasonNumber, item.episodeNumber);
  const name = code ? `${item.title} ${code}` : item.title;
  try {
    const { data, response } = await api.POST('/api/v1/watch-events', {
      body: {
        media_id: item.mediaId,
        season_number: item.seasonNumber,
        episode_number: item.episodeNumber
      }
    });
    if (!data) {
      toast.error(`Could not mark ${item.title} watched (${response.status})`);
      return;
    }
    toast.success(`Marked ${name} watched`, {
      durationMs: 5000,
      action: {
        label: 'Undo',
        onClick: async () => {
          const undo = await api.DELETE('/api/v1/watch-events/{event_id}', {
            params: { path: { event_id: data.id } }
          });
          if (undo.response.ok) {
            await item.onChange(false);
            toast.info(`Undid watch for ${name}`);
          } else {
            toast.error(`Could not undo watch (${undo.response.status})`);
          }
        }
      }
    });
    await item.onChange(true);
  } catch {
    toast.error(`Failed to mark ${item.title} watched`);
  }
}

/** Mark the next episode of a library title watched. */
export async function markNextWatched(
  item: LibraryEntryResponse,
  refresh: () => unknown
): Promise<void> {
  if (!item.next_episode) return;
  await quickWatch({
    mediaId: item.media_id,
    title: item.title ?? 'title',
    seasonNumber: item.next_episode.season_number,
    episodeNumber: item.next_episode.episode_number,
    onChange: refresh
  });
}
