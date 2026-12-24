<script lang="ts">
  import type { StatsResponse } from '$lib/api';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import { formatHours } from '$lib/utils/dates';

  export let screenTime: StatsResponse['screen_time'];

  let range: '7d' | '30d' = '7d';

  function formatShortDateRange(startIso: string, endIso: string): string {
    const fmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' });
    const s = new Date(`${startIso}T00:00:00`);
    const e = new Date(`${endIso}T00:00:00`);
    if (isNaN(s.getTime()) || isNaN(e.getTime())) return `${startIso} – ${endIso}`;
    return `${fmt.format(s)} – ${fmt.format(e)}`;
  }

  function formatPeakWindow(
    startHour: number | null | undefined,
    endHour: number | null | undefined
  ): string {
    if (startHour == null || endHour == null) return '—';
    const pad = (h: number) => `${String(h).padStart(2, '0')}:00`;
    return `${pad(startHour)} – ${pad(endHour)}`;
  }

  function formatDelta(
    changePct: number | null | undefined,
    fromZero = false
  ): { text: string; toneClass: string } {
    if (changePct == null && fromZero) {
      return { text: 'Up from 0m', toneClass: 'text-emerald-400' };
    }
    if (!changePct) return { text: 'No change', toneClass: 'text-slate-400' };
    return {
      text: `${changePct > 0 ? '+' : ''}${changePct.toFixed(1)}% vs prev`,
      toneClass: changePct > 0 ? 'text-emerald-400' : 'text-rose-400'
    };
  }

  function isHourInPeakWindow(hour: number, start: number | null, end: number | null): boolean {
    if (start == null || end == null) return false;
    if (start < end) return hour >= start && hour < end;
    return hour >= start || hour < end;
  }

  $: period = range === '7d' ? screenTime.last_7_days : screenTime.last_30_days;
  $: days = period.daily_breakdown ?? [];
  $: hours = period.hourly_breakdown ?? [];
  $: maxDay = Math.max(1, ...days.map((d) => d.minutes));
  $: maxHour = Math.max(1, ...hours.map((h) => h.minutes));
  $: dailyAvgDelta = formatDelta(
    period.daily_average_change_pct,
    period.daily_average_minutes > 0 && period.previous_daily_average_minutes === 0
  );
  $: totalDelta = formatDelta(
    period.total_change_pct,
    period.total_minutes > 0 && period.previous_total_minutes === 0
  );
  $: wakingDelta = formatDelta(period.waking_hours_change_pct);
</script>

<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-bold text-white">Screen Time</h2>
      <span class="meta-chip font-mono !text-[11px] !py-0.5 text-slate-400">
        {formatShortDateRange(period.start_date, period.end_date)}
      </span>
    </div>

    <SegmentedTabs
      label="Screen time range"
      tabs={[
        { id: '7d', label: '7 Days' },
        { id: '30d', label: '30 Days' }
      ]}
      bind:value={range}
    />
  </div>

  <div class="grid grid-cols-2 md:grid-cols-6 lg:grid-cols-12 gap-3">
    <!-- 1. Daily Breakdown -->
    <div class="glass-inset p-4 col-span-2 order-first md:order-none md:col-span-3 lg:col-span-3 flex flex-col justify-between gap-3 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Daily Breakdown</span>
      {#if period.total_minutes === 0}
        <div class="flex-1 flex items-center justify-center text-xs text-slate-500 text-center">
          No screen time this period
        </div>
      {:else}
        <div class="space-y-1.5">
          <div class="h-14 flex items-end gap-1">
            {#each days as day (day.date)}
              {@const pct = day.minutes > 0 ? Math.max(12, Math.round((day.minutes / maxDay) * 100)) : 4}
              <div
                title={`${day.date} (${day.weekday}): ${formatHours(day.minutes)} (${day.event_count} ${day.event_count === 1 ? 'play' : 'plays'})`}
                class="flex-1 h-full flex items-end"
              >
                <div
                  style="height: {pct}%"
                  class="w-full rounded-t-[3px] transition-all {day.minutes > 0
                    ? 'bg-indigo-400/90'
                    : 'bg-slate-300/40 dark:bg-white/[0.06]'}"
                ></div>
              </div>
            {/each}
          </div>
          {#if range === '7d'}
            <div class="flex items-center gap-1 text-[9px] font-mono text-slate-500">
              {#each days as day (day.date)}
                <span class="flex-1 text-center truncate">{day.weekday.slice(0, 2)}</span>
              {/each}
            </div>
          {:else}
            <div class="flex items-center justify-between text-[9px] font-mono text-slate-500">
              <span>{period.start_date.slice(5)}</span>
              <span>{period.end_date.slice(5)}</span>
            </div>
          {/if}
        </div>
      {/if}
    </div>

    <!-- 2. Daily Average -->
    <div class="glass-inset p-4 col-span-1 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Daily Average</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {formatHours(Math.round(period.daily_average_minutes))}
      </div>
      <span class="text-[11px] font-medium {dailyAvgDelta.toneClass}">
        {dailyAvgDelta.text}
      </span>
    </div>

    <!-- 3. Peak Hours -->
    <div class="glass-inset p-4 col-span-2 order-first md:order-none md:col-span-6 lg:col-span-3 flex flex-col justify-between gap-3 min-h-[132px]">
      <div class="flex items-center justify-between gap-2">
        <span class="text-xs font-semibold text-slate-300">Peak Hours</span>
        {#if period.peak_hour_start != null}
          <span class="text-xs font-mono font-bold text-indigo-300">
            {formatPeakWindow(period.peak_hour_start, period.peak_hour_end)}
          </span>
        {/if}
      </div>
      {#if period.total_minutes === 0}
        <div class="flex-1 flex items-center justify-center text-xs text-slate-500 text-center">
          No screen time this period
        </div>
      {:else}
        <div class="space-y-1.5">
          <div class="h-14 flex items-end gap-[2px]">
            {#each hours as hb (hb.hour)}
              {@const pct = hb.minutes > 0 ? Math.max(12, Math.round((hb.minutes / maxHour) * 100)) : 5}
              {@const isPeak = isHourInPeakWindow(
                hb.hour,
                period.peak_hour_start ?? null,
                period.peak_hour_end ?? null
              )}
              <div
                title={`${String(hb.hour).padStart(2, '0')}:00 — ${formatHours(hb.minutes)} (${hb.event_count} ${hb.event_count === 1 ? 'play' : 'plays'})`}
                class="flex-1 h-full flex items-end"
              >
                <div
                  style="height: {pct}%"
                  class="w-full rounded-t-[2px] {hb.minutes > 0
                    ? isPeak
                      ? 'bg-emerald-400'
                      : 'bg-indigo-400/55'
                    : 'bg-slate-300/35 dark:bg-white/[0.05]'}"
                ></div>
              </div>
            {/each}
          </div>
          <div class="flex items-center justify-between text-[9px] font-mono text-slate-500">
            <span>00h</span>
            <span>06h</span>
            <span>12h</span>
            <span>18h</span>
            <span>23h</span>
          </div>
        </div>
      {/if}
    </div>

    <!-- 4. Total -->
    <div class="glass-inset p-4 col-span-1 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Total</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {formatHours(period.total_minutes)}
      </div>
      <span class="text-[11px] font-medium {totalDelta.toneClass}">
        {totalDelta.text}
      </span>
    </div>

    <!-- 5. Waking Hours -->
    <div class="glass-inset p-4 col-span-2 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Waking Hours</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {period.waking_hours_pct}%
      </div>
      <span class="text-[11px] font-medium {wakingDelta.toneClass}">
        {wakingDelta.text}
      </span>
    </div>
  </div>
</div>
