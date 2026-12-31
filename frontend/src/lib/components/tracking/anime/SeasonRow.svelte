<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';

  /** One season: a link to its page, or a button that opens its parts when `href` is empty. */
  /** Null for an entry that is not a numbered season. */
  export let number: number | null;
  export let name: string;
  export let detail: string;
  export let posterUrl: string | null = null;
  export let href: string | null = null;
  export let expanded = false;
  export let current = false;
  export let watched = 0;
  export let total = 0;
  export let completed = false;
  export let note: string | null | undefined = null;
</script>

<svelte:element
  this={href ? 'a' : 'button'}
  {href}
  type={href ? undefined : 'button'}
  aria-expanded={href ? undefined : expanded}
  on:click
  role={href ? undefined : 'button'}
  tabindex="0"
  class="w-full p-3.5 sm:p-4 text-left flex items-center gap-3.5 group hover:bg-white/[0.03] transition-colors"
>
  <div
    class="w-12 h-[72px] rounded-[6px] overflow-hidden bg-black/40 border border-white/10 flex items-center justify-center text-[10px] text-slate-500 shrink-0"
  >
    {#if posterUrl}
      <img src={posterUrl} alt="" loading="lazy" class="w-full h-full object-cover" />
    {:else}
      {number === null ? '' : `S${number}`}
    {/if}
  </div>

  <div class="min-w-0 flex-1 flex flex-col sm:flex-row sm:items-center gap-x-6 gap-y-1.5">
    <div class="min-w-0 flex-1 space-y-1">
      <div class="flex items-center gap-2">
        <span
          class="text-sm sm:text-base font-bold text-slate-100 group-hover:text-accent-300 transition-colors truncate"
        >
          {name}
        </span>
        {#if current}<span class="current-badge shrink-0">Current</span>{/if}
      </div>
      <p class="text-xs text-slate-400">{detail}</p>
      {#if total > 0 && watched > 0}
        <div class="pt-0.5 w-full max-w-[14rem]">
          <ProgressBar
            current={watched}
            {total}
            status={completed || watched >= total ? 'completed' : 'watching'}
            showText
            compact
          />
        </div>
      {/if}
      {#if note}
        <p class="text-[11px] text-amber-400">{note}</p>
      {/if}
    </div>
    {#if $$slots.default}
      <div class="flex items-center gap-x-3.5 gap-y-1 flex-wrap shrink-0"><slot /></div>
    {/if}
  </div>

  <Icon
    name={href ? 'chevron-right' : 'chevron-down'}
    className="w-4 h-4 shrink-0 text-slate-500 group-hover:text-accent-300 transition-transform {expanded
      ? 'rotate-180'
      : ''}"
  />
</svelte:element>
