<script lang="ts">
  import { onMount } from 'svelte';
  import type { ScreenCardItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { featuredOnTop } from '$lib/stores/ui';
  import { formatIsoDateLong } from '$lib/utils/dates';
  import {
    KINDS,
    formatLibraryStatus,
    mediaHref,
    tmdbImageUrl,
    type LibraryStatus
  } from '$lib/utils/media';
  import { quickAdd } from '$lib/utils/quickAdd';
  import Cover from './Cover.svelte';

  /** The big title at the top of Home. Without one (still loading) it only keeps its place. */
  export let item: ScreenCardItem | null;
  /** After a status was saved, so the shelves below can show it too. */
  export let onSaved: (tmdbId: number, status: string) => void = () => {};

  let saving: LibraryStatus | null = null;

  $: status = item?.library_status ?? null;
  $: href = item ? mediaHref(item) : '#';
  $: backdropUrl = tmdbImageUrl(item?.backdrop_path, 'w1280');
  $: facts = item
    ? [
        formatIsoDateLong(item.release_date) ?? item.release_year?.toString(),
        item.genres?.slice(0, 3).join(', ')
      ].filter(Boolean)
    : [];
  // A show is finished episode by episode, on its own page
  $: canFinish = item?.kind === 'movie' && !item.is_unreleased && status !== 'completed';

  // The page header is see-through while this is behind it
  onMount(() => {
    featuredOnTop.set(true);
    return () => featuredOnTop.set(false);
  });

  async function save(next: LibraryStatus) {
    if (!item || saving) return;
    saving = next;
    const saved = await quickAdd({ kind: item.kind, title: item.title, tmdbId: item.tmdb_id }, next);
    if (saved && item) onSaved(item.tmdb_id, saved.status);
    saving = null;
  }
</script>

<div class="relative min-h-[318px] flex items-end">
  <div
    class="pointer-events-none absolute -top-24 -bottom-10 left-1/2 w-screen -translate-x-1/2 overflow-hidden"
    aria-hidden="true"
  >
    {#if backdropUrl}
      <img
        src={backdropUrl}
        alt=""
        referrerpolicy="no-referrer"
        class="w-full h-full object-cover object-[center_25%] opacity-60"
      />
    {/if}
    <div
      class="absolute inset-0"
      style="background: linear-gradient(180deg, transparent 0%, var(--hero-fade-end) 45%, var(--canvas-bg) 97%), linear-gradient(90deg, var(--hero-fade-mid) 0%, transparent 60%);"
    ></div>
  </div>

  {#if item}
    <div class="relative flex items-end gap-9 pt-6 min-w-0">
      <a {href} tabindex="-1" aria-hidden="true" class="shrink-0">
        <Cover
          path={item.poster_path}
          kind={item.kind}
          size="w500"
          className="w-[170px] h-[255px] rounded-[6px] !border-0 poster-shadow"
        />
      </a>

      <div class="min-w-0 space-y-3.5">
        <p class="text-base font-semibold text-white">Trending this week</p>
        <h1
          class="font-black text-white tracking-tight leading-[0.95] line-clamp-3 pb-1 {item.title
            .length > 28
            ? 'text-5xl'
            : 'text-5xl xl:text-[68px]'}"
          style="font-stretch: 118%;"
        >
          <a {href}>{item.title}</a>
        </h1>
        {#if facts.length > 0}
          <p class="text-base text-slate-200">{facts.join(' · ')}</p>
        {/if}

        <div class="flex flex-wrap items-center gap-3 pt-1">
          {#if canFinish}
            <button
              type="button"
              disabled={saving !== null}
              on:click={() => save('completed')}
              class="btn-primary-action !h-12 !px-5 !text-base"
            >
              <Icon
                name={saving === 'completed' ? 'loader' : 'check'}
                className="w-5 h-5 {saving === 'completed' ? 'animate-spin' : ''}"
              />
              {KINDS.movie.history.log}
            </button>
          {/if}
          {#if status}
            <a {href} class="glass-control !h-12 !px-5 !text-base">
              {formatLibraryStatus(status, item.kind)}
              <Icon name="chevron-right" className="w-5 h-5" />
            </a>
          {:else}
            <button
              type="button"
              disabled={saving !== null}
              on:click={() => save('plan_to_watch')}
              class="{canFinish ? 'glass-control' : 'btn-primary-action'} !h-12 !px-5 !text-base"
            >
              <Icon
                name={saving === 'plan_to_watch' ? 'loader' : 'plus'}
                className="w-5 h-5 {saving === 'plan_to_watch' ? 'animate-spin' : ''}"
              />
              {formatLibraryStatus('plan_to_watch', item.kind)}
            </button>
          {/if}
          <p class="flex gap-4 pl-1 text-base font-bold text-white">
            {#if item.imdb_rating != null}<span>IMDb {item.imdb_rating.toFixed(1)}</span>{/if}
            {#if item.tmdb_vote_average}<span>TMDB {item.tmdb_vote_average.toFixed(1)}</span>{/if}
          </p>
        </div>
      </div>
    </div>
  {/if}
</div>
