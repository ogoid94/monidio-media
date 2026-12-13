<script lang="ts">
  import {
    api,
    type LanesStatusResponse,
    type BackupHistoryResponse,
    type IngestionRunsResponse,
    type CacheMetrics,
    type TmdbOverrideItem
  } from '$lib/api';
  import { isAdmin, authLoading } from '$lib/stores/auth';

  let lanes: LanesStatusResponse | null = null;
  let caches: Record<string, CacheMetrics> = {};
  let backups: BackupHistoryResponse | null = null;
  let ingestionRuns: IngestionRunsResponse | null = null;
  let overrides: TmdbOverrideItem[] = [];
  let loadingData = false;
  let jobMessage: string | null = null;
  let jobError: string | null = null;
  let overrideMessage: string | null = null;
  let overrideError: string | null = null;

  let newKind: 'movie' | 'tv' = 'movie';
  let newTmdbId: number | '' = '';
  let newAction: 'force_show' | 'force_hide' = 'force_hide';
  let newNote = '';

  const JOB_TYPES = [
    { type: 'anilist_ingest', label: 'AniList Sync' },
    { type: 'mal_sync', label: 'MAL Sync' },
    { type: 'imdb_refresh', label: 'IMDb Refresh' },
    { type: 'anibridge_sync', label: 'AniBridge Sync' },
    { type: 'tmdb_refresh_library', label: 'TMDB Library Refresh' }
  ];

  async function loadAdminStatus() {
    loadingData = true;
    const [lanesRes, cacheRes, backupsRes, ingestionRes, overridesRes] = await Promise.all([
      api.GET('/api/v1/admin/jobs/lanes'),
      api.GET('/api/v1/admin/cache'),
      api.GET('/api/v1/admin/backups', { params: { query: { limit: 20 } } }),
      api.GET('/api/v1/admin/ingestion-runs', { params: { query: { limit: 5 } } }),
      api.GET('/api/v1/admin/overrides')
    ]);
    if (lanesRes.data) lanes = lanesRes.data;
    if (cacheRes.data) caches = cacheRes.data;
    if (backupsRes.data) backups = backupsRes.data;
    if (ingestionRes.data) ingestionRuns = ingestionRes.data;
    if (overridesRes.data) overrides = overridesRes.data.items;
    loadingData = false;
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
      await loadAdminStatus();
    }
  }

  $: if (!$authLoading && $isAdmin && !lanes && !loadingData) {
    loadAdminStatus();
  }
</script>

<svelte:head>
  <title>Administration — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex items-center justify-between">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Administration</h1>
      <p class="text-sm text-slate-400 mt-1">
        System health, background job execution lanes, cache stats, and backups.
      </p>
    </div>
    {#if $isAdmin}
      <button
        type="button"
        on:click={loadAdminStatus}
        class="glass-control"
      >
        Refresh
      </button>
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
          <button
            type="button"
            on:click={() => triggerJob(job.type)}
            class="btn-primary-action"
          >
            Run {job.label}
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
        <h3 class="text-base font-bold text-white">
          Backup History (Total: {backups.summary.total_runs})
        </h3>
        {#if backups.items.length}
          <div class="space-y-2">
            {#each backups.items as run}
              <div class="glass-inset p-3 text-xs flex flex-wrap justify-between gap-2 font-mono">
                <span class="font-medium text-slate-200 break-all">
                  [{run.status.toUpperCase()}] {run.file_name ?? 'No file'}
                </span>
                <span class="text-slate-400">
                  {run.size_bytes != null ? `${(run.size_bytes / 1024).toFixed(1)} KB` : '—'} · {run.started_at}
                </span>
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
            {#each ingestionRuns.items.slice(0, 5) as run}
              <div class="glass-inset p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div class="space-y-1">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {run.status === 'done' ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-400/35' : run.status === 'failed' ? 'bg-rose-500/15 text-rose-300 border border-rose-400/35' : 'bg-amber-500/15 text-amber-300 border border-amber-400/35'}">
                      {run.status}
                    </span>
                    <span class="font-bold text-white">{run.source.toUpperCase()}</span>
                    {#if run.counts && Object.keys(run.counts).length > 0}
                      <span class="text-slate-400 font-mono">({JSON.stringify(run.counts)})</span>
                    {/if}
                  </div>
                  {#if run.log_tail}
                    <p class="text-[11px] text-slate-400 font-mono truncate max-w-xl">{run.log_tail}</p>
                  {/if}
                </div>
                <div class="text-[11px] text-slate-500 font-mono whitespace-nowrap">
                  {run.started_at}
                </div>
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-slate-500">No catalog ingestion runs recorded yet.</p>
        {/if}
      </div>
    {/if}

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
                  Updated: {ov.updated_at}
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
