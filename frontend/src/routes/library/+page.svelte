<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { visibleKinds } from '$lib/stores/preferences';
  import { kindTabs, parseKind, parseLibraryStatus } from '$lib/utils/media';
  import LibraryView from '$lib/components/tracking/LibraryView.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import PageTop from '$lib/components/ui/PageTop.svelte';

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
  <title>Library - Monidio Media</title>
</svelte:head>

<section class="space-y-4 md:space-y-6">
  <PageTop title="Library">
    <SegmentedTabs className="page-tabs" label="Section" tabs={kindTabs($visibleKinds)} bind:value={kind} on:change={syncUrl} />
  </PageTop>

  <LibraryView
    {kind}
    bind:status
    emptySubMessage="Open a section or search to add titles to your library."
    on:statusChange={syncUrl}
  />
</section>
