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
</script>

<a
  {href}
  class="p-3 rounded-[12px] border transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3 group {part.is_focal
    ? 'bg-indigo-500/15 border-indigo-400/45'
    : 'bg-white/[0.02] border-white/[0.07] hover:bg-white/[0.05] hover:border-white/15'}"
>
  <div class="space-y-0.5 min-w-0">
    <div class="flex items-center gap-2 flex-wrap">
      <span class="text-xs font-bold text-slate-100 group-hover:text-indigo-300 transition-colors">
        {part.part_label}
      </span>
      {#if part.display_title && part.display_title !== part.part_label}
        <span class="text-xs text-slate-400 truncate">· {part.display_title}</span>
      {/if}
      {#if part.is_focal}<span class="current-badge">Current</span>{/if}
    </div>
    <p class="text-[11px] text-slate-400 font-mono">{detail}</p>
    {#if total > 0 && watched > 0}
      <div class="pt-1 w-full max-w-[11rem] sm:w-56">
        <ProgressBar
          current={watched}
          {total}
          status={part.library_status === 'completed' || watched >= total ? 'completed' : 'watching'}
          showText
          compact
        />
      </div>
    {/if}
  </div>

  <div class="flex items-center gap-2 shrink-0 self-end sm:self-auto">
    <ScoreBadges small you={part.user_rating} mal={part.mal_score} anilist={part.anilist_score} />
    <span class="glass-control !h-7 !w-7 !px-0 text-slate-400 group-hover:text-indigo-300">
      <Icon name="chevron-right" className="w-3.5 h-3.5" />
    </span>
  </div>
</a>
