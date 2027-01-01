<script lang="ts">
  import type { ComparisonSeasonPartItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import ScoreBadges from './ScoreBadges.svelte';

  export let part: ComparisonSeasonPartItem;
  export let href: string;
  export let detail: string;

  $: watched = part.episodes_watched ?? 0;
  $: total = part.episode_count ?? 0;
  $: finished = part.library_status === 'completed' || (total > 0 && watched >= total);
</script>

<a
  {href}
  aria-current={part.is_focal ? 'true' : undefined}
  class="relative flex items-center gap-3 px-3.5 sm:px-4 py-3 group hover:bg-white/[0.04] transition-colors {part.is_focal
    ? 'bg-accent-500/10'
    : ''}"
>
  {#if part.is_focal}
    <span class="absolute inset-y-0 left-0 w-[3px] bg-accent-500" aria-hidden="true"></span>
  {/if}
  <div class="min-w-0 flex-1 space-y-1">
    <div class="flex items-baseline gap-2">
      <span
        class="text-sm font-bold shrink-0 text-slate-100 group-hover:text-accent-300 transition-colors"
      >
        {part.part_label}
      </span>
      {#if part.display_title && part.display_title !== part.part_label}
        <span class="text-xs text-slate-400 truncate" title={part.display_title}>
          {part.display_title}
        </span>
      {/if}
    </div>
    <div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
      <span class="text-xs text-slate-400">
        {detail}{#if finished}<span class="text-emerald-400 font-semibold">{' '}· Watched</span>{/if}
      </span>
      <span class="flex items-center gap-3.5">
        <ScoreBadges
          plain
          you={part.user_rating}
          mal={part.mal_score}
          anilist={part.anilist_score}
        />
      </span>
    </div>
    {#if total > 0 && watched > 0 && !finished}
      <div class="w-full max-w-[14rem]">
        <ProgressBar
          current={watched}
          {total}
          status="watching"
          showText
          compact
        />
      </div>
    {/if}
  </div>
  <Icon
    name="chevron-right"
    className="w-4 h-4 shrink-0 text-slate-500 group-hover:text-accent-300"
  />
</a>
