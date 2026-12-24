<script lang="ts">
  import type { HeatmapDayItem } from '$lib/api';
  import { MONTH_NAMES } from '$lib/utils/dates';

  export let days: HeatmapDayItem[] = [];

  function heatmapColorClass(day: HeatmapDayItem | null): string {
    if (!day) return 'opacity-0 pointer-events-none';
    if (day.event_count <= 0)
      return 'bg-slate-200/80 dark:bg-white/[0.04] border-slate-300/60 dark:border-white/[0.06]';
    if (day.minutes >= 180 || day.event_count >= 6)
      return 'bg-emerald-400 border-emerald-300/60';
    if (day.minutes >= 90 || day.event_count >= 3) return 'bg-emerald-500/85 border-emerald-400/50';
    if (day.minutes >= 40 || day.event_count >= 2) return 'bg-emerald-600/70 border-emerald-500/40';
    return 'bg-emerald-800/70 border-emerald-700/40';
  }

  $: heatmapWeeks = ((): Array<{ monthLabel: string; days: Array<HeatmapDayItem | null> }> => {
    const raw = days;
    if (raw.length === 0) return [];
    const firstDate = new Date(`${raw[0].date}T00:00:00Z`);
    const leadingBlanks = isNaN(firstDate.getTime()) ? 0 : firstDate.getUTCDay();
    const padded: Array<HeatmapDayItem | null> = [
      ...Array<null>(leadingBlanks).fill(null),
      ...raw
    ];
    const cols: Array<{ monthLabel: string; days: Array<HeatmapDayItem | null> }> = [];
    let lastMonth = -1;
    for (let i = 0; i < padded.length; i += 7) {
      const slice = padded.slice(i, i + 7);
      while (slice.length < 7) slice.push(null);
      const firstReal = slice.find((d): d is HeatmapDayItem => d !== null);
      let monthLabel = '';
      if (firstReal) {
        const m = Number(firstReal.date.slice(5, 7)) - 1;
        if (m !== lastMonth && m >= 0 && m < 12) {
          monthLabel = MONTH_NAMES[m];
          lastMonth = m;
        }
      }
      cols.push({ monthLabel, days: slice });
    }
    return cols;
  })();
</script>

<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
    <h2 class="text-base font-bold text-white">Activity Heatmap (Last 365 Days)</h2>
    <div class="flex items-center gap-1.5 text-[11px] text-slate-400">
      <span>Less</span>
      <span class="w-3 h-3 rounded-[2px] bg-slate-200/80 dark:bg-white/[0.04] border border-slate-300/60 dark:border-white/[0.06] inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-800/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-600/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-500/85 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-400 inline-block"></span>
      <span>More</span>
    </div>
  </div>
  <div class="overflow-x-auto pb-1 select-none">
    <div class="inline-flex gap-2 min-w-[680px]">
      <div class="flex flex-col justify-between pt-5 pb-0.5 text-[10px] font-mono text-slate-500 shrink-0 select-none">
        <span></span>
        <span>Mon</span>
        <span></span>
        <span>Wed</span>
        <span></span>
        <span>Fri</span>
        <span></span>
      </div>
      <div class="flex gap-1">
        {#each heatmapWeeks as col, cIdx (cIdx)}
          <div class="flex flex-col gap-1">
            <span class="h-4 text-[10px] font-mono text-slate-400 leading-none whitespace-nowrap">
              {col.monthLabel}
            </span>
            {#each col.days as day, rIdx (day?.date ?? `${cIdx}-${rIdx}`)}
              {#if day}
                <div
                  title={`${day.date}: ${day.event_count} ${day.event_count === 1 ? 'play' : 'plays'} (${day.minutes} min)`}
                  class="w-3 h-3 rounded-[3px] border {heatmapColorClass(day)}"
                ></div>
              {:else}
                <div class="w-3 h-3 {heatmapColorClass(null)}" aria-hidden="true"></div>
              {/if}
            {/each}
          </div>
        {/each}
      </div>
    </div>
  </div>
</div>
