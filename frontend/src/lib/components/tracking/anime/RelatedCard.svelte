<script lang="ts">
  import type { AnimeFranchisePartItem, OtherRelatedAnimeEntry } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';

  export let entry: AnimeFranchisePartItem | OtherRelatedAnimeEntry;

  $: current = 'is_current' in entry && entry.is_current;
  $: startYear = 'start_date' in entry ? entry.start_date?.slice(0, 4) : null;
  $: status = 'library_status' in entry ? entry.library_status : null;
  $: total = entry.episodes ?? 0;
  $: seen = 'episodes_watched' in entry ? (entry.episodes_watched ?? 0) : 0;
  // A watch can be stored for an episode AniList doesn't count, so never show more than the total
  $: watched = status === 'completed' && !seen ? total : Math.min(seen, total);
</script>

<a
  href="/anime/{entry.anilist_id}"
  class="glass-card-interactive  p-2.5 flex flex-col gap-2 group {current
    ? '!border-accent-400/50 ring-1 ring-accent-500/25'
    : 'hover:-translate-y-0.5'}"
>
  <div class="aspect-[2/3] rounded-[6px] bg-[#181213] overflow-hidden relative">
    {#if entry.cover_image}
      <img
        src={entry.cover_image}
        alt=""
        loading="lazy"
        class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
      />
    {:else}
      <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-400">
        No Cover
      </div>
    {/if}
    <div data-on-dark class="absolute top-1.5 left-1.5 flex flex-col items-start gap-1">
      <span
        class="px-1.5 py-0.5 squircle-sm bg-[#120e0f]/85 border border-white/15 text-[9px] font-bold text-slate-100 uppercase"
      >
        {entry.format ?? entry.relation_type}
      </span>
      {#if current}
        <span
          class="px-1.5 py-0.5 squircle-sm bg-accent-600 border border-white/25 text-white text-[9px] font-black uppercase"
        >
          Current
        </span>
      {/if}
    </div>
  </div>

  <div class="space-y-1 flex-1 flex flex-col justify-between">
    <p
      class="text-xs font-semibold text-slate-100 line-clamp-2 min-h-[2.75em] leading-snug group-hover:text-accent-300 transition-colors"
    >
      {entry.display_title}
    </p>
    {#if total > 0 && watched > 0}
      <div class="pt-1">
        <ProgressBar
          current={watched}
          {total}
          status={watched >= total ? 'completed' : (status ?? 'watching')}
          showText
          compact
        />
      </div>
    {/if}
    <div
      class="flex flex-wrap items-center justify-between gap-x-1 gap-y-0.5 text-[10px] text-slate-400 pt-1.5 border-t border-white/[0.07]"
    >
      <span class="whitespace-nowrap">{total ? `${total} ep` : (startYear ?? entry.relation_type)}</span>
      <div class="flex items-center gap-2 shrink-0">
        {#if entry.anilist_score != null}
          <span class="flex items-center gap-1 text-sky-300 font-semibold" title="AniList Score">
            <Icon name="anilist" className="w-3.5 h-3.5 shrink-0" />
            <span>{entry.anilist_score}%</span>
          </span>
        {/if}
        {#if entry.mal_score != null}
          <span class="flex items-center gap-1 text-amber-400 font-semibold" title="MAL Score">
            <Icon name="mal" className="w-3.5 h-3.5 shrink-0" />
            <span>{entry.mal_score.toFixed(2)}</span>
          </span>
        {/if}
      </div>
    </div>
  </div>
</a>
