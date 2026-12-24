import { api, type LibraryEntryResponse } from '$lib/api';
import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
import { toast } from '$lib/stores/toast';
import { epCode } from './episodes';
import { KINDS, isTitleKind } from './media';

/** A title's library entry, to pass to `restoreEntry` when a change to its history is undone. */
export async function currentEntry(mediaId: string): Promise<LibraryEntryResponse | null> {
  const { data } = await api.GET('/api/v1/tracking/{media_id}', {
    params: { path: { media_id: mediaId } }
  });
  return data?.library_entry ?? null;
}

/**
 * Put a title's status and follow setting back. Logging or removing a watch can change them, and
 * removing the last watch of a movie, show or anime takes it out of the library.
 */
export async function restoreEntry(entry: LibraryEntryResponse | null): Promise<void> {
  if (!entry) return;
  const { response } = await api.PUT('/api/v1/library', {
    body: {
      media_id: entry.media_id,
      // Completed follows from the history itself; setting it would log new watches
      status: entry.status === 'completed' ? undefined : entry.status,
      is_followed: entry.is_followed
    }
  });
  if (!response.ok) toast.error(`Could not restore the status (${response.status})`);
}

interface QuickWatch {
  mediaId: string;
  title: string;
  /** The title's library entry before the watch, put back by an undo. */
  entry: LibraryEntryResponse | null;
  seasonNumber?: number | null;
  episodeNumber?: number | null;
  /** What the message says happened. */
  done?: string;
  /** Called after the watch is logged, and again after an undo. */
  onChange: (watched: boolean) => unknown;
}

/** Log a watch, read or play dated now, with an Undo in the toast. */
export async function quickWatch(item: QuickWatch): Promise<void> {
  const done = (item.done ?? 'Watched').toLowerCase();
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
      toast.error(`Could not mark ${item.title} ${done} (${response.status})`);
      return;
    }
    toast.success(`Marked ${name} ${done}`, {
      durationMs: 5000,
      action: {
        label: 'Undo',
        onClick: async () => {
          const undo = await api.DELETE('/api/v1/watch-events/{event_id}', {
            params: { path: { event_id: data.id } }
          });
          if (undo.response.ok) {
            await restoreEntry(item.entry);
            await item.onChange(false);
            toast.info(`${name} is no longer marked ${done}`);
          } else {
            toast.error(`Could not undo (${undo.response.status})`);
          }
        }
      }
    });
    await item.onChange(true);
  } catch {
    toast.error(`Failed to mark ${item.title} ${done}`);
  }
}

/** Mark the next episode of a library title watched, or a book, board game or video game finished. */
export async function markNextWatched(
  item: LibraryEntryResponse,
  refresh: () => unknown
): Promise<void> {
  if (!item.next_episode && !isTitleKind(item.kind)) return;
  await quickWatch({
    mediaId: item.media_id,
    title: item.title ?? 'title',
    entry: item,
    seasonNumber: item.next_episode?.season_number,
    episodeNumber: item.next_episode?.episode_number,
    done: KINDS[item.kind].history.done,
    onChange: async (watched) => {
      if (isTitleKind(item.kind)) {
        // A board game stays "Playing" after a play
        const status = watched && item.kind !== 'boardgame' ? 'completed' : item.status;
        syncMediaStatusInDiscoverState({ kind: item.kind, externalId: item.external_id, status });
      }
      await refresh();
    }
  });
}
