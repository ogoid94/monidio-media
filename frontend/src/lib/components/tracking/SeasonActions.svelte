<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  /** The actions of a season's page: a button that shows the progress and marks the released
   * episodes, the user's score (default slot), and a menu with the rest. */
  export let noun = 'Season';
  export let total: number;
  export let released: number;
  /** Released episodes that are not watched yet. */
  export let left: number;
  export let watched: number;
  /** False when the number of episodes is not known, so there is no progress. */
  export let countKnown = true;
  export let busy = false;
  export let redditQuery: string;

  const dispatch = createEventDispatcher<{ mark: void; unwatch: void }>();
  const ITEM = 'menu-item border-transparent text-slate-200 hover:bg-white/[0.06] hover:text-white';
  const ICON = 'w-[18px] h-[18px] md:w-4 md:h-4 shrink-0 text-slate-400';

  let open = false;

  $: toCome = total - released;
  $: completed = total > 0 && watched >= total;
  $: percent = total > 0 ? Math.min(100, Math.round((watched / total) * 100)) : 0;

  function choose(action: 'mark' | 'unwatch') {
    open = false;
    dispatch(action);
  }
</script>

<div class="relative z-30 flex items-center gap-2.5">
  {#if countKnown && total > 0}
    <svelte:element
      this={left > 0 ? 'button' : 'div'}
      type={left > 0 ? 'button' : undefined}
      role={left > 0 ? undefined : 'status'}
      disabled={left > 0 && busy ? true : undefined}
      on:click={() => left > 0 && dispatch('mark')}
      class="season-progress"
      data-completed={completed || undefined}
      style="--progress: {percent}%"
    >
      <span class="inline-flex items-center gap-2">
        {#if completed}<Icon name="check" className="w-[18px] h-[18px] shrink-0" />{/if}
        <span>{watched} of {total}<span class="max-[359px]:hidden">{' watched'}</span></span>
      </span>
      {#if busy}
        <Icon name="loader" className="w-4 h-4 animate-spin" />
      {:else if left > 0}
        <span class="inline-flex items-center gap-1.5">
          <Icon name="check" className="w-4 h-4 shrink-0" />
          {toCome > 0 ? 'Mark aired' : 'Mark all'}
        </span>
      {:else if toCome > 0 && !completed}
        <span class="font-medium">{toCome} to come</span>
      {/if}
    </svelte:element>
  {/if}

  <slot />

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
      <Icon name="dots" className="w-5 h-5" />
    </button>

    {#if open}
      <Sheet title="More" role="menu" width={220} align="right" on:close={() => (open = false)}>
        {#if countKnown && completed && left === 0}
          <button type="button" role="menuitem" on:click={() => choose('mark')} class={ITEM}>
            <span class="flex items-center gap-2.5">
              <Icon name="history" className={ICON} />
              Watch {noun} Again
            </span>
          </button>
        {/if}
        <a
          href="https://www.google.com/search?q={encodeURIComponent(`${redditQuery} reddit`)}"
          target="_blank"
          rel="noopener noreferrer"
          role="menuitem"
          class={ITEM}
        >
          <span class="flex items-center gap-2.5">
            <Icon name="reddit" className="w-[18px] h-[18px] md:w-4 md:h-4 shrink-0 text-[#FF4500]" />
            Reddit Discussions
          </span>
        </a>
        {#if watched > 0}
          <ConfirmButton
            label="Unwatch {noun}"
            confirmLabel="Remove these watches?"
            on:confirm={() => choose('unwatch')}
            className="menu-item border-transparent font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300"
          />
        {/if}
      </Sheet>
    {/if}
  </div>
</div>
