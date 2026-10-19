<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import RatingInput from './RatingInput.svelte';

  export let mediaId: string;
  export let seasonNumber: number | null = null;
  export let totalEpisodes: number;
  export let watchedCounts: Record<number, number> = {};
  export let episodeRatings: Record<number, number> = {};

  const dispatch = createEventDispatcher<{ updated: void }>();
  let busyEp: number | null = null;
  let errorMsg: string | null = null;

  $: episodes = Array.from({ length: Math.max(0, totalEpisodes) }, (_, i) => i + 1);

  async function logEpisodeWatch(epNum: number) {
    busyEp = epNum;
    errorMsg = null;
    try {
      const { response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: mediaId,
          season_number: seasonNumber,
          episode_number: epNum
        }
      });
      if (!response.ok) {
        errorMsg = `Failed to log episode ${epNum} (${response.status}).`;
        return;
      }
      dispatch('updated');
    } catch {
      errorMsg = 'Network error while logging watch event.';
    } finally {
      busyEp = null;
    }
  }

  async function unwatchEpisode(epNum: number) {
    busyEp = epNum;
    errorMsg = null;
    try {
      const { response } = await api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: mediaId,
          season_number: seasonNumber,
          episode_number: epNum
        }
      });
      if (!response.ok) {
        errorMsg = `Failed to unwatch episode ${epNum} (${response.status}).`;
        return;
      }
      dispatch('updated');
    } catch {
      errorMsg = 'Network error while unwatching episode.';
    } finally {
      busyEp = null;
    }
  }
</script>

<div class="space-y-3" role="region" aria-label="Episode progress grid">
  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
  <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2.5">
    {#each episodes as ep (ep)}
      {@const count = watchedCounts[ep] ?? 0}
      <div
        class="p-2.5 rounded-xl border flex flex-col justify-between gap-2 transition-colors {count > 0
          ? 'bg-emerald-950/25 border-emerald-700/50'
          : 'bg-neutral-950 border-neutral-800'}"
      >
        <div class="flex items-center justify-between gap-1">
          <span class="text-xs font-semibold text-neutral-200">Ep {ep}</span>
          {#if count > 0}
            <span class="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[10px] font-bold">
              {count === 1 ? 'Watched' : `${count}×`}
            </span>
          {/if}
        </div>

        <div class="flex items-center gap-1.5">
          <button
            type="button"
            disabled={busyEp === ep}
            on:click={() => logEpisodeWatch(ep)}
            aria-label="Log watch for episode {ep}"
            class="flex-1 py-1 rounded-lg text-[11px] font-semibold transition-colors {count > 0
              ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200'
              : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
          >
            {busyEp === ep ? '...' : count > 0 ? '+ Rewatch' : 'Mark Watched'}
          </button>
          {#if count > 0}
            <button
              type="button"
              disabled={busyEp === ep}
              on:click={() => unwatchEpisode(ep)}
              aria-label="Unwatch episode {ep}"
              class="px-2 py-1 rounded-lg text-[11px] font-semibold bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-rose-300 transition-colors"
            >
              Unwatch
            </button>
          {/if}
        </div>

        <RatingInput
          {mediaId}
          {seasonNumber}
          episodeNumber={ep}
          rating={episodeRatings[ep] ?? null}
          label="Rate"
          on:change={() => dispatch('updated')}
        />
      </div>
    {/each}
  </div>
</div>
