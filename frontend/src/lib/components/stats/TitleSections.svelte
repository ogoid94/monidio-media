<script lang="ts">
  import type { TitleSectionStats } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { KINDS, statusOptions } from '$lib/utils/media';

  /** Books, board games and video games, kept apart from watch time (S-14). */
  export let sections: TitleSectionStats[];

  const MAX_YEARS = 6;

  $: shown = sections.filter((s) => s.titles || s.events || s.average_rating != null);

  function years(section: TitleSectionStats) {
    const recent = [...(section.by_year ?? [])].reverse().slice(0, MAX_YEARS);
    const most = Math.max(1, ...recent.map((y) => y.count));
    return recent.map((y) => ({ ...y, percent: (y.count / most) * 100 }));
  }

  const finishedLabel = (section: TitleSectionStats) =>
    statusOptions(section.section).find((s) => s.id === 'completed')?.label ?? 'Finished';
</script>

{#if shown.length > 0}
  <div class="grid grid-cols-1 {shown.length > 1 ? 'md:grid-cols-2' : ''} {shown.length > 2 ? 'xl:grid-cols-3' : ''} gap-6">
    {#each shown as section (section.section)}
      {@const info = KINDS[section.section]}
      <div class="glass-card p-6 space-y-4">
        <div class="flex items-center gap-2">
          <Icon name={info.icon} className="w-4 h-4 text-indigo-400 shrink-0" />
          <h2 class="text-base font-bold text-white">{info.section}</h2>
        </div>

        <dl class="grid grid-cols-2 gap-2.5">
          {#each [
            { label: `${info.history.many} this year`, value: section.events_this_year ?? 0 },
            { label: `${info.history.many} in total`, value: section.events ?? 0 },
            {
              label: `titles ${finishedLabel(section).toLowerCase()}`,
              value: `${section.finished ?? 0} / ${section.titles ?? 0}`
            },
            section.hours_played != null
              ? { label: 'hours played', value: section.hours_played.toLocaleString() }
              : null,
            section.average_rating != null
              ? { label: 'average rating', value: `★ ${section.average_rating.toFixed(1)}` }
              : null
          ].filter((tile) => tile !== null) as tile (tile.label)}
            <div class="glass-inset p-3 flex flex-col-reverse justify-end">
              <dt class="text-[11px] text-slate-400">{tile.label}</dt>
              <dd class="text-sm font-bold text-white font-mono leading-tight">{tile.value}</dd>
            </div>
          {/each}
        </dl>

        {#if section.by_year?.length}
          <div class="space-y-1.5">
            <h3 class="text-[11px] text-slate-400 capitalize">{info.history.many} per year</h3>
            {#each years(section) as entry (entry.year)}
              <div class="flex items-center gap-3 text-xs font-mono">
                <span class="w-9 shrink-0 text-slate-400">{entry.year}</span>
                <span class="flex-1 h-2.5" aria-hidden="true">
                  <span
                    class="block h-full rounded-r bg-indigo-400"
                    style="width: {entry.percent}%"
                  ></span>
                </span>
                <span class="w-8 shrink-0 text-right font-bold text-white">{entry.count}</span>
              </div>
            {/each}
          </div>
        {/if}
      </div>
    {/each}
  </div>
{/if}
