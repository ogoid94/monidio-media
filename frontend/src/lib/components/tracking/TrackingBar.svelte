<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type MediaTrackingStateResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import { runAction } from '$lib/utils/action';
  import { KINDS, historyCount, isTitleKind, type MediaKind } from '$lib/utils/media';
  import FollowToggle from './FollowToggle.svelte';
  import ListPicker from './ListPicker.svelte';
  import OwnershipPicker from './OwnershipPicker.svelte';
  import StatusPicker from './StatusPicker.svelte';

  /** Status, follow, lists and watch buttons at the top of a title's page. */
  export let mediaId: string;
  export let kind: MediaKind;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let externalId: string | null = null;
  export let tracking: MediaTrackingStateResponse | null;
  export let isUnreleased = false;
  export let canFollow = false;
  /** Finished as one item (a movie or a book) instead of per episode. */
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

  $: words = KINDS[kind].history;
  $: done = single ? watchCount > 0 : finished;

  async function mark() {
    marking = true;
    const request = single
      ? api.POST('/api/v1/watch-events', {
          body: { media_id: mediaId, episode_number: singleEpisode }
        })
      : api.POST('/api/v1/watch-events/pass', { body: { media_id: mediaId } });
    await runAction(request, `Could not log the ${words.one}`);
    dispatch('change');
    marking = false;
  }

  async function unwatch() {
    unwatching = true;
    await runAction(
      api.POST('/api/v1/watch-events/unwatch', { body: { media_id: mediaId } }),
      `Could not remove the ${words.many}`
    );
    dispatch('change');
    unwatching = false;
  }
</script>

<div class="relative z-30 p-2.5 glass-inset tracking-bar flex flex-wrap items-center gap-2.5">
  <StatusPicker
    {mediaId}
    {kind}
    {tmdbId}
    {anilistId}
    {externalId}
    status={tracking?.library_entry?.status ?? null}
    {isUnreleased}
    on:change={() => dispatch('change')}
  />
  {#if isTitleKind(kind)}
    <OwnershipPicker
      {mediaId}
      ownership={tracking?.library_entry?.ownership ?? 'none'}
      on:change={() => dispatch('change')}
    />
  {/if}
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
    <div class="mark-row flex items-center gap-2 md:w-auto md:ml-auto">
      {#if canMark}
        <button
          type="button"
          disabled={marking}
          on:click={mark}
          class="flex-1 md:flex-initial {done ? 'glass-control' : 'btn-primary-action'}"
        >
          {#if marking}
            <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
            <span>Saving...</span>
          {:else if done}
            <span>{single ? `+ ${words.again} (${watchCount}×)` : `+ ${words.again} All`}</span>
          {:else}
            <Icon name="check" className="w-4 h-4 shrink-0" />
            <span>{single ? words.log : markLabel}</span>
          {/if}
        </button>
      {/if}
      {#if watchCount > 0}
        <ConfirmButton
          label={single ? words.remove : `${words.remove} All`}
          confirmLabel={!single
            ? `Remove all ${words.many}?`
            : watchCount === 1
              ? `Remove the ${words.one}?`
              : `Remove ${historyCount(kind, watchCount)}?`}
          busy={unwatching}
          on:confirm={unwatch}
        />
      {/if}
    </div>
  {/if}
</div>
