<script lang="ts">
  import type { CalendarDayBucket } from '$lib/api';
  import { formatFullDayLabel } from '$lib/utils/calendarGrid';

  /** One day with its releases. `compact` is the shorter phone version. */
  export let day: CalendarDayBucket;
  export let compact = false;

  $: count = day.items?.length ?? 0;
</script>

<div
  class="glass-card p-4 space-y-3 {day.is_today
    ? 'border-indigo-400/50 bg-indigo-500/10 ring-1 ring-indigo-400/30'
    : ''}"
>
  <div
    class="flex items-center justify-between gap-2 {compact
      ? ''
      : 'border-b border-white/[0.07] pb-2.5'}"
  >
    <h3 class="text-sm font-bold text-white">{formatFullDayLabel(day.date)}</h3>
    <div class="flex items-center gap-2">
      {#if !compact && count > 0}
        <span class="text-xs font-mono text-slate-400">
          {count} {count === 1 ? 'release' : 'releases'}
        </span>
      {/if}
      {#if day.is_today}
        <span class="px-2 py-0.5 rounded-full bg-indigo-500 text-white text-[10px] font-bold">
          Today
        </span>
      {/if}
    </div>
  </div>
  {#if count === 0}
    <p class="text-xs text-slate-500 py-1">No releases scheduled.</p>
  {:else}
    <div class="space-y-2"><slot /></div>
  {/if}
</div>
