<script lang="ts" context="module">
  export type SectionMode = 'discover' | 'trending' | 'for-you' | 'library';

  export function parseMode(value: string | null): SectionMode | null {
    return value === 'discover' || value === 'trending' || value === 'for-you' || value === 'library'
      ? value
      : null;
  }
</script>

<script lang="ts">
  import { edgeFade } from '$lib/utils/edgeFade';
  import { createEventDispatcher } from 'svelte';
  import { KINDS, statusOptions, type LibraryStatus, type MediaKind } from '$lib/utils/media';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import ForYouView from './ForYouView.svelte';
  import LibraryView from './LibraryView.svelte';

  /** Frame of a section's page. The default slot shows every tab except For You and My Library. */
  export let kind: MediaKind;
  export let title: string;
  export let mode: SectionMode;
  export let libraryStatus: LibraryStatus | '' = '';
  export let hiddenStatuses: string[] = [];
  export let hideUnreleased = false;
  export let showHideUnreleased = true;
  /** Filter by library status; not offered for books and board games. */
  export let showStatusFilter = true;
  export let modes: { id: SectionMode; label: string }[] = [
    { id: 'discover', label: 'Discover' },
    { id: 'trending', label: 'Trending' },
    { id: 'for-you', label: 'For You' },
    { id: 'library', label: 'My Library' }
  ];

  const dispatch = createEventDispatcher<{
    modeChange: SectionMode;
    libraryStatusChange: void;
    filterChange: void;
  }>();

  function toggleStatus(id: string) {
    hiddenStatuses = hiddenStatuses.includes(id)
      ? hiddenStatuses.filter((s) => s !== id)
      : [...hiddenStatuses, id];
    dispatch('filterChange');
  }
</script>

<svelte:head>
  <title>{title} - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="page-header">
    <h1 class="page-title">{title}</h1>
    <SegmentedTabs
      label="{title} views"
      tabs={modes}
      value={mode}
      on:change={(e) => dispatch('modeChange', e.detail)}
    />
  </div>

  {#if mode === 'library'}
    <LibraryView
      {kind}
      bind:status={libraryStatus}
      emptyMessage="No {title.toLowerCase()} found in this library category."
      emptyActionLabel="{modes[0].label} {title}"
      on:statusChange={() => dispatch('libraryStatusChange')}
      on:emptyAction={() => dispatch('modeChange', 'discover')}
    />
  {:else if mode === 'for-you'}
    <ForYouView {kind} {title} on:discover={() => dispatch('modeChange', 'discover')} />
  {:else}
    <div class="glass-card p-3 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
      <slot name="search" />
      {#if showStatusFilter}
        <div class="flex flex-wrap flex-1 items-center justify-between gap-3 min-w-0">
          <!-- One row that scrolls sideways on phones -->
          <div use:edgeFade class="rail hide-row items-center gap-1.5 md:flex-wrap md:!overflow-visible md:!pb-0" role="group" aria-label="Hide titles by status">
            <span class="text-xs text-slate-400 font-medium mr-0.5">Hide:</span>
            {#each statusOptions(kind) as st (st.id)}
              {@const hidden = hiddenStatuses.includes(st.id)}
              <button
                type="button"
                aria-pressed={hidden}
                on:click={() => toggleStatus(st.id)}
                class="filter-chip {hidden
                  ? 'bg-rose-500/20 text-rose-300 border-rose-400/40 font-semibold'
                  : ''}"
              >
                {hidden ? '✕ ' : ''}{st.label}
              </button>
            {/each}
            {#if showHideUnreleased}
              <button
                type="button"
                aria-pressed={hideUnreleased}
                on:click={() => {
                  hideUnreleased = !hideUnreleased;
                  dispatch('filterChange');
                }}
                class="md:!hidden filter-chip {hideUnreleased
                  ? 'bg-rose-500/20 text-rose-300 border-rose-400/40 font-semibold'
                  : ''}"
              >
                {hideUnreleased ? '✕ ' : ''}Unreleased
              </button>
            {/if}
          </div>
          {#if showHideUnreleased}
            <div class="hidden md:block">
              <ToggleSwitch
                bind:checked={hideUnreleased}
                label="Hide unreleased"
                on:change={() => dispatch('filterChange')}
              />
            </div>
          {/if}
        </div>
      {/if}
    </div>
    <slot />
  {/if}
</section>
