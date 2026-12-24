<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse } from '$lib/api';
  import { titleProgress } from '$lib/utils/cards';
  import { formatYear } from '$lib/utils/dates';
  import {
    LIBRARY_STATUS_DOT,
    formatLibraryStatus,
    hasEpisodes,
    kindLabel,
    mediaHref,
    tmdbImageUrl
  } from '$lib/utils/media';

  export let items: LibraryEntryResponse[];
  export let selectionMode = false;
  export let selectedIds: Record<string, boolean> = {};

  const dispatch = createEventDispatcher<{ toggleSelect: string }>();
</script>

<div class="glass-card overflow-x-auto">
  <table class="w-full text-left border-collapse text-xs">
    <thead>
      <tr class="border-b border-white/[0.08] text-[11px] uppercase tracking-wider text-slate-400">
        {#if selectionMode}
          <th class="py-3 pl-4 pr-2 w-8"></th>
        {/if}
        <th class="py-3 px-4 font-semibold">Title</th>
        <th class="py-3 px-3 font-semibold hidden sm:table-cell">Type</th>
        <th class="py-3 px-3 font-semibold hidden md:table-cell">Year</th>
        <th class="py-3 px-3 font-semibold">Progress</th>
        <th class="py-3 px-3 font-semibold">Rating</th>
        <th class="py-3 pl-3 pr-4 font-semibold">Status</th>
      </tr>
    </thead>
    <tbody class="divide-y divide-white/[0.06]">
      {#each items as item (item.media_id)}
        {@const href = mediaHref(item)}
        {@const poster = tmdbImageUrl(item.poster_path, 'w200')}
        <tr class="hover:bg-white/[0.03] transition-colors {selectedIds[item.media_id] ? 'bg-indigo-500/10' : ''}">
          {#if selectionMode}
            <td class="py-2.5 pl-4 pr-2">
              <input
                type="checkbox"
                checked={Boolean(selectedIds[item.media_id])}
                on:change={() => dispatch('toggleSelect', item.media_id)}
                aria-label="Select {item.title ?? 'item'}"
                class="rounded bg-[#080a12] border-white/25 text-indigo-500 focus:ring-0"
              />
            </td>
          {/if}
          <td class="py-2.5 px-4">
            <a {href} class="flex items-center gap-3 min-w-0 group">
              {#if poster}
                <img src={poster} alt="" class="w-8 h-11 rounded-[6px] object-cover border border-white/10 shrink-0" loading="lazy" />
              {:else}
                <div class="w-8 h-11 rounded-[6px] bg-[#080a12] border border-white/10 shrink-0"></div>
              {/if}
              <span class="font-semibold text-slate-100 group-hover:text-indigo-300 truncate max-w-[200px] sm:max-w-[300px]">
                {item.title ?? 'Untitled'}
              </span>
            </a>
          </td>
          <td class="py-2.5 px-3 text-slate-400 hidden sm:table-cell">{kindLabel(item.kind)}</td>
          <td class="py-2.5 px-3 font-mono text-slate-400 hidden md:table-cell">{item.release_year == null ? '—' : formatYear(item.release_year)}</td>
          <td class="py-2.5 px-3 font-mono text-slate-300 whitespace-nowrap">
            {#if hasEpisodes(item.kind)}
              {item.episodes_watched} / {item.total_episodes ?? '—'}
            {:else}
              {titleProgress(item) ?? '—'}
            {/if}
          </td>
          <td class="py-2.5 px-3 font-mono whitespace-nowrap">
            {#if item.title_rating != null}
              <span class="text-amber-400 font-semibold">★ {item.title_rating}</span>
            {:else}
              <span class="text-slate-500">—</span>
            {/if}
          </td>
          <td class="py-2.5 pl-3 pr-4 whitespace-nowrap">
            <span class="inline-flex items-center gap-1.5 text-slate-200">
              <span class="w-2 h-2 rounded-full {LIBRARY_STATUS_DOT[item.status] ?? 'bg-slate-400'}"></span>
              <span class="hidden sm:inline">{formatLibraryStatus(item.status, item.kind)}</span>
            </span>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>
