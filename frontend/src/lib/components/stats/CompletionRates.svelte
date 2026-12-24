<script lang="ts">
  import type { StatsResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let items: NonNullable<StatsResponse['completion']> = [];

  const SCOPES: Record<string, { label: string; icon: string }> = {
    all: { label: 'Entire Library', icon: 'library' },
    movie: { label: 'Movies', icon: 'movies' },
    tv: { label: 'TV Shows', icon: 'tv' },
    anime: { label: 'Anime', icon: 'anime' }
  };
  const STATUSES = [
    { key: 'completed', label: 'Completed', color: 'bg-emerald-400' },
    { key: 'watching', label: 'Watching', color: 'bg-amber-400' },
    { key: 'plan_to_watch', label: 'Plan', color: 'bg-sky-400' },
    { key: 'dropped', label: 'Dropped', color: 'bg-rose-400' }
  ] as const;
</script>

<div class="glass-card p-6 space-y-4">
  <h2 class="text-base font-bold text-white">Completion &amp; Drop Rates</h2>
  <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
    {#each items as item (item.scope)}
      {@const scope = SCOPES[item.scope] ?? { label: item.scope, icon: 'library' }}
      <div class="glass-inset p-4 space-y-3.5">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <Icon name={scope.icon} className="w-4 h-4 text-indigo-400 shrink-0" />
            <span class="text-xs font-bold uppercase tracking-wider text-white truncate">
              {scope.label}
            </span>
          </div>
          <span class="meta-chip !px-2 !py-0.5 !text-[10px] font-mono shrink-0">
            {item.total} {item.total === 1 ? 'title' : 'titles'}
          </span>
        </div>

        <div
          class="h-2.5 w-full rounded-full overflow-hidden flex bg-slate-200/80 dark:bg-white/[0.06]"
          aria-hidden="true"
        >
          {#each STATUSES as status (status.key)}
            {#if item[status.key] > 0}
              <div
                style="width: {(item[status.key] / item.total) * 100}%"
                title="{status.label}: {item[status.key]}"
                class="h-full {status.color}"
              ></div>
            {/if}
          {/each}
        </div>

        <div class="grid grid-cols-2 gap-3 pt-0.5">
          {#each [{ label: 'Completion', rate: item.completion_rate, tone: 'text-emerald-400' }, { label: 'Drop', rate: item.drop_rate, tone: 'text-rose-400' }] as rate (rate.label)}
            <div>
              <div class="text-[10px] uppercase tracking-wider text-slate-400">{rate.label}</div>
              <div class="text-lg font-extrabold font-mono leading-tight mt-0.5 {rate.tone}">
                {rate.rate}%
              </div>
            </div>
          {/each}
        </div>

        <div class="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] pt-2.5 border-t border-white/[0.07]">
          {#each STATUSES as status (status.key)}
            <div class="flex items-center justify-between gap-1.5">
              <span class="inline-flex items-center gap-1.5 text-slate-300">
                <span class="w-2 h-2 rounded-full shrink-0 {status.color}"></span>
                <span>{status.label}</span>
              </span>
              <span class="font-mono font-bold text-white">{item[status.key]}</span>
            </div>
          {/each}
        </div>
      </div>
    {/each}
  </div>
</div>
