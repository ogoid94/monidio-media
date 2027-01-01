<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';

  /** One season in a list: a link to its page, or a button that opens its parts when `href` is empty.
   * It shows a tick when it is watched; only a season in progress has a progress line. */
  /** Null for an entry that is not a numbered season. */
  export let number: number | null;
  export let name: string;
  export let year: string | null | undefined = null;
  export let posterUrl: string | null = null;
  export let href: string | null = null;
  export let expanded = false;
  export let current = false;
  export let watched = 0;
  export let total = 0;
  export let completed = false;
  export let note: string | null | undefined = null;
  export let you: number | null | undefined = null;
  /** One score of a site, such as "8.1" or "77%". */
  export let score: string | null = null;

  $: done = completed || (total > 0 && watched >= total);
  $: started = !done && total > 0 && watched > 0;
  $: episodes = started
    ? `${watched} of ${total} episodes`
    : total > 0
      ? `${total} ${total === 1 ? 'episode' : 'episodes'}`
      : 'Episodes';
</script>

<svelte:element
  this={href ? 'a' : 'button'}
  {href}
  type={href ? undefined : 'button'}
  aria-expanded={href ? undefined : expanded}
  on:click
  role={href ? undefined : 'button'}
  tabindex="0"
  class="season-row group"
>
  <div
    class="w-[58px] aspect-[2/3] rounded-[6px] overflow-hidden bg-[#181213] flex items-center justify-center text-xs text-slate-400 shrink-0"
  >
    {#if posterUrl}
      <img src={posterUrl} alt="" loading="lazy" class="w-full h-full object-cover" />
    {:else}
      {number === null ? '' : `S${number}`}
    {/if}
  </div>

  <div class="min-w-0 flex-1 space-y-0.5">
    <p
      class="text-base font-semibold line-clamp-2 transition-colors group-hover:text-accent-300 {current
        ? 'text-accent-300'
        : 'text-slate-100'}"
    >
      {name}{#if current}<span class="sr-only">{' '}(this page)</span>{/if}
    </p>
    <p class="text-sm md:text-xs text-slate-400">{[year, episodes].filter(Boolean).join(' · ')}</p>
    {#if you != null || score}
      <p class="text-sm md:text-xs font-semibold text-slate-400">
        {#if you != null}<span class="text-amber-400"><span class="sr-only">Your score</span> ★ {you}</span>{score ? ' · ' : ''}{/if}{score ?? ''}
      </p>
    {/if}
    {#if started}
      <div class="pt-1.5">
        <ProgressBar current={watched} {total} status="watching" showText={false} compact />
      </div>
    {/if}
    {#if note}
      <p class="text-xs text-amber-400">{note}</p>
    {/if}
  </div>

  <!-- The check is always last, so that all checks stand in one line; without one the arrow takes its place -->
  {#if !done || !href}
    <span class="flex justify-center shrink-0 {done ? '' : 'w-9'}">
      <Icon
        name={href ? 'chevron-right' : 'chevron-down'}
        className="w-4 h-4 text-slate-400 group-hover:text-accent-300 transition-transform {expanded
          ? 'rotate-180'
          : ''}"
      />
    </span>
  {/if}
  {#if done}
    <span class="season-done" title="Watched">
      <Icon name="check" className="w-5 h-5" />
      <span class="sr-only">Watched</span>
    </span>
  {/if}
</svelte:element>
