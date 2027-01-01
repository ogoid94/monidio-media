<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import RatingInput from './RatingInput.svelte';
  import RedditLink from './RedditLink.svelte';

  /** The user's score, Reddit, and watching again or removing the watches of an open episode. */
  export let mediaId: string;
  export let seasonNumber: number | null = null;
  export let episodeNumber: number;
  export let count = 0;
  export let rating: number | null = null;
  export let busy = false;
  export let redditQuery = '';
  /** Tells several entries behind one episode apart; they also get their own mark button. */
  export let name: string | null = null;

  const dispatch = createEventDispatcher<{ log: void; unwatch: void; rate: void }>();
</script>

<div class="flex flex-wrap items-center gap-2">
  {#if name}<span class="text-xs font-semibold text-slate-300 mr-1">{name}</span>{/if}
  <RatingInput
    {mediaId}
    {seasonNumber}
    {episodeNumber}
    {rating}
    small
    label={name ? `${name} Score` : 'Your Score'}
    on:change={() => dispatch('rate')}
  />
  {#if redditQuery}<RedditLink query={redditQuery} className="icon-action" />{/if}
  {#if count > 0}
    <button
      type="button"
      disabled={busy}
      on:click={() => dispatch('log')}
      class="glass-control !h-11 md:!h-10"
      title={`Watched ${count}×`}
    >
      Rewatch
    </button>
    <button
      type="button"
      disabled={busy}
      on:click={() => dispatch('unwatch')}
      class="glass-control !h-11 md:!h-10 !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
    >
      Unwatch
    </button>
  {:else if name}
    <button
      type="button"
      disabled={busy}
      on:click={() => dispatch('log')}
      class="btn-primary-action !h-11 md:!h-10"
    >
      <Icon name="check" className="w-4 h-4 shrink-0" />
      Mark Watched
    </button>
  {/if}
</div>
