<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { afterNavigate } from '$app/navigation';
  import { openSection } from '$lib/stores/navigation';
  import type { LibraryStatus, MediaKind } from '$lib/utils/media';
  import { SECTION_TABS, parseMode, type SectionMode } from '$lib/utils/sections';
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

  $: modes = SECTION_TABS[kind];
  // The side panel marks the open tab
  $: openSection.set({ kind, mode });
  onDestroy(() => openSection.set(null));

  // A tab opened from the side panel while this page is already open
  afterNavigate(({ from, to, type }) => {
    if (type !== 'link' || from?.url.pathname !== to?.url.pathname) return;
    const tab = parseMode(to?.url.searchParams.get('tab') ?? null);
    if (tab && tab !== mode) dispatch('modeChange', tab);
  });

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
