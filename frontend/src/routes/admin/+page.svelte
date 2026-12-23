<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    api,
    type AdminUserItem,
    type BackupHistoryResponse,
    type CacheMetrics,
    type IngestionRunsResponse,
    type JobFailuresResponse,
    type LanesStatusResponse,
    type TmdbOverrideItem
  } from '$lib/api';
  import { authLoading, currentUser, isAdmin } from '$lib/stores/auth';

  let lanes: LanesStatusResponse | null = null;
  let caches: Record<string, CacheMetrics> = {};
  let apiKeys: { tmdb: boolean; mdblist: boolean } | null = null;
  let backups: BackupHistoryResponse | null = null;
  let ingestionRuns: IngestionRunsResponse | null = null;
  let overrides: TmdbOverrideItem[] = [];
  let jobFailures: JobFailuresResponse | null = null;
  let users: AdminUserItem[] = [];

  let loadingData = false;
  let hasLoadedOnce = false;
  let triggeringType: string | null = null;
  let jobMessage: string | null = null;
  let jobError: string | null = null;
  let overrideMessage: string | null = null;
  let overrideError: string | null = null;

  let userMessage: string | null = null;
  let userError: string | null = null;
  let updatingUserId: string | null = null;
  let confirmDeleteUser: AdminUserItem | null = null;
  let deletingUser = false;

  let expandedLogIds: Record<string, boolean> = {};
  let expandedErrorIds: Record<string, boolean> = {};

  let newKind: 'movie' | 'tv' = 'movie';
  let newTmdbId: number | '' = '';
  let newAction: 'force_show' | 'force_hide' = 'force_hide';
  let newNote = '';

  let pollTimer: ReturnType<typeof setInterval> | null = null;

  const JOB_TYPES = [
    { type: 'anilist_ingest', label: 'AniList Sync' },
    { type: 'mal_sync', label: 'MAL Sync' },
    { type: 'imdb_refresh', label: 'IMDb Refresh' },
    { type: 'anibridge_sync', label: 'AniBridge Sync' },
    { type: 'tmdb_refresh_library', label: 'TMDB Library Refresh' }
  ];

  function formatRelativeTime(date: Date): string {
    const diffSec = Math.round((Date.now() - date.getTime()) / 1000);
    if (diffSec < 0) return 'just now';
    if (diffSec < 60) return `${diffSec}s ago`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    const diffDays = Math.floor(diffHr / 24);
    return `${diffDays}d ago`;
  }

  function formatDateTime(iso: string | null | undefined): string {
    if (!iso) return '—';
    const parsed = new Date(iso);
    if (Number.isNaN(parsed.getTime())) return iso;
    const formatted = parsed.toLocaleString(undefined, {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit'
    });
    return `${formatted} (${formatRelativeTime(parsed)})`;
  }

  function formatDuration(ms: number | null | undefined): string {
    if (ms == null || ms < 0) return '—';
    if (ms < 1000) return `${ms}ms`;
    const totalSec = Math.round(ms / 1000);
    if (totalSec < 60) return `${totalSec}s`;
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    if (mins < 60) return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    return remMins > 0 ? `${hrs}h ${remMins}m` : `${hrs}h`;
  }

  function formatDurationBetween(
    start: string | null | undefined,
    end: string | null | undefined
  ): string {
    if (!start || !end) return '—';
    const s = new Date(start).getTime();
    const e = new Date(end).getTime();
    if (Number.isNaN(s) || Number.isNaN(e) || e < s) return '—';
    return formatDuration(e - s);
  }

  function formatBytes(bytes: number | null | undefined): string {
    if (bytes == null || bytes < 0) return '—';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function toggleLog(id: string) {
    expandedLogIds = { ...expandedLogIds, [id]: !expandedLogIds[id] };
  }

  function toggleError(id: string) {
    expandedErrorIds = { ...expandedErrorIds, [id]: !expandedErrorIds[id] };
  }

  function statusBadgeClass(status: string): string {
    if (status === 'done') {
      return 'bg-emerald-500/15 text-emerald-300 border border-emerald-400/35';
    }
    if (status === 'failed') {
      return 'bg-rose-500/15 text-rose-300 border border-rose-400/35';
    }
    return 'bg-amber-500/15 text-amber-300 border border-amber-400/35';
  }

  async function loadAdminStatus(silent = false) {
    if (loadingData) return;
    if (!silent) loadingData = true;
    try {
      const [
        lanesRes,
        cacheRes,
        apiKeysRes,
        backupsRes,
        ingestionRes,
        overridesRes,
        failuresRes,
        usersRes
      ] = await Promise.all([
        api.GET('/api/v1/admin/jobs/lanes'),
        api.GET('/api/v1/admin/cache'),
        api.GET('/api/v1/admin/api-keys'),
        api.GET('/api/v1/admin/backups', { params: { query: { limit: 20 } } }),
        api.GET('/api/v1/admin/ingestion-runs', { params: { query: { limit: 5 } } }),
        api.GET('/api/v1/admin/overrides'),
        api.GET('/api/v1/admin/jobs/failures', { params: { query: { limit: 15 } } }),
        api.GET('/api/v1/admin/users')
      ]);
      if (lanesRes.data) lanes = lanesRes.data;
      if (cacheRes.data) caches = cacheRes.data;
      if (apiKeysRes.data) apiKeys = apiKeysRes.data;
      if (backupsRes.data) backups = backupsRes.data;
      if (ingestionRes.data) ingestionRuns = ingestionRes.data;
      if (overridesRes.data) overrides = overridesRes.data.items;
      if (failuresRes.data) jobFailures = failuresRes.data;
      if (usersRes.data) users = usersRes.data.items;
      hasLoadedOnce = true;
    } finally {
      if (!silent) loadingData = false;
    }
  }

  async function saveOverride() {
    overrideMessage = null;
    overrideError = null;
    if (!newTmdbId || typeof newTmdbId !== 'number') {
      overrideError = 'Please provide a valid TMDB ID.';
      return;
    }
    const { data, response } = await api.POST('/api/v1/admin/overrides', {
      body: {
        kind: newKind,
        tmdb_id: newTmdbId,
        action: newAction,
        note: newNote.trim() || undefined
      }
    });
    if (!response.ok || !data) {
      overrideError = `Failed to save override (${response.status}).`;
    } else {
      overrideMessage = `Successfully saved ${data.kind} #${data.tmdb_id} as ${data.action}.`;
      newTmdbId = '';
      newNote = '';
      const updated = await api.GET('/api/v1/admin/overrides');
      if (updated.data) overrides = updated.data.items;
    }
  }

  async function removeOverride(kind: 'movie' | 'tv', tmdbId: number) {
    overrideMessage = null;
    overrideError = null;
    const { response } = await api.DELETE('/api/v1/admin/overrides/{kind}/{tmdb_id}', {
      params: { path: { kind, tmdb_id: tmdbId } }
    });
    if (!response.ok) {
      overrideError = `Failed to delete override (${response.status}).`;
    } else {
      overrideMessage = `Deleted override for ${kind} #${tmdbId}.`;
      const updated = await api.GET('/api/v1/admin/overrides');
      if (updated.data) overrides = updated.data.items;
    }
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

  async function toggleUserDisabled(user: AdminUserItem) {
    userMessage = null;
    userError = null;
    updatingUserId = user.id;
    try {
      const { data, response } = await api.PATCH('/api/v1/admin/users/{user_id}', {
        params: { path: { user_id: user.id } },
        body: { is_disabled: !user.is_disabled }
      });
      if (!response.ok || !data) {
        userError = `Failed to update user '${user.email}' (${response.status}).`;
      } else {
        userMessage = data.is_disabled
          ? `Disabled account ${data.email}.`
          : `Re-enabled account ${data.email}.`;
        const refreshed = await api.GET('/api/v1/admin/users');
        if (refreshed.data) users = refreshed.data.items;
      }
    } finally {
      updatingUserId = null;
    }
  }

  async function confirmPermanentDeleteUser() {
    if (!confirmDeleteUser) return;
    const target = confirmDeleteUser;
    userMessage = null;
    userError = null;
    deletingUser = true;
    try {
      const { response } = await api.DELETE('/api/v1/admin/users/{user_id}', {
        params: { path: { user_id: target.id } }
      });
      if (!response.ok) {
        userError = `Failed to delete user '${target.email}' (${response.status}).`;
      } else {
        userMessage = `Permanently deleted ${target.email} and all associated user data.`;
        confirmDeleteUser = null;
        const refreshed = await api.GET('/api/v1/admin/users');
        if (refreshed.data) users = refreshed.data.items;
      }
    } finally {
      deletingUser = false;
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
  <title>Administration — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Administration</h1>
    </div>
    {#if $isAdmin}
      <div class="flex items-center gap-2.5">
        {#if hasActiveJobs}
          <span
            class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-400/35"
          >
            <span class="h-2 w-2 rounded-full bg-emerald-400 animate-pulse"></span>
            Live
          </span>
        {/if}
        <button
          type="button"
          on:click={() => loadAdminStatus(false)}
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

    <!-- Job Failures & Lost Leases (M9) -->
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
            {#each jobFailures.items ?? [] as failed (failed.id)}
              <div class="glass-inset p-3 text-xs space-y-2">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-300 border border-rose-400/35">
                      failed
                    </span>
                    <span class="font-bold text-white font-mono">{failed.type}</span>
                    {#if failed.lane}
                      <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase">{failed.lane}</span>
                    {/if}
                    <span class="text-slate-400 font-mono">attempts: {failed.attempts}</span>
                  </div>
                  <div class="flex items-center gap-2 text-[11px] text-slate-400 font-mono whitespace-nowrap">
                    <span>{formatDateTime(failed.finished_at ?? failed.created_at)}</span>
                    {#if failed.error}
                      <button
                        type="button"
                        on:click={() => toggleError(failed.id)}
                        class="glass-control !h-6 !px-2 !text-[10px]"
                      >
                        {expandedErrorIds[failed.id] ? 'Hide error' : 'Show error'}
                      </button>
                    {/if}
                  </div>
                </div>
                {#if failed.error}
                  {#if expandedErrorIds[failed.id]}
                    <pre class="p-2.5 rounded bg-black/40 border border-white/10 text-[11px] text-rose-200 font-mono whitespace-pre-wrap break-words max-h-48 overflow-y-auto">{failed.error}</pre>
                  {:else}
                    <p class="text-[11px] text-rose-300/90 font-mono truncate">{failed.error}</p>
                  {/if}
                {/if}
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No failed background jobs recorded.</p>
        {/if}
      </div>
    {/if}

    <!-- API Keys -->
    {#if apiKeys}
      <div class="glass-card p-6 space-y-3.5">
        <h3 class="text-base font-bold text-white">API Keys</h3>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {#each [
            { name: 'TMDB', env: 'TMDB_API_KEY', ok: apiKeys.tmdb },
            { name: 'MDBList (optional)', env: 'MDBLIST_API_KEY', ok: apiKeys.mdblist }
          ] as key (key.env)}
            <div class="glass-inset p-3.5 text-xs flex items-center justify-between gap-2">
              <div class="space-y-1">
                <div class="font-bold text-white">{key.name}</div>
                <div class="text-slate-400 font-mono">{key.env}</div>
              </div>
              <span
                class="px-2.5 py-1 rounded-full font-medium border {key.ok
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35'
                  : 'bg-amber-500/15 text-amber-300 border-amber-400/35'}"
              >
                {key.ok ? 'Configured' : 'Missing'}
              </span>
            </div>
          {/each}
        </div>
        <p class="text-xs text-slate-400">Keys are set in the server's .env file.</p>
      </div>
    {/if}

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
              <div class="glass-inset p-3 text-xs space-y-1.5">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {statusBadgeClass(run.status)}">
                      {run.status}
                    </span>
                    <span class="font-medium text-slate-200 font-mono break-all">
                      {run.file_name ?? 'No file'}
                    </span>
                  </div>
                  <div class="text-[11px] text-slate-400 font-mono whitespace-nowrap">
                    {formatBytes(run.size_bytes)} · {formatDuration(run.duration_ms)} · {formatDateTime(run.started_at)}
                  </div>
                </div>
                {#if run.error_message}
                  <p class="text-[11px] text-rose-300 font-mono break-words">{run.error_message}</p>
                {/if}
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No backup runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <!-- Ingestion Runs History (M1) -->
    {#if ingestionRuns}
      <div class="glass-card p-6 space-y-3.5">
        <h3 class="text-base font-bold text-white">Catalog Ingestion Runs</h3>
        {#if ingestionRuns.items.length}
          <div class="space-y-2">
            {#each ingestionRuns.items.slice(0, 5) as run (run.id)}
              <div class="glass-inset p-3 text-xs space-y-2">
                <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {statusBadgeClass(run.status)}">
                      {run.status}
                    </span>
                    <span class="font-bold text-white">{run.source.toUpperCase()}</span>
                    {#if run.counts && Object.keys(run.counts).length > 0}
                      {#each Object.entries(run.counts) as [key, val]}
                        <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] font-mono">
                          {key}: {val}
                        </span>
                      {/each}
                    {/if}
                  </div>
                  <div class="flex items-center gap-2 text-[11px] text-slate-400 font-mono whitespace-nowrap">
                    {#if run.finished_at}
                      <span>{formatDurationBetween(run.started_at, run.finished_at)}</span>
                      <span>·</span>
                    {/if}
                    <span>{formatDateTime(run.started_at)}</span>
                    {#if run.log_tail}
                      <button
                        type="button"
                        on:click={() => toggleLog(run.id)}
                        class="glass-control !h-6 !px-2 !text-[10px]"
                      >
                        {expandedLogIds[run.id] ? 'Hide log' : 'Show log'}
                      </button>
                    {/if}
                  </div>
                </div>
                {#if run.log_tail}
                  {#if expandedLogIds[run.id]}
                    <pre class="p-2.5 rounded bg-black/40 border border-white/10 text-[11px] text-slate-300 font-mono whitespace-pre-wrap break-words max-h-56 overflow-y-auto">{run.log_tail}</pre>
                  {:else}
                    <p class="text-[11px] text-slate-400 font-mono truncate">{run.log_tail}</p>
                  {/if}
                {/if}
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No catalog ingestion runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <!-- User Management (U-5 / M9) -->
    <div class="glass-card p-6 space-y-4">
      <div>
        <h3 class="text-base font-bold text-white">User Management</h3>
        <p class="text-xs text-slate-400 mt-0.5">
          Disable accounts or permanently delete users and all their tracking data.
        </p>
      </div>

      {#if userMessage}
        <div class="p-3 rounded-[10px] bg-emerald-500/15 border border-emerald-400/35 text-xs text-emerald-300">
          {userMessage}
        </div>
      {/if}
      {#if userError}
        <div class="p-3 rounded-[10px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
          {userError}
        </div>
      {/if}

      {#if users.length > 0}
        <div class="space-y-2">
          {#each users as user (user.id)}
            {@const isSelf = $currentUser?.id === user.id}
            <div class="glass-inset p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div class="space-y-1">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="font-semibold text-white">{user.email}</span>
                  {#if user.display_name}
                    <span class="text-slate-400">({user.display_name})</span>
                  {/if}
                  {#if user.is_admin}
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-sky-500/15 text-sky-300 border border-sky-400/35">
                      Admin
                    </span>
                  {/if}
                  {#if isSelf}
                    <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase font-bold">
                      You
                    </span>
                  {/if}
                  {#if user.is_disabled}
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-rose-500/15 text-rose-300 border border-rose-400/35">
                      Disabled
                    </span>
                  {/if}
                </div>
                <div class="text-[11px] text-slate-500 font-mono">
                  Created: {formatDateTime(user.created_at)} · Last seen: {formatDateTime(user.last_seen_at)}
                </div>
              </div>

              {#if !isSelf}
                <div class="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={updatingUserId === user.id}
                    on:click={() => toggleUserDisabled(user)}
                    class="glass-control !h-7 !px-2.5 !text-[11px] disabled:opacity-50"
                  >
                    {updatingUserId === user.id
                      ? 'Saving...'
                      : user.is_disabled
                        ? 'Enable'
                        : 'Disable'}
                  </button>
                  <button
                    type="button"
                    on:click={() => {
                      confirmDeleteUser = user;
                      userError = null;
                      userMessage = null;
                    }}
                    class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                  >
                    Delete
                  </button>
                </div>
              {/if}
            </div>
          {/each}
        </div>
      {:else}
        <p class="text-xs text-slate-500">No users registered yet.</p>
      {/if}

      {#if confirmDeleteUser}
        <div
          class="p-4 rounded-[12px] bg-rose-950/50 border border-rose-500/50 space-y-3"
          role="alertdialog"
          aria-labelledby="delete-user-title"
        >
          <div class="space-y-1">
            <h4 id="delete-user-title" class="text-sm font-bold text-rose-200">
              Permanently Delete User?
            </h4>
            <p class="text-xs text-rose-100/90 leading-relaxed">
              This deletion is permanent and cannot be undone. All library entries, watch history,
              ratings, lists, and imports for <span class="font-mono font-semibold">{confirmDeleteUser.email}</span>
              will be permanently removed. If Cloudflare Access still allows this email, a fresh empty
              user will be created on next login.
            </p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={deletingUser}
              on:click={confirmPermanentDeleteUser}
              class="px-3 py-1.5 rounded-[8px] text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white disabled:opacity-50"
            >
              {deletingUser ? 'Deleting...' : 'Yes, Permanently Delete User'}
            </button>
            <button
              type="button"
              disabled={deletingUser}
              on:click={() => (confirmDeleteUser = null)}
              class="glass-control !h-8 !px-3 !text-xs"
            >
              Cancel
            </button>
          </div>
        </div>
      {/if}
    </div>

    <!-- TMDB Anime Overrides (AN-SEG-3) -->
    <div class="glass-card p-6 space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-bold text-white">TMDB Anime Overrides (AN-SEG-3)</h3>
          <p class="text-xs text-slate-400 mt-0.5">
            Force-hide anime leaking into movies/TV, or force-show false positives.
          </p>
        </div>
      </div>

      {#if overrideMessage}
        <div class="p-3 rounded-[10px] bg-emerald-500/15 border border-emerald-400/35 text-xs text-emerald-300">
          {overrideMessage}
        </div>
      {/if}
      {#if overrideError}
        <div class="p-3 rounded-[10px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
          {overrideError}
        </div>
      {/if}

      <!-- Add Override Form -->
      <form
        on:submit|preventDefault={saveOverride}
        class="glass-inset p-4 grid grid-cols-1 sm:grid-cols-4 md:grid-cols-5 gap-3"
      >
        <div>
          <label for="override-kind" class="block text-xs font-medium text-slate-400 mb-1">Kind</label>
          <select
            id="override-kind"
            bind:value={newKind}
            class="glass-input w-full"
          >
            <option value="movie">Movie</option>
            <option value="tv">TV</option>
          </select>
        </div>

        <div>
          <label for="override-tmdb-id" class="block text-xs font-medium text-slate-400 mb-1">TMDB ID</label>
          <input
            id="override-tmdb-id"
            type="number"
            min="1"
            required
            bind:value={newTmdbId}
            placeholder="e.g. 550"
            class="glass-input w-full"
          />
        </div>

        <div>
          <label for="override-action" class="block text-xs font-medium text-slate-400 mb-1">Action</label>
          <select
            id="override-action"
            bind:value={newAction}
            class="glass-input w-full"
          >
            <option value="force_hide">Force Hide (Anime)</option>
            <option value="force_show">Force Show (Not Anime)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="override-note" class="block text-xs font-medium text-slate-400 mb-1">Note (Optional)</label>
          <div class="flex flex-col sm:flex-row gap-2">
            <input
              id="override-note"
              type="text"
              bind:value={newNote}
              placeholder="e.g. False positive keyword"
              class="glass-input w-full"
            />
            <button
              type="submit"
              class="btn-primary-action whitespace-nowrap"
            >
              Add Override
            </button>
          </div>
        </div>
      </form>

      <!-- Overrides Table / List -->
      {#if overrides.length > 0}
        <div class="space-y-2">
          {#each overrides as ov (ov.kind + '-' + ov.tmdb_id)}
            <div class="glass-inset p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div class="space-y-0.5">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase font-bold">
                    {ov.kind}
                  </span>
                  <span class="font-mono font-bold text-white">#{ov.tmdb_id}</span>
                  <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {ov.action === 'force_hide' ? 'bg-rose-500/15 text-rose-300 border border-rose-400/35' : 'bg-emerald-500/15 text-emerald-300 border border-emerald-400/35'}">
                    {ov.action}
                  </span>
                  {#if ov.note}
                    <span class="text-slate-400 italic">"{ov.note}"</span>
                  {/if}
                </div>
                <div class="text-[10px] text-slate-500 font-mono">
                  Updated: {formatDateTime(ov.updated_at)}
                </div>
              </div>

              <div>
                <button
                  type="button"
                  on:click={() => removeOverride(ov.kind, ov.tmdb_id)}
                  class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                >
                  Delete
                </button>
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <p class="text-xs text-slate-500">No TMDB anime segregation overrides configured.</p>
      {/if}
    </div>
  {/if}
</section>
