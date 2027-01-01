<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type MediaTrackingStateResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import { runAction } from '$lib/utils/action';
  import { KINDS, historyCount, isTitleKind, type MediaKind, type Ownership } from '$lib/utils/media';
  import ListPicker from './ListPicker.svelte';
  import StatusPicker from './StatusPicker.svelte';

  /** The actions of a title's page: its status, its lists, and a menu with the rest. */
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
  const ITEM =
    'menu-item border-transparent text-slate-200 hover:bg-white/[0.06] hover:text-white';
  const ICON = 'w-[18px] h-[18px] md:w-4 md:h-4 shrink-0 text-slate-400';
  const OWNED: { id: Ownership; label: string; icon: string }[] = [
    { id: 'owned', label: 'Owned', icon: 'library' },
    { id: 'wishlist', label: 'On Wishlist', icon: 'star' }
  ];

  let open = false;
  let busy = false;

  $: words = KINDS[kind].history;
  $: entry = tracking?.library_entry;
  $: followed = entry?.is_followed ?? false;
  $: ownership = entry?.ownership ?? 'none';
  $: canOwn = isTitleKind(kind);
  $: done = single ? watchCount > 0 : finished;
  $: showMark = !isUnreleased && canMark;
  $: showRemove = !isUnreleased && watchCount > 0;

  async function run(request: Parameters<typeof runAction>[0], failure: string) {
    open = false;
    busy = true;
    await runAction(request, failure);
    dispatch('change');
    busy = false;
  }

  const mark = () =>
    run(
      single
        ? api.POST('/api/v1/watch-events', {
            body: { media_id: mediaId, episode_number: singleEpisode }
          })
        : api.POST('/api/v1/watch-events/pass', { body: { media_id: mediaId } }),
      `Could not log the ${words.one}`
    );

  const unwatch = () =>
    run(
      api.POST('/api/v1/watch-events/unwatch', { body: { media_id: mediaId } }),
      `Could not remove the ${words.many}`
    );

  /** Following a title, and whether the user has a book, board game or video game (S-18). */
  const save = (change: { is_followed: boolean } | { ownership: Ownership }) =>
    run(api.PUT('/api/v1/library', { body: { media_id: mediaId, ...change } }), 'Could not save');
</script>

<div class="relative z-30 flex items-center gap-2.5">
  <StatusPicker
    {mediaId}
    {kind}
    {tmdbId}
    {anilistId}
    {externalId}
    status={entry?.status ?? null}
    {isUnreleased}
    count={single ? watchCount : 0}
    on:change={() => dispatch('change')}
  />
  <ListPicker
    {mediaId}
    listIds={tracking?.list_ids ?? []}
    isFavourite={tracking?.is_favourite ?? false}
    on:change={() => dispatch('change')}
  />

  {#if showMark || showRemove || canFollow || canOwn}
    <div class="relative {open ? 'z-40' : ''}">
      <button
        type="button"
        disabled={busy}
        on:click={() => (open = !open)}
        class="glass-control icon-action"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="More actions"
        title="More actions"
      >
        <Icon name={busy ? 'loader' : 'dots'} className="w-5 h-5 {busy ? 'animate-spin' : ''}" />
      </button>

      {#if open}
        <Sheet title="More" role="menu" width={220} align="right" on:close={() => (open = false)}>
          {#if showMark}
            <button type="button" role="menuitem" on:click={mark} class={ITEM}>
              <span class="flex items-center gap-2.5">
                <Icon name={done ? 'history' : 'check'} className={ICON} />
                {#if done}
                  {single ? `${words.again} (${watchCount}×)` : `${words.again} All`}
                {:else}
                  {single ? words.log : markLabel}
                {/if}
              </span>
            </button>
          {/if}
          {#if canFollow}
            <button
              type="button"
              role="menuitemcheckbox"
              aria-checked={followed}
              on:click={() => save({ is_followed: !followed })}
              class={ITEM}
            >
              <span class="flex items-center gap-2.5">
                <Icon name="bell" className={ICON} />
                {followed ? 'Following' : 'Follow'}
              </span>
              {#if followed}<Icon name="check" className="w-3.5 h-3.5 text-accent-300" />{/if}
            </button>
          {/if}
          {#if canOwn}
            {#each OWNED as option (option.id)}
              {@const on = ownership === option.id}
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={on}
                on:click={() => save({ ownership: on ? 'none' : option.id })}
                class={ITEM}
              >
                <span class="flex items-center gap-2.5">
                  <Icon name={option.icon} className={ICON} />
                  {option.label}
                </span>
                {#if on}<Icon name="check" className="w-3.5 h-3.5 text-accent-300" />{/if}
              </button>
            {/each}
          {/if}
          {#if showRemove}
            <ConfirmButton
              label={single ? words.remove : `${words.remove} All`}
              confirmLabel={!single
                ? `Remove all ${words.many}?`
                : watchCount === 1
                  ? `Remove the ${words.one}?`
                  : `Remove ${historyCount(kind, watchCount)}?`}
              on:confirm={unwatch}
              className="menu-item border-transparent font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300"
            />
          {/if}
        </Sheet>
      {/if}
    </div>
  {/if}
</div>
