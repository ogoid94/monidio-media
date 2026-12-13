<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type StatsResponse } from '$lib/api';
  import StatsOverviewTab from '$lib/components/stats/StatsOverviewTab.svelte';
  import StatsYearlyRecapTab from '$lib/components/stats/StatsYearlyRecapTab.svelte';

  let stats: StatsResponse | null = null;
  let loading = true;
  let loadingRecap = false;
  let error: string | null = null;

  let activeTab: 'overview' | 'recap' = 'overview';
  let selectedRecapYear: number | null = null;

  async function loadStats(year?: number | null) {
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

      if (apiErr || !data) {
        error = 'Failed to load statistics.';
        return;
      }

      stats = data;
      selectedRecapYear = data.recap?.year ?? null;
    } catch {
      error = 'Network error while loading statistics.';
    } finally {
      loading = false;
      loadingRecap = false;
    }
  }

  onMount(() => {
    loadStats();
  });
</script>

<svelte:head>
  <title>Statistics — Monidio Media</title>
</svelte:head>

<section class="space-y-8">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Statistics & Insights</h1>
      <p class="text-sm text-slate-400 mt-1">
        Personal watch time, rating comparisons, streaks, and yearly recap.
      </p>
    </div>

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
      <button
        type="button"
        on:click={() => (activeTab = 'overview')}
        class="shrink-0 whitespace-nowrap px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'overview'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        All-Time Overview
      </button>
      <button
        type="button"
        on:click={() => (activeTab = 'recap')}
        class="shrink-0 whitespace-nowrap px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'recap'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Yearly Recap
      </button>
    </div>
  </div>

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
    <StatsOverviewTab {stats} />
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
