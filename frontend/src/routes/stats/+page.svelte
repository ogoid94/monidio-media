<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type StatsResponse } from '$lib/api';
  import StatsOverviewTab from '$lib/components/stats/StatsOverviewTab.svelte';
  import StatsYearlyRecapTab from '$lib/components/stats/StatsYearlyRecapTab.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  let stats: StatsResponse | null = null;
  let loading = true;
  let loadingRecap = false;
  let error: string | null = null;

  let activeTab: 'overview' | 'recap' = 'overview';
  let selectedRecapYear: number | null = null;

  let activeRequestId = 0;

  async function loadStats(year?: number | null) {
    const reqId = ++activeRequestId;
    if (year != null && stats != null) {
      loadingRecap = true;
    } else {
      loading = true;
    }
    error = null;

    try {
      const { data, error: apiErr } = await api.GET('/api/v1/stats', {
        params: {
          query: year != null ? { year } : undefined
        }
      });

      if (reqId !== activeRequestId) return; // another year was picked meanwhile
      if (apiErr || !data) {
        error = 'Failed to load statistics.';
        return;
      }

      stats = data;
      selectedRecapYear = data.recap?.year ?? null;
    } finally {
      if (reqId === activeRequestId) loading = loadingRecap = false;
    }
  }

  onMount(() => {
    loadStats();
  });
</script>

<svelte:head>
  <title>Statistics - Monidio Media</title>
</svelte:head>

<section class="space-y-8">
  <PageTop title="Statistics">
    <SegmentedTabs
      label="Stats view"
      className="page-tabs"
      tabs={[
        { id: 'overview', label: 'All-Time Overview' },
        { id: 'recap', label: 'Yearly Recap' }
      ]}
      bind:value={activeTab}
    />
  </PageTop>

  {#if loading}
    <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
      {#each Array(4) as _}
        <div class="h-28 glass-card"></div>
      {/each}
    </div>
    <div class="h-80 glass-card animate-pulse"></div>
  {:else if error || !stats}
    <div class="glass-card p-8 text-center space-y-3">
      <p class="text-sm text-rose-400">{error ?? 'Unable to load statistics.'}</p>
      <button type="button" on:click={() => loadStats()} class="glass-control">
        Try Again
      </button>
    </div>
  {:else if activeTab === 'overview'}
    <StatsOverviewTab {stats} on:openRecap={() => (activeTab = 'recap')} />
  {:else}
    <StatsYearlyRecapTab
      {stats}
      {selectedRecapYear}
      {loadingRecap}
      on:yearChange={(e) => {
        selectedRecapYear = e.detail;
        loadStats(e.detail);
      }}
    />
  {/if}
</section>
