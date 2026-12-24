import { api, type LibraryEntryResponse } from '$lib/api';
import { toast } from '$lib/stores/toast';
import { epCode } from './episodes';

/** Mark the next episode of a title watched, with an Undo in the toast. */
export async function markNextWatched(
  item: LibraryEntryResponse,
  refresh: () => Promise<unknown>
): Promise<void> {
  const next = item.next_episode;
  if (!next) return;
  const name = `${item.title} ${epCode(next.season_number, next.episode_number)}`;
  try {
    const { data, response } = await api.POST('/api/v1/watch-events', {
      body: {
        media_id: item.media_id,
        season_number: next.season_number ?? undefined,
        episode_number: next.episode_number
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
            await refresh();
            toast.info(`Undid watch for ${name}`);
          } else {
            toast.error(`Could not undo watch (${undo.response.status})`);
          }
        }
      }
    });
    await refresh();
  } catch {
    toast.error(`Failed to mark ${item.title} watched`);
  }
}
