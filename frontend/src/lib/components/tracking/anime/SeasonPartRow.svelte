<script lang="ts">
  import type { ComparisonSeasonPartItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';

  export let part: ComparisonSeasonPartItem;
  export let href: string;
  export let detail: string;

  $: watched = part.episodes_watched ?? 0;
  $: total = part.episode_count ?? 0;
  $: score =
    part.mal_score != null
      ? part.mal_score.toFixed(1)
      : part.anilist_score != null
        ? `${part.anilist_score}%`
        : '';
  $: finished = part.library_status === 'completed' || (total > 0 && watched >= total);
</script>

<a
  {href}
  aria-current={part.is_focal ? 'true' : undefined}
  class="relative flex items-center gap-3 py-2.5 group"
>
  <div class="min-w-0 flex-1 space-y-1">
    <div class="flex items-baseline gap-2">
      <span
        class="text-sm font-semibold shrink-0 group-hover:text-accent-300 transition-colors {part.is_focal
          ? 'text-accent-300'
          : 'text-slate-100'}"
      >
        {part.part_label}
      </span>
      {#if part.display_title && part.display_title !== part.part_label}
        <span class="text-xs text-slate-400 truncate" title={part.display_title}>
          {part.display_title}
        </span>
      {/if}
    </div>
    <p class="text-xs text-slate-400">
      {detail}{#if part.user_rating != null}{' · '}<span class="font-semibold text-amber-400"><span class="sr-only">Your score</span> ★ {part.user_rating}</span>{/if}{score ? ` · ${score}` : ''}
    </p>
    {#if total > 0 && watched > 0 && !finished}
      <ProgressBar current={watched} {total} status="watching" compact />
    {/if}
  </div>
  {#if finished}
    <span class="season-done" title="Watched">
      <Icon name="check" className="w-5 h-5" />
      <span class="sr-only">Watched</span>
    </span>
  {:else}
    <span class="flex justify-center shrink-0 w-9">
      <Icon name="chevron-right" className="w-4 h-4 text-slate-400 group-hover:text-accent-300" />
    </span>
  {/if}
</a>
