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
  import { isPhone } from '$lib/utils/overlay';
  import { createEventDispatcher } from 'svelte';
  import type { LibraryStatus, MediaKind } from '$lib/utils/media';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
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
    <h1 class="page-title">{title}</h1>
    <SegmentedTabs
      className="page-tabs"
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
    {#if $isPhone}
      <!-- One row of chips, so that the titles start high on the screen -->
      <div class="space-y-3">
        <slot name="search" />
        {#if $$slots.filters || showStatusFilter}
          <div use:edgeFade class="rail items-center gap-2 !pb-0" role="group" aria-label="Filters">
            <slot name="filters" />
            {#if showStatusFilter}
              <HideChips
                {kind}
                bind:hiddenStatuses
                bind:hideUnreleased
                showUnreleased={showHideUnreleased}
                on:change={() => dispatch('filterChange')}
              />
            {/if}
          </div>
        {/if}
      </div>
    {:else}
      <div class="glass-card p-3 flex items-center justify-between gap-3">
        <slot name="search" />
        {#if showStatusFilter}
          <div class="flex flex-wrap flex-1 items-center justify-between gap-3 min-w-0">
            <div
              class="flex flex-wrap items-center gap-1.5"
              role="group"
              aria-label="Hide titles by status"
            >
              <HideChips
                {kind}
                bind:hiddenStatuses
                bind:hideUnreleased
                showUnreleased={false}
                on:change={() => dispatch('filterChange')}
              />
            </div>
            {#if showHideUnreleased}
              <ToggleSwitch
                bind:checked={hideUnreleased}
                label="Hide unreleased"
                on:change={() => dispatch('filterChange')}
              />
            {/if}
          </div>
        {/if}
      </div>
      <slot name="filters" />
    {/if}
    <slot />
  {/if}
</section>
