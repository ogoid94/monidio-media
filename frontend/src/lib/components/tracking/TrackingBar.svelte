<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type MediaTrackingStateResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import { runAction } from '$lib/utils/action';
  import FollowToggle from './FollowToggle.svelte';
  import ListPicker from './ListPicker.svelte';
  import StatusPicker from './StatusPicker.svelte';

  /** Status, follow, lists and watch buttons at the top of a title's page. */
  export let mediaId: string;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let tracking: MediaTrackingStateResponse | null;
  export let isUnreleased = false;
  /** Used in error messages, e.g. "movie". */
  export let noun: string;
  export let canFollow = false;
  /** Watched as one item (a movie) instead of per episode. */
  export let single = false;
  /** The episode logged for a single-episode title. */
  export let singleEpisode: number | null = null;
  export let watchCount = 0;
  export let finished = false;
  export let markLabel = 'Mark All Watched';
  /** False when everything released is watched but more is coming. */
  export let canMark = true;

  const dispatch = createEventDispatcher<{ change: void }>();
  let marking = false;
  let unwatching = false;

  $: done = single ? watchCount > 0 : finished;

  async function mark() {
    marking = true;
    const request = single
      ? api.POST('/api/v1/watch-events', {
          body: { media_id: mediaId, episode_number: singleEpisode }
        })
      : api.POST('/api/v1/watch-events/pass', { body: { media_id: mediaId } });
    await runAction(request, `Could not mark the ${noun} as watched`);
    dispatch('change');
    marking = false;
  }

  async function unwatch() {
    unwatching = true;
    await runAction(
      api.POST('/api/v1/watch-events/unwatch', { body: { media_id: mediaId } }),
      'Could not remove the watches'
    );
    dispatch('change');
    unwatching = false;
  }
</script>

<div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
  <StatusPicker
    {mediaId}
    {tmdbId}
    {anilistId}
    status={tracking?.library_entry?.status ?? null}
    {isUnreleased}
    on:change={() => dispatch('change')}
  />
  {#if canFollow}
    <FollowToggle
      {mediaId}
      isFollowed={tracking?.library_entry?.is_followed ?? false}
      on:change={() => dispatch('change')}
    />
  {/if}
  <ListPicker
    {mediaId}
    listIds={tracking?.list_ids ?? []}
    isFavourite={tracking?.is_favourite ?? false}
    on:change={() => dispatch('change')}
  />

  {#if !isUnreleased}
    <div class="flex items-center gap-2 w-full sm:w-auto sm:ml-auto">
      {#if canMark}
        <button
          type="button"
          disabled={marking}
          on:click={mark}
          class="flex-1 sm:flex-initial {done ? 'glass-control' : 'btn-primary-action'}"
        >
          {#if marking}
            <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
            <span>Saving...</span>
          {:else if done}
            <span>{single ? `+ Rewatch (${watchCount}×)` : '+ Rewatch All'}</span>
          {:else}
            <Icon name="check" className="w-4 h-4 shrink-0" />
            <span>{single ? 'Mark Watched' : markLabel}</span>
          {/if}
        </button>
      {/if}
      {#if watchCount > 0}
        <ConfirmButton
          label={single ? 'Unwatch' : 'Unwatch All'}
          confirmLabel={!single
            ? 'Remove all watches?'
            : watchCount === 1
              ? 'Remove the watch?'
              : `Remove ${watchCount} watches?`}
          busy={unwatching}
          on:confirm={unwatch}
        />
      {/if}
    </div>
  {/if}
</div>
