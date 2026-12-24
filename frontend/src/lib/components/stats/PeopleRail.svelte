<script lang="ts">
  import type { StatsResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import { tmdbImageUrl } from '$lib/utils/media';

  export let people: StatsResponse['people'];

  let tab: 'actors' | 'directors' = 'actors';
  let rail: HTMLDivElement | undefined;

  const scroll = (direction: -1 | 1) =>
    rail?.scrollBy({ left: direction * rail.clientWidth * 0.8, behavior: 'smooth' });

  $: active = people?.[tab] ?? [];
</script>

<div class="glass-card p-6 space-y-4">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <h2 class="text-base font-bold text-white">Most-Watched Cast & Crew</h2>
    <div class="flex items-center gap-2">
      {#if active.length > 0}
        <div class="hidden sm:inline-flex items-center gap-1">
          <button
            type="button"
            on:click={() => scroll(-1)}
            aria-label="Scroll cast and crew left"
            class="glass-control !h-8 !w-8 !px-0"
          >
            <Icon name="chevron-left" className="w-4 h-4" />
          </button>
          <button
            type="button"
            on:click={() => scroll(1)}
            aria-label="Scroll cast and crew right"
            class="glass-control !h-8 !w-8 !px-0"
          >
            <Icon name="chevron-right" className="w-4 h-4" />
          </button>
        </div>
      {/if}

      <SegmentedTabs
        label="People"
        tabs={[
          { id: 'actors', label: 'Actors', count: people?.actors?.length ?? 0 },
          { id: 'directors', label: 'Directors', count: people?.directors?.length ?? 0 }
        ]}
        bind:value={tab}
      />
    </div>
  </div>

  {#if active.length === 0}
    <p class="text-xs text-slate-500 py-6 text-center">No {tab} recorded in your watch history yet.</p>
  {:else}
    <div
      bind:this={rail}
      class="flex gap-3.5 overflow-x-auto pb-2 snap-x snap-mandatory scroll-smooth no-scrollbar"
    >
      {#each active as person, idx (person.person_id ?? person.name)}
        <svelte:element
          this={person.person_id ? 'a' : 'div'}
          href={person.person_id ? `/actors/${person.person_id}` : undefined}
          class="w-[152px] sm:w-[168px] shrink-0 snap-start glass-card-interactive !rounded-[14px] overflow-hidden flex flex-col group hover:-translate-y-0.5"
        >
          <div class="aspect-[3/4] bg-[#080a12] relative overflow-hidden">
            {#if tmdbImageUrl(person.profile_path, 'w300')}
              <img
                src={tmdbImageUrl(person.profile_path, 'w300')}
                alt={person.name}
                loading="lazy"
                class="w-full h-full object-cover transform-gpu will-change-transform transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
              />
            {:else}
              <div data-on-dark class="w-full h-full flex flex-col items-center justify-center gap-1.5 text-slate-500 bg-gradient-to-br from-indigo-950/40 via-[#0d111e] to-[#080a12]">
                <Icon name="user" className="w-7 h-7 opacity-60" />
                <span class="text-[10px] font-mono">No Photo</span>
              </div>
            {/if}
            <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/85 via-transparent to-transparent pointer-events-none"></div>
            <span
              data-on-dark
              class="absolute bottom-2 left-2 h-6 px-2 rounded-full bg-[#06070b]/85 border border-white/15 inline-flex items-center text-[10px] font-mono font-bold text-slate-100 leading-none"
            >
              #{idx + 1}
            </span>
          </div>

          <div class="p-3 space-y-1 flex-1 flex flex-col justify-between">
            <p class="text-xs font-bold text-white group-hover:text-indigo-300 transition-colors truncate">
              {person.name}
            </p>
            <div class="space-y-0.5">
              <p class="text-xs text-indigo-400 font-mono font-bold">
                {person.hours} h
              </p>
              <p class="text-[10px] text-slate-400 font-mono truncate">
                {person.title_count} {person.title_count === 1 ? 'title' : 'titles'} · {person.event_count} {person.event_count === 1 ? 'play' : 'plays'}
              </p>
            </div>
          </div>
        </svelte:element>
      {/each}
    </div>
  {/if}
</div>
