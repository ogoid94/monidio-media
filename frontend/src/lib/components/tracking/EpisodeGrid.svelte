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
        class="glass-inset relative focus-within:z-30 p-3 flex flex-col justify-between gap-2.5 transition-all {count > 0
          ? '!border-emerald-400/35 !bg-emerald-500/[0.08]'
          : ''}"
      >
        <div class="flex items-center justify-between gap-1">
          <span class="text-xs font-mono font-bold text-slate-100">Ep {ep}</span>
          {#if count > 0}
            <span class="px-1.5 py-0.5 rounded-[6px] bg-emerald-500/20 border border-emerald-400/30 text-emerald-300 text-[10px] font-mono font-bold">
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
            class="flex-1 {count > 0
              ? 'glass-control !h-7 !px-2 !text-[11px]'
              : 'btn-primary-action !h-7 !px-2 !text-[11px]'}"
          >
            {busyEp === ep ? '...' : count > 0 ? '+ Rewatch' : 'Mark Watched'}
          </button>
          {#if count > 0}
            <button
              type="button"
              disabled={busyEp === ep}
              on:click={() => unwatchEpisode(ep)}
              aria-label="Unwatch episode {ep}"
              class="glass-control !h-7 !px-2 !text-[11px] !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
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
          compact={true}
          on:change={() => dispatch('updated')}
        />
      </div>
    {/each}
  </div>
</div>
