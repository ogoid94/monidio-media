<script lang="ts" context="module">
  export type SectionMode = 'discover' | 'trending' | 'for-you' | 'library';

  export function parseMode(value: string | null): SectionMode | null {
    return value === 'discover' || value === 'trending' || value === 'for-you' || value === 'library'
      ? value
      : null;
  }
</script>

<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryStatus, MediaKind } from '$lib/utils/media';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import FilterPanel from './FilterPanel.svelte';
  import HideChips from './HideChips.svelte';
  import ForYouView from './ForYouView.svelte';
  import LibraryView from './LibraryView.svelte';

  /** Frame of a section's page. The default slot and `filters` show on every tab except For You and
   * My Library. */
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
</script>

<svelte:head>
  <title>{title} - Monidio Media</title>
</svelte:head>

<section class="space-y-4 md:space-y-6">
  <div class="page-header">
    <div class="flex items-center justify-between gap-3">
      <h1 class="page-title">{title}</h1>
      {#if mode !== 'library'}<slot name="title-actions" />{/if}
    </div>
    <div class="page-tools">
      <SegmentedTabs
        className="page-tabs"
        label="{title} views"
        tabs={modes}
        value={mode}
        on:change={(e) => dispatch('modeChange', e.detail)}
      />
      {#if mode === 'discover' || mode === 'trending'}
        <slot name="search" />
        {#if mode === 'trending' && showStatusFilter}
          <FilterPanel
            title="Filters"
            activeCount={(hiddenStatuses.length > 0 ? 1 : 0) + (hideUnreleased ? 1 : 0)}
            signature={JSON.stringify([hiddenStatuses, hideUnreleased])}
            on:apply={() => dispatch('filterChange')}
            on:reset={() => {
              hiddenStatuses = [];
              hideUnreleased = false;
              dispatch('filterChange');
            }}
          >
            <HideChips
              slot="hide"
              {kind}
              bind:hiddenStatuses
              bind:hideUnreleased
              showUnreleased={showHideUnreleased}
            />
          </FilterPanel>
        {:else}
          <slot name="filters" />
        {/if}
      {/if}
    </div>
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
    <slot />
  {/if}
</section>
