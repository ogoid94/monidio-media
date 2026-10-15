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
    { type: 'anilist_ingest', label: 'AniList Ingest' },
    { type: 'mal_sync', label: 'MAL Sync' },
    { type: 'imdb_refresh', label: 'IMDb Refresh' },
    { type: 'anilist_airing', label: 'AniList Airing' },
    { type: 'tmdb_refresh_library', label: 'TMDB Library Refresh' }
  ];

  async function loadAdminStatus() {
    loadingData = true;
    const [lanesRes, cacheRes, backupsRes, ingestionRes, overridesRes] = await Promise.all([
      api.GET('/api/v1/admin/jobs/lanes'),
      api.GET('/api/v1/admin/cache'),
      api.GET('/api/v1/admin/backups', { params: { query: { limit: 20 } } }),
      api.GET('/api/v1/admin/ingestion-runs', { params: { query: { limit: 20 } } }),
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

  let malFullHistory = false;

  async function triggerJob(type: string) {
    jobMessage = null;
    jobError = null;
    const { data, response } = await api.POST('/api/v1/admin/jobs', {
      body: {
        type,
        payload: type === 'mal_sync' ? { full_history: malFullHistory } : undefined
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
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Administration</h1>
      <p class="text-sm text-neutral-400 mt-1">
        System health, background job execution lanes, cache stats, and backups.
      </p>
    </div>
    {#if $isAdmin}
      <button
        type="button"
        on:click={loadAdminStatus}
        class="px-3 py-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-200"
      >
        Refresh
      </button>
    {/if}
  </div>

  {#if $authLoading}
    <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400 text-sm">
      Checking permissions...
    </div>
  {:else if !$isAdmin}
    <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center space-y-2">
      <h3 class="text-base font-semibold text-rose-400">Access Restricted</h3>
      <p class="text-xs text-neutral-400">
        You do not have administrative privileges.
      </p>
    </div>
  {:else}
    {#if backups?.warnings?.length}
      <div class="p-4 rounded-xl bg-amber-950/30 border border-amber-700/50 space-y-1">
        {#each backups.warnings as warning}
          <p class="text-xs font-medium text-amber-300">{warning}</p>
        {/each}
      </div>
    {/if}

    <!-- Trigger Jobs -->
    <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
      <h3 class="text-base font-semibold text-neutral-200">Trigger Background Jobs</h3>
      <div class="flex flex-wrap items-center gap-3">
        {#each JOB_TYPES as job}
          <div class="flex items-center gap-2">
            <button
              type="button"
              on:click={() => triggerJob(job.type)}
              class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-medium text-white"
            >
              Run {job.label}
            </button>
            {#if job.type === 'mal_sync'}
              <label class="flex items-center gap-1.5 text-xs text-neutral-300 select-none cursor-pointer">
                <input
                  type="checkbox"
                  bind:checked={malFullHistory}
                  class="rounded bg-neutral-950 border-neutral-700 text-indigo-600 focus:ring-indigo-500"
                />
                Full history (1965→now)
              </label>
            {/if}
          </div>
        {/each}
      </div>
      {#if jobMessage}
        <p class="text-xs text-emerald-400">{jobMessage}</p>
      {/if}
      {#if jobError}
        <p class="text-xs text-rose-400">{jobError}</p>
      {/if}
    </div>

    <!-- Job Lanes -->
    {#if lanes}
      <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
        {#each Object.entries(lanes) as [laneName, laneData]}
          <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
            <div class="flex items-center justify-between">
              <h3 class="text-base font-semibold text-neutral-200 uppercase">{laneName} Lane</h3>
              <span class="text-xs text-neutral-400">
                Running: {laneData.running} / {laneData.concurrency_limit} · Queued: {laneData.queued}
              </span>
            </div>
            {#if laneData.jobs?.length}
              <div class="space-y-2">
                {#each laneData.jobs as job}
                  <div class="p-2.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs flex justify-between">
                    <span>{job.type} ({job.status}) · attempts: {job.attempts}</span>
                    <span class="text-neutral-400">
                      hb: {job.heartbeat_age_seconds != null ? `${job.heartbeat_age_seconds}s` : '—'}
                    </span>
                  </div>
                {/each}
              </div>
            {:else}
              <p class="text-xs text-neutral-500">No active jobs in this lane.</p>
            {/if}
          </div>
        {/each}
      </div>
    {/if}

    <!-- Cache Stats -->
    <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
      <h3 class="text-base font-semibold text-neutral-200">In-Memory Caches</h3>
      <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
        {#each Object.values(caches) as c}
          <div class="p-3 rounded-lg bg-neutral-950 border border-neutral-800 text-xs space-y-1">
            <div class="font-semibold text-neutral-200">{c.name}</div>
            <div class="text-neutral-400">Entries: {c.size} / {c.maxsize}</div>
            <div class="text-neutral-400">Hit Rate: {(c.hit_rate * 100).toFixed(1)}% ({c.hits}H / {c.misses}M)</div>
          </div>
        {/each}
      </div>
    </div>

    <!-- Backup History -->
    {#if backups}
      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
        <h3 class="text-base font-semibold text-neutral-200">
          Backup History (Total: {backups.summary.total_runs})
        </h3>
        {#if backups.items.length}
          <div class="space-y-2">
            {#each backups.items as run}
              <div class="p-3 rounded-lg bg-neutral-950 border border-neutral-800 text-xs flex flex-wrap justify-between gap-2">
                <span class="font-medium text-neutral-200">
                  [{run.status.toUpperCase()}] {run.file_name ?? 'No file'}
                </span>
                <span class="text-neutral-400">
                  {run.size_bytes != null ? `${(run.size_bytes / 1024).toFixed(1)} KB` : '—'} · {run.started_at}
                </span>
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-neutral-500">No backup runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <!-- Ingestion Runs History (M1) -->
    {#if ingestionRuns}
      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
        <h3 class="text-base font-semibold text-neutral-200">Catalog Ingestion Runs</h3>
        {#if ingestionRuns.items.length}
          <div class="space-y-2">
            {#each ingestionRuns.items as run}
              <div class="p-3 rounded-lg bg-neutral-950 border border-neutral-800 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div class="space-y-1">
                  <div class="flex items-center gap-2">
                    <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {run.status === 'done' ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50' : run.status === 'failed' ? 'bg-rose-950 text-rose-400 border border-rose-800/50' : 'bg-amber-950 text-amber-400 border border-amber-800/50'}">
                      {run.status}
                    </span>
                    <span class="font-semibold text-neutral-200">{run.source.toUpperCase()}</span>
                    {#if run.counts && Object.keys(run.counts).length > 0}
                      <span class="text-neutral-400">({JSON.stringify(run.counts)})</span>
                    {/if}
                  </div>
                  {#if run.log_tail}
                    <p class="text-[11px] text-neutral-400 truncate max-w-xl">{run.log_tail}</p>
                  {/if}
                </div>
                <div class="text-[11px] text-neutral-500 whitespace-nowrap">
                  {run.started_at}
                </div>
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-xs text-neutral-500">No catalog ingestion runs recorded yet.</p>
        {/if}
      </div>
    {/if}

    <!-- TMDB Anime Overrides (AN-SEG-3) -->
    <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-semibold text-neutral-200">TMDB Anime Overrides (AN-SEG-3)</h3>
          <p class="text-xs text-neutral-400 mt-0.5">
            Force-hide anime leaking into movies/TV, or force-show false positives.
          </p>
        </div>
      </div>

      {#if overrideMessage}
        <div class="p-3 rounded-lg bg-emerald-950/40 border border-emerald-800/60 text-xs text-emerald-300">
          {overrideMessage}
        </div>
      {/if}
      {#if overrideError}
        <div class="p-3 rounded-lg bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
          {overrideError}
        </div>
      {/if}

      <!-- Add Override Form -->
      <form
        on:submit|preventDefault={saveOverride}
        class="p-4 rounded-lg bg-neutral-950 border border-neutral-800 grid grid-cols-1 sm:grid-cols-4 md:grid-cols-5 gap-3"
      >
        <div>
          <label for="override-kind" class="block text-xs font-medium text-neutral-400 mb-1">Kind</label>
          <select
            id="override-kind"
            bind:value={newKind}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          >
            <option value="movie">Movie</option>
            <option value="tv">TV</option>
          </select>
        </div>

        <div>
          <label for="override-tmdb-id" class="block text-xs font-medium text-neutral-400 mb-1">TMDB ID</label>
          <input
            id="override-tmdb-id"
            type="number"
            min="1"
            required
            bind:value={newTmdbId}
            placeholder="e.g. 550"
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          />
        </div>

        <div>
          <label for="override-action" class="block text-xs font-medium text-neutral-400 mb-1">Action</label>
          <select
            id="override-action"
            bind:value={newAction}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          >
            <option value="force_hide">Force Hide (Anime)</option>
            <option value="force_show">Force Show (Not Anime)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="override-note" class="block text-xs font-medium text-neutral-400 mb-1">Note (Optional)</label>
          <div class="flex gap-2">
            <input
              id="override-note"
              type="text"
              bind:value={newNote}
              placeholder="e.g. False positive keyword"
              class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
            />
            <button
              type="submit"
              class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white whitespace-nowrap transition-colors"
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
            <div class="p-3 rounded-lg bg-neutral-950 border border-neutral-800 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div class="space-y-0.5">
                <div class="flex items-center gap-2">
                  <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] bg-neutral-800 text-neutral-300">
                    {ov.kind}
                  </span>
                  <span class="font-semibold text-neutral-200">#{ov.tmdb_id}</span>
                  <span class="font-bold uppercase px-1.5 py-0.5 rounded text-[10px] {ov.action === 'force_hide' ? 'bg-rose-950 text-rose-400 border border-rose-800/50' : 'bg-emerald-950 text-emerald-400 border border-emerald-800/50'}">
                    {ov.action}
                  </span>
                  {#if ov.note}
                    <span class="text-neutral-400 italic">"{ov.note}"</span>
                  {/if}
                </div>
                <div class="text-[10px] text-neutral-500">
                  Updated: {ov.updated_at}
                </div>
              </div>

              <div>
                <button
                  type="button"
                  on:click={() => removeOverride(ov.kind, ov.tmdb_id)}
                  class="px-2.5 py-1 rounded bg-rose-950/30 hover:bg-rose-900/50 border border-rose-800/50 text-[11px] font-medium text-rose-300 transition-colors"
                >
                  Delete
                </button>
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <p class="text-xs text-neutral-500">No TMDB anime segregation overrides configured.</p>
      {/if}
    </div>
  {/if}
</section>
