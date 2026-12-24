<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { KIND_TABS, parseKind, parseLibraryStatus } from '$lib/utils/media';
  import LibraryView from '$lib/components/tracking/LibraryView.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

  let kind = parseKind($page.url.searchParams.get('kind'));
  let status = parseLibraryStatus($page.url.searchParams.get('status'));

  function syncUrl() {
    const params = new URLSearchParams();
    if (kind) params.set('kind', kind);
    if (status) params.set('status', status);
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/library', { replaceState: true, noScroll: true, keepFocus: true });
  }
</script>

<svelte:head>
  <title>Library — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="page-header">
    <h1 class="page-title">Library</h1>
    <SegmentedTabs label="Section" tabs={KIND_TABS} bind:value={kind} on:change={syncUrl} />
  </div>

  <LibraryView
    {kind}
    bind:status
    emptySubMessage="Explore Anime, Movies, or TV Shows to add titles to your library."
    on:statusChange={syncUrl}
  />
</section>
