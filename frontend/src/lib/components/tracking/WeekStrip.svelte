<script lang="ts">
  import type { CalendarResponse } from '$lib/api';
  import { formatCalendarBadge, formatFullDayLabel } from '$lib/utils/calendarGrid';
  import { kindLabel, mediaHref } from '$lib/utils/media';
  import TitleRow from './TitleRow.svelte';

  /** The next days in a row, with a dot for each release, and the releases of the chosen day. */
  export let days: NonNullable<CalendarResponse['days']>;

  const MAX_DOTS = 3;
  let chosen: string | null = null;

  // Starts at the first day with a release
  $: day =
    days.find((d) => d.date === chosen) ?? days.find((d) => d.items?.length) ?? days[0];

  const weekday = (iso: string) =>
    new Date(`${iso}T12:00:00Z`).toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' });

  function releases(count: number): string {
    return count === 0 ? 'no releases' : count === 1 ? '1 release' : `${count} releases`;
  }

  /** The number of the episode and its name, when it has a real one. */
  function detail(item: NonNullable<(typeof days)[number]['items']>[number]): string {
    if (item.kind === 'movie' || item.kind === 'game') return kindLabel(item.kind);
    const name = /^Episode \d+$/.test(item.episode_title ?? '') ? null : item.episode_title;
    return [formatCalendarBadge(item), name].filter(Boolean).join(' · ');
  }
</script>

<div class="week-strip" role="group" aria-label="Days">
  {#each days as d (d.date)}
    {@const count = d.items?.length ?? 0}
    <button
      type="button"
      aria-pressed={d.date === day.date}
      aria-label="{formatFullDayLabel(d.date)}, {releases(count)}"
      on:click={() => (chosen = d.date)}
    >
      <span class="text-xs font-medium">{weekday(d.date)}</span>
      <span class="text-base font-bold leading-tight">{Number(d.date.slice(8))}</span>
      <span class="flex h-1.5 gap-[3px]">
        {#each { length: Math.min(count, MAX_DOTS) } as _}
          <i class="w-[5px] h-[5px] rounded-full"></i>
        {/each}
      </span>
    </button>
  {/each}
</div>

<div>
  {#each day.items ?? [] as item (item.id)}
    <TitleRow href={mediaHref(item)} path={item.poster_path} kind={item.kind} title={item.title}>
      <p class="text-slate-400 mt-0.5 truncate">{detail(item)}</p>
    </TitleRow>
  {:else}
    <p class="text-xs text-slate-400 py-6 text-center">No releases on {formatFullDayLabel(day.date)}.</p>
  {/each}
</div>
