<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    api,
    type BackupHistoryResponse,
    type CacheMetrics,
    type IngestionRunsResponse,
    type JobFailuresResponse,
    type LanesStatusResponse
  } from '$lib/api';
  import AnimeOverrides from '$lib/components/admin/AnimeOverrides.svelte';
  import ApiKeys from '$lib/components/admin/ApiKeys.svelte';
  import CatalogUpload from '$lib/components/admin/CatalogUpload.svelte';
  import RunRow from '$lib/components/admin/RunRow.svelte';
  import UserManagement from '$lib/components/admin/UserManagement.svelte';
  import {
    formatBytes,
    formatDateTime,
    formatDuration,
    formatDurationBetween
  } from '$lib/components/admin/format';
  import { authLoading, isAdmin } from '$lib/stores/auth';

  let lanes: LanesStatusResponse | null = null;
  let caches: Record<string, CacheMetrics> = {};
  let apiKeys: ApiKeys | undefined;
  let backups: BackupHistoryResponse | null = null;
  let ingestionRuns: IngestionRunsResponse | null = null;
  let jobFailures: JobFailuresResponse | null = null;

  let loadingData = false;
  let hasLoadedOnce = false;
  let triggeringType: string | null = null;
  let jobMessage: string | null = null;
  let jobError: string | null = null;
  let userManagement: UserManagement | undefined;
  let animeOverrides: AnimeOverrides | undefined;
  let pollTimer: ReturnType<typeof setInterval> | null = null;

  const JOB_TYPES = [
    { type: 'anilist_ingest', label: 'AniList Sync' },
    { type: 'mal_sync', label: 'MAL Sync' },
    { type: 'imdb_refresh', label: 'IMDb Refresh' },
    { type: 'anibridge_sync', label: 'AniBridge Sync' },
    { type: 'tmdb_refresh_library', label: 'TMDB Library Refresh' },
    { type: 'book_refresh', label: 'Book Refresh' },
    { type: 'game_refresh', label: 'Video Game Refresh' }
  ];

  async function loadAdminStatus(silent = false) {
    if (loadingData) return;
    if (!silent) loadingData = true;
    try {
      const [
        lanesRes,
        cacheRes,
        backupsRes,
        ingestionRes,
        failuresRes
      ] = await Promise.all([
        api.GET('/api/v1/admin/jobs/lanes'),
        api.GET('/api/v1/admin/cache'),
        api.GET('/api/v1/admin/backups', { params: { query: { limit: 20 } } }),
        api.GET('/api/v1/admin/ingestion-runs', { params: { query: { limit: 5 } } }),
        api.GET('/api/v1/admin/jobs/failures', { params: { query: { limit: 15 } } })
      ]);
      if (lanesRes.data) lanes = lanesRes.data;
      if (cacheRes.data) caches = cacheRes.data;
      if (backupsRes.data) backups = backupsRes.data;
      if (ingestionRes.data) ingestionRuns = ingestionRes.data;
      if (failuresRes.data) jobFailures = failuresRes.data;
      hasLoadedOnce = true;
    } finally {
      if (!silent) loadingData = false;
    }
  }

  function refreshAll() {
    void loadAdminStatus();
    void userManagement?.refresh();
    void animeOverrides?.refresh();
    void apiKeys?.refresh();
  }

  async function triggerJob(type: string) {
    jobMessage = null;
    jobError = null;
    triggeringType = type;
    try {
      const { data, response } = await api.POST('/api/v1/admin/jobs', {
        body: {
          type
        }
      });
      if (response.status === 409) {
        jobError = `Job '${type}' is already queued or running (409 Conflict).`;
      } else if (!response.ok || !data) {
        jobError = `Failed to enqueue '${type}' (${response.status}).`;
      } else {
        jobMessage = `Enqueued ${data.type} (id: ${data.id}) in ${data.lane} lane.`;
        await loadAdminStatus(true);
      }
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

  $: activeJobMap = (() => {
    const map: Record<string, string> = {};
    if (!lanes) return map;
    for (const laneData of [lanes.bulk, lanes.other]) {
      for (const job of laneData.jobs ?? []) {
        map[job.type] = job.status;
      }
    }
    return map;
  })();

  $: boardGameRun = ingestionRuns?.items.find((run) => run.source === 'boardgames') ?? null;
  $: malFileRun =
    ingestionRuns?.items.find((run) => run.source === 'mal' && run.counts?.from_upload) ?? null;

  $: hasActiveJobs = Boolean(
    lanes &&
      lanes.bulk.running + lanes.bulk.queued + lanes.other.running + lanes.other.queued > 0
  );

  $: if ($isAdmin && hasActiveJobs) {
    if (pollTimer === null) {
      pollTimer = setInterval(() => {
        void loadAdminStatus(true);
      }, 4000);
    }
  } else {
    stopPolling();
  }

  $: if (!$authLoading && $isAdmin && !hasLoadedOnce && !loadingData) {
    void loadAdminStatus();
  }

  onDestroy(() => {
    stopPolling();
  });
</script>

<svelte:head>
  <title>Administration - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="page-title">Administration</h1>
    </div>
    {#if $isAdmin}
      <div class="flex items-center gap-2.5">
        {#if hasActiveJobs}
          <span
            class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[4px] text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-400/35"
          >
            <span class="h-2 w-2 rounded-full bg-emerald-400 animate-pulse"></span>
            Live
          </span>
        {/if}
        <button
          type="button"
          on:click={refreshAll}
          disabled={loadingData}
          class="glass-control disabled:opacity-50"
        >
          {loadingData ? 'Refreshing...' : 'Refresh'}
        </button>
      </div>
    {/if}
  </div>

  {#if $authLoading}
    <div class="glass-card p-8 text-center text-slate-400 text-sm">
      Checking permissions...
    </div>
  {:else if !$isAdmin}
    <div class="glass-card p-8 border-rose-500/40 text-center space-y-2">
      <h3 class="text-base font-semibold text-rose-400">Access Restricted</h3>
      <p class="text-xs text-slate-400">
        You do not have administrative privileges.
      </p>
    </div>
  {:else}
    {#if backups?.warnings?.length}
      <div class="glass-card p-4 border-amber-500/50 bg-amber-500/10 space-y-1">
        {#each backups.warnings as warning}
          <p class="text-xs font-medium text-amber-300">{warning}</p>
        {/each}
      </div>
    {/if}

    <!-- Trigger Jobs -->
    <div class="glass-card p-6 space-y-3.5">
      <h3 class="text-base font-bold text-white">Trigger Background Jobs</h3>
      <div class="flex flex-wrap items-center gap-3">
        {#each JOB_TYPES as job}
          {@const activeStatus = activeJobMap[job.type]}
          {@const isBusy = Boolean(activeStatus) || triggeringType === job.type}
          <button
            type="button"
            on:click={() => triggerJob(job.type)}
            disabled={isBusy}
            class="btn-primary-action disabled:opacity-50 disabled:cursor-not-allowed inline-flex items-center gap-2"
          >
            {#if activeStatus}
              <span class="h-2 w-2 rounded-full bg-amber-300 animate-pulse"></span>
              <span>{job.label} ({activeStatus})</span>
            {:else if triggeringType === job.type}
              <span>Starting {job.label}...</span>
            {:else}
              <span>Run {job.label}</span>
            {/if}
          </button>
        {/each}
      </div>
      {#if jobMessage}
        <p class="text-xs text-emerald-400 font-medium">{jobMessage}</p>
      {/if}
      {#if jobError}
        <p class="text-xs text-rose-400 font-medium">{jobError}</p>
      {/if}
    </div>

    <CatalogUpload
      title="Anime (MyAnimeList)"
      url="/api/v1/admin/mal/upload"
      accept=".csv,.zip"
      maxSize="50 MB"
      counts={[
        ['upserted', 'anime loaded'],
        ['matched', 'in your catalogue'],
        ['rejected', 'rejected']
      ]}
      lastRun={malFileRun}
      busy={Boolean(activeJobMap['mal_sync'])}
      on:uploaded={() => loadAdminStatus(true)}
    >
      Upload a MyAnimeList dataset to fill in scores and member counts, also of older anime. It
      needs a column mal_id, anime_id or id, and score or members. Empty cells never erase
      anything. Run MAL Sync afterwards to update the newest seasons. AniList needs no file: Run
      AniList Sync downloads it.
      <svelte:fragment slot="note">
        {#if malFileRun?.log_tail?.startsWith('None of them')}{malFileRun.log_tail}{/if}
      </svelte:fragment>
    </CatalogUpload>

    <CatalogUpload
      title="Board Games"
      url="/api/v1/admin/boardgames/upload"
      accept=".csv"
      maxSize="50 MB"
      counts={[
        ['added', 'added'],
        ['updated', 'updated'],
        ['expansions_skipped', 'expansions skipped'],
        ['rejected', 'rejected']
      ]}
      lastRun={boardGameRun}
      busy={Boolean(activeJobMap['boardgame_import'])}
      on:uploaded={() => loadAdminStatus(true)}
    >
      Upload a CSV with your own columns or BoardGameGeek's rankings file. Every game in it is
      imported, expansions are skipped. Known games are updated, empty cells never erase anything,
      and no game is ever deleted.
    </CatalogUpload>

    <!-- Job Lanes -->
    {#if lanes}
      <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
        {#each Object.entries(lanes) as [laneName, laneData]}
          <div class="glass-card p-6 space-y-3.5">
            <div class="flex items-center justify-between">
              <h3 class="text-base font-bold text-white uppercase">{laneName} Lane</h3>
              <span class="text-xs text-slate-400 font-mono">
                Running: {laneData.running} / {laneData.concurrency_limit} · Queued: {laneData.queued}
              </span>
            </div>
            {#if laneData.jobs?.length}
              <div class="space-y-2">
                {#each laneData.jobs as job}
                  <div class="glass-inset p-3 text-xs flex flex-wrap justify-between gap-1 font-mono">
                    <span class="text-slate-200">{job.type} ({job.status}) · attempts: {job.attempts}</span>
                    <span class="text-slate-400">
                      hb: {job.heartbeat_age_seconds != null ? `${job.heartbeat_age_seconds}s` : '—'}
                    </span>
                  </div>
                {/each}
              </div>
            {:else}
              <p class="text-xs text-slate-500">No active jobs in this lane.</p>
            {/if}
          </div>
        {/each}
      </div>
    {/if}

    <!-- Job Failures & Lost Leases -->
    {#if jobFailures}
      <div class="glass-card p-6 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-bold text-white">Job Failures &amp; Lost Leases</h3>
          <div class="flex items-center gap-2 text-xs font-mono">
            <span class="meta-chip !py-0.5 !px-2 {jobFailures.lost_leases_count > 0 ? '!border-amber-400/40 !text-amber-300' : ''}">
              Lost leases: {jobFailures.lost_leases_count}
            </span>
            <span class="meta-chip !py-0.5 !px-2 {jobFailures.failed_count > 0 ? '!border-rose-400/40 !text-rose-300' : ''}">
              Total failed: {jobFailures.failed_count}
            </span>
          </div>
        </div>
        {#if jobFailures.items?.length}
          <div class="space-y-2">
            {#each jobFailures.items as failed (failed.id)}
              <RunRow
                status="failed"
                details={formatDateTime(failed.finished_at ?? failed.created_at)}
                log={failed.error}
              >
                <span class="font-bold text-white font-mono">{failed.type}</span>
                {#if failed.lane}
                  <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase">{failed.lane}</span>
                {/if}
                <span class="text-slate-400 font-mono">attempts: {failed.attempts}</span>
              </RunRow>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No failed background jobs recorded.</p>
        {/if}
      </div>
    {/if}

    <ApiKeys bind:this={apiKeys} />

    <!-- Cache Stats -->
    <div class="glass-card p-6 space-y-3.5">
      <h3 class="text-base font-bold text-white">In-Memory Caches</h3>
      <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
        {#each Object.values(caches) as c}
          <div class="glass-inset p-3.5 text-xs space-y-1">
            <div class="font-bold text-white">{c.name}</div>
            <div class="text-slate-400 font-mono">Entries: {c.size} / {c.maxsize}</div>
            <div class="text-slate-400 font-mono">Hit Rate: {(c.hit_rate * 100).toFixed(1)}% ({c.hits}H / {c.misses}M)</div>
          </div>
        {/each}
      </div>
    </div>

    <!-- Backup History -->
    {#if backups}
      <div class="glass-card p-6 space-y-3.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-base font-bold text-white">
            Backup History (Total: {backups.summary.total_runs})
          </h3>
          {#if backups.summary.last_success_at}
            <span class="text-xs text-slate-400 font-mono">
              Last success: {formatDateTime(backups.summary.last_success_at)}
            </span>
          {/if}
        </div>
        {#if backups.items.length}
          <div class="space-y-2">
            {#each backups.items as run (run.id)}
              <RunRow
                status={run.status}
                details="{formatBytes(run.size_bytes)} · {formatDuration(run.duration_ms)} · {formatDateTime(run.started_at)}"
                log={run.error_message}
              >
                <span class="font-medium text-slate-200 font-mono break-all">
                  {run.file_name ?? 'No file'}
                </span>
              </RunRow>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No backup runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <!-- Ingestion Runs History -->
    {#if ingestionRuns}
      <div class="glass-card p-6 space-y-3.5">
        <h3 class="text-base font-bold text-white">Catalog Ingestion Runs</h3>
        {#if ingestionRuns.items.length}
          <div class="space-y-2">
            {#each ingestionRuns.items as run (run.id)}
              <RunRow
                status={run.status}
                details="{run.finished_at
                  ? `${formatDurationBetween(run.started_at, run.finished_at)} · `
                  : ''}{formatDateTime(run.started_at)}"
                log={run.log_tail}
              >
                <span class="font-bold text-white">{run.source.toUpperCase()}</span>
                {#each Object.entries(run.counts ?? {}) as [key, val] (key)}
                  <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] font-mono">{key}: {val}</span>
                {/each}
              </RunRow>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No catalog ingestion runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <UserManagement bind:this={userManagement} />
    <AnimeOverrides bind:this={animeOverrides} />
  {/if}
</section>
