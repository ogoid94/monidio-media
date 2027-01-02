<script lang="ts">
  import { onDestroy } from 'svelte';
  import { page } from '$app/stores';
  import {
    api,
    type ApiKeyItem,
    type BackupHistoryResponse,
    type CacheMetrics,
    type IngestionRunsResponse,
    type JobFailuresResponse,
    type LanesStatusResponse,
    type LatestRunsResponse
  } from '$lib/api';
  import AnimeOverrides from '$lib/components/admin/AnimeOverrides.svelte';
  import ApiKeys from '$lib/components/admin/ApiKeys.svelte';
  import Overview from '$lib/components/admin/Overview.svelte';
  import RunHistory from '$lib/components/admin/RunHistory.svelte';
  import SourceList from '$lib/components/admin/SourceList.svelte';
  import UserManagement from '$lib/components/admin/UserManagement.svelte';
  import { jobName } from '$lib/components/admin/sources';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import { authLoading, isAdmin } from '$lib/stores/auth';
  import { toast } from '$lib/stores/toast';
  import { setUrlParams } from '$lib/utils/url';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  const TABS = [
    { id: 'overview', label: 'Overview' },
    { id: 'sources', label: 'Sources' },
    { id: 'runs', label: 'Runs' },
    { id: 'users', label: 'Users' },
    { id: 'system', label: 'System' }
  ] as const;
  type Tab = (typeof TABS)[number]['id'];

  let tab: Tab;
  $: tab = TABS.find((t) => t.id === $page.url.searchParams.get('tab'))?.id ?? 'overview';
  const openTab = (id: Tab) => setUrlParams({ tab: id === 'overview' ? null : id });

  let lanes: LanesStatusResponse | null = null;
  let latest: LatestRunsResponse | null = null;
  let caches: Record<string, CacheMetrics> = {};
  let keys: ApiKeyItem[] | null = null;
  let keysFailed = false;
  let backups: BackupHistoryResponse | null = null;
  let ingestionRuns: IngestionRunsResponse | null = null;
  let jobFailures: JobFailuresResponse | null = null;

  let loadingData = false;
  let hasLoadedOnce = false;
  let triggeringType: string | null = null;
  let userManagement: UserManagement | undefined;
  let animeOverrides: AnimeOverrides | undefined;
  let pollTimer: ReturnType<typeof setInterval> | null = null;

  async function loadAdminStatus(silent = false) {
    if (loadingData) return;
    if (!silent) loadingData = true;
    try {
      const [lanesRes, latestRes, cacheRes, backupsRes, ingestionRes, failuresRes] =
        await Promise.all([
          api.GET('/api/v1/admin/jobs/lanes'),
          api.GET('/api/v1/admin/latest-runs'),
          api.GET('/api/v1/admin/cache'),
          api.GET('/api/v1/admin/backups', { params: { query: { limit: 14 } } }),
          api.GET('/api/v1/admin/ingestion-runs', { params: { query: { limit: 20 } } }),
          api.GET('/api/v1/admin/jobs/failures', { params: { query: { limit: 15 } } })
        ]);
      if (lanesRes.data) lanes = lanesRes.data;
      if (latestRes.data) latest = latestRes.data;
      if (cacheRes.data) caches = cacheRes.data;
      if (backupsRes.data) backups = backupsRes.data;
      if (ingestionRes.data) ingestionRuns = ingestionRes.data;
      if (failuresRes.data) jobFailures = failuresRes.data;
    } catch {
      // The app already says that the server can't be reached
    } finally {
      hasLoadedOnce = true;
      if (!silent) loadingData = false;
    }
  }

  /** Each test sends a request to the sites, so it only runs on opening the page and on Refresh. */
  async function testKeys() {
    keys = null;
    const { data } = await api.GET('/api/v1/admin/api-keys').catch(() => ({ data: undefined }));
    keysFailed = !data;
    keys = data?.items ?? [];
  }

  function refreshAll() {
    void loadAdminStatus();
    void testKeys();
    void userManagement?.refresh();
    void animeOverrides?.refresh();
  }

  async function triggerJob(type: string) {
    triggeringType = type;
    try {
      const { response } = await api.POST('/api/v1/admin/jobs', { body: { type } });
      if (response.status === 409) toast.error(`${jobName(type)} is already running.`);
      else if (!response.ok) toast.error(`Could not start ${jobName(type)} (${response.status}).`);
      await loadAdminStatus(true);
    } catch {
      toast.error(`Could not start ${jobName(type)}.`);
    } finally {
      triggeringType = null;
    }
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  let activeJobs: Record<string, string>;
  $: activeJobs = Object.fromEntries(
    [...(lanes?.bulk.jobs ?? []), ...(lanes?.other.jobs ?? [])].map((job) => [job.type, job.status])
  );
  $: hasActiveJobs = Object.keys(activeJobs).length > 0;

  $: if ($isAdmin && hasActiveJobs) {
    pollTimer ??= setInterval(() => void loadAdminStatus(true), 4000);
  } else {
    stopPolling();
  }

  $: if (!$authLoading && $isAdmin && !hasLoadedOnce && !loadingData) {
    void loadAdminStatus();
    void testKeys();
  }

  onDestroy(stopPolling);
</script>

<svelte:head>
  <title>Administration - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <PageTop title="Administration">
    <svelte:fragment slot="actions">
      {#if $isAdmin}
        <button type="button" on:click={refreshAll} disabled={loadingData} class="glass-control">
          {loadingData ? 'Loading…' : 'Refresh'}
        </button>
      {/if}
    </svelte:fragment>
    {#if $isAdmin}
      <SegmentedTabs
        className="page-tabs"
        label="Administration pages"
        tabs={TABS}
        value={tab}
        on:change={(e) => openTab(e.detail)}
      />
    {/if}
  </PageTop>

  {#if $authLoading && !$isAdmin}
    <p class="text-sm text-slate-400">Checking permissions…</p>
  {:else if !$isAdmin}
    <div class="py-8 text-center space-y-2">
      <h2 class="text-base font-semibold text-rose-400">Only for administrators</h2>
      <p class="text-sm text-slate-400">Your account can't open this page.</p>
    </div>
  {:else if tab === 'overview'}
    <Overview
      {lanes}
      {backups}
      {latest}
      runs={ingestionRuns}
      {keys}
      loading={loadingData || !hasLoadedOnce}
      on:open={(e) => openTab(e.detail)}
    />
  {:else if tab === 'sources'}
    <SourceList
      {latest}
      runs={ingestionRuns?.items ?? []}
      active={activeJobs}
      starting={triggeringType}
      on:run={(e) => triggerJob(e.detail)}
      on:uploaded={() => loadAdminStatus(true)}
    />
  {:else if tab === 'runs'}
    <div class="space-y-9">
      <RunHistory {lanes} failures={jobFailures} runs={ingestionRuns} {backups} />
    </div>
  {:else if tab === 'users'}
    <UserManagement bind:this={userManagement} />
  {:else}
    <div class="space-y-9">
      <ApiKeys items={keys} failed={keysFailed} />
      <AnimeOverrides bind:this={animeOverrides} />
      <section>
        <h2 class="text-base font-bold text-white mb-1">Memory</h2>
        <p class="text-xs text-slate-400 mb-1">Answers the server keeps, so that pages open faster.</p>
        <div class="md:columns-2 xl:columns-3 gap-x-12">
          {#each Object.values(caches) as cache (cache.name)}
            <div class="line-row break-inside-avoid">
              <p class="min-w-0 flex-1 truncate text-slate-200">{cache.name}</p>
              <p class="text-xs text-slate-400 whitespace-nowrap">
                {cache.size} of {cache.maxsize} · {Math.round(cache.hit_rate * 100)}% reused
              </p>
            </div>
          {/each}
        </div>
      </section>
    </div>
  {/if}
</section>
