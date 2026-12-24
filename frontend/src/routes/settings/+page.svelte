<script lang="ts">
  import { onMount, onDestroy } from 'svelte';
  import { api, type ImportRunResponse } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';
  import { clearDiscoverState } from '$lib/stores/discoverState';
  import { toast } from '$lib/stores/toast';
  import { themePreference, setTheme } from '$lib/stores/theme';
  import {
    hideSpoilers,
    setHideSpoilers,
    hideFutureContinueWatching,
    setHideFutureContinueWatching,
    calendarLookaheadDays,
    setCalendarLookaheadDays,
    CALENDAR_LOOKAHEAD_OPTIONS,
    normalizeLookaheadDays,
    continueWatchingSort,
    setContinueWatchingSort,
    normalizeContinueWatchingSort
  } from '$lib/stores/preferences';
  import { DEFAULT_WATCH_REGION, WATCH_REGIONS } from '$lib/utils/regions';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';

  const FALLBACK_TIMEZONES = [
    'UTC',
    'Europe/Zurich',
    'Europe/London',
    'Europe/Berlin',
    'Europe/Paris',
    'America/New_York',
    'America/Chicago',
    'America/Denver',
    'America/Los_Angeles',
    'Asia/Tokyo',
    'Asia/Seoul',
    'Australia/Sydney'
  ];

  const availableTimezones: string[] = (() => {
    try {
      const supported = (Intl as unknown as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.('timeZone');
      return supported && supported.length > 0 ? supported : FALLBACK_TIMEZONES;
    } catch {
      return FALLBACK_TIMEZONES;
    }
  })();

  function detectBrowserTimezone() {
    try {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (tz) timezone = tz;
    } catch {
      // ignore
    }
  }

  let timezone = 'Europe/Zurich';
  let showAdult = false;
  let hideUnmappedAnime = false;
  let showMdblistRatings = true;
  let watchRegion = DEFAULT_WATCH_REGION;
  let saving = false;
  let statusMessage: string | null = null;
  let errorMessage: string | null = null;

  // Imports state (M4)
  let importSource: 'trakt' | 'mal' = 'trakt';
  let selectedFile: File | null = null;
  let uploading = false;
  let uploadError: string | null = null;
  let uploadSuccess: string | null = null;
  let importRuns: ImportRunResponse[] = [];
  let selectedRun: ImportRunResponse | null = null;
  let expandedRunId: string | null = null;
  let importPollTimer: ReturnType<typeof setInterval> | null = null;

  // Danger zone state (Item 5)
  let showDeleteConfirm = false;
  let deletingData = false;
  let deleteError: string | null = null;
  let deleteSuccess: string | null = null;

  // Data export state
  let exportingFormat: 'json' | 'csv' | null = null;

  async function handleExport(format: 'json' | 'csv') {
    exportingFormat = format;
    try {
      const resp = await fetch(`/api/v1/me/export?format=${format}`, {
        credentials: 'same-origin'
      });
      if (!resp.ok) {
        toast.error(`Export failed (${resp.status})`);
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') ?? '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const fallbackName =
        format === 'csv' ? 'monidio-media-library.csv' : 'monidio-media-export.json';
      const filename = match?.[1] ?? fallbackName;

      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${format.toUpperCase()} (${filename})`);
    } catch {
      toast.error('Failed to download export.');
    } finally {
      exportingFormat = null;
    }
  }

  async function handleDeleteAllData() {
    deletingData = true;
    deleteError = null;
    deleteSuccess = null;
    try {
      const res = await api.DELETE('/api/v1/me/data');
      if (res.error) {
        deleteError = 'Failed to delete user data.';
      } else {
        clearDiscoverState('movie');
        clearDiscoverState('tv');
        clearDiscoverState('anime');
        if (typeof sessionStorage !== 'undefined') {
          sessionStorage.clear();
        }
        deleteSuccess =
          'All your library tracking, ratings, watch history, and imports have been permanently deleted.';
        showDeleteConfirm = false;
        await loadImports();
      }
    } catch {
      deleteError = 'An error occurred while deleting data.';
    } finally {
      deletingData = false;
    }
  }

  $: if ($currentUser?.settings && !saving) {
    timezone = $currentUser.settings.timezone ?? 'Europe/Zurich';
    showAdult = Boolean($currentUser.settings.show_adult);
    const prefs = $currentUser.settings.preferences as Record<string, unknown> | undefined;
    const animePrefs = (prefs?.anime as Record<string, unknown> | undefined) ?? undefined;
    hideUnmappedAnime = Boolean(
      prefs?.hide_unmapped_anime ?? animePrefs?.hide_unmapped_anime
    );
    showMdblistRatings =
      typeof prefs?.show_mdblist_ratings === 'boolean' ? prefs.show_mdblist_ratings : true;
    watchRegion =
      typeof prefs?.watch_region === 'string' ? prefs.watch_region : DEFAULT_WATCH_REGION;
    if (typeof prefs?.hide_spoilers === 'boolean' && typeof window !== 'undefined') {
      try {
        if (window.localStorage.getItem('monidio_hide_spoilers') === null) {
          setHideSpoilers(prefs.hide_spoilers);
        }
      } catch {
        setHideSpoilers(prefs.hide_spoilers);
      }
    }
    if (typeof prefs?.hide_future_continue_watching === 'boolean' && typeof window !== 'undefined') {
      try {
        if (window.localStorage.getItem('monidio_hide_future_cw') === null) {
          setHideFutureContinueWatching(prefs.hide_future_continue_watching);
        }
      } catch {
        setHideFutureContinueWatching(prefs.hide_future_continue_watching);
      }
    }
    if (prefs?.calendar_lookahead_days != null && typeof window !== 'undefined') {
      try {
        if (window.localStorage.getItem('monidio_calendar_lookahead_days') === null) {
          setCalendarLookaheadDays(normalizeLookaheadDays(prefs.calendar_lookahead_days));
        }
      } catch {
        setCalendarLookaheadDays(normalizeLookaheadDays(prefs.calendar_lookahead_days));
      }
    }
    if (prefs?.continue_watching_sort != null && typeof window !== 'undefined') {
      try {
        if (window.localStorage.getItem('monidio_cw_sort') === null) {
          setContinueWatchingSort(normalizeContinueWatchingSort(prefs.continue_watching_sort));
        }
      } catch {
        setContinueWatchingSort(normalizeContinueWatchingSort(prefs.continue_watching_sort));
      }
    }
  }

  async function saveSettings() {
    saving = true;
    statusMessage = null;
    errorMessage = null;

    const existingPrefs =
      ($currentUser?.settings?.preferences as Record<string, unknown> | undefined) ?? {};
    const existingAnimePrefs =
      (existingPrefs.anime as Record<string, unknown> | undefined) ?? {};

    const { error } = await api.PATCH('/api/v1/me/settings', {
      body: {
        timezone,
        show_adult: showAdult,
        preferences: {
          ...existingPrefs,
          hide_unmapped_anime: hideUnmappedAnime,
          show_mdblist_ratings: showMdblistRatings,
          watch_region: watchRegion,
          hide_spoilers: $hideSpoilers,
          hide_future_continue_watching: $hideFutureContinueWatching,
          calendar_lookahead_days: $calendarLookaheadDays,
          continue_watching_sort: $continueWatchingSort,
          anime: {
            ...existingAnimePrefs,
            hide_unmapped_anime: hideUnmappedAnime
          }
        }
      }
    });

    if (error) {
      errorMessage = 'Failed to save settings.';
    } else {
      clearDiscoverState('anime');
      await authStore.fetchMe();
      statusMessage = 'Settings saved.';
    }
    saving = false;
  }

  function handleFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    selectedFile = input.files?.[0] ?? null;
    uploadError = null;
  }

  async function loadImports() {
    const { data } = await api.GET('/api/v1/imports', {
      params: { query: { limit: 20 } }
    });
    if (data) {
      importRuns = data.items;
      if (selectedRun) {
        const updated = importRuns.find((r) => r.id === selectedRun?.id);
        if (updated) selectedRun = updated;
      } else if (importRuns.length > 0) {
        selectedRun = importRuns[0];
      }
    }
  }

  async function submitImport() {
    if (!selectedFile) {
      uploadError = 'Please choose a file to upload.';
      return;
    }
    const fileToUpload = selectedFile;
    uploading = true;
    uploadError = null;
    uploadSuccess = null;

    try {
      const { data, error: apiErr, response } = await api.POST('/api/v1/imports/{source}', {
        params: { path: { source: importSource } },
        body: { file: fileToUpload as unknown as string },
        bodySerializer() {
          const formData = new FormData();
          formData.append('file', fileToUpload);
          return formData;
        }
      });

      if (response.status === 413) {
        uploadError = 'File exceeds the 50 MB upload limit (413 Payload Too Large).';
        return;
      }

      if (!response.ok || apiErr || !data) {
        const detail =
          apiErr && typeof apiErr === 'object' && 'detail' in apiErr
            ? String((apiErr as { detail?: unknown }).detail)
            : null;
        uploadError = detail || `Upload rejected (${response.status}).`;
        return;
      }

      uploadSuccess = `Uploaded "${fileToUpload.name}". Import job queued.`;
      selectedFile = null;
      await loadImports();
    } catch {
      uploadError = 'Network error while uploading import file.';
    } finally {
      uploading = false;
    }
  }

  function stopImportPolling() {
    if (importPollTimer !== null) {
      clearInterval(importPollTimer);
      importPollTimer = null;
    }
  }

  $: hasActiveImport = importRuns.some((r) => r.status === 'queued' || r.status === 'running');

  $: if (hasActiveImport) {
    if (importPollTimer === null) {
      importPollTimer = setInterval(() => {
        void loadImports();
      }, 4000);
    }
  } else {
    stopImportPolling();
  }

  onMount(() => {
    loadImports();
  });

  onDestroy(() => {
    stopImportPolling();
  });
</script>

<svelte:head>
  <title>Settings — Monidio Media</title>
</svelte:head>

<section class="space-y-8 max-w-4xl">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-white">Settings</h1>
  </div>

  <form on:submit|preventDefault={saveSettings} class="glass-card p-6 space-y-5">
    <h2 class="text-base font-bold text-white">Preferences</h2>
    <div class="space-y-1 text-sm text-slate-400">
      <p><span class="text-slate-200 font-semibold">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
    </div>

    <div>
      <span class="block text-xs font-medium text-slate-300 mb-1.5">Appearance</span>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="glass-inset p-1 inline-flex items-center gap-1" role="group" aria-label="Theme preference">
          {#each [
            { id: 'system', label: 'System', icon: 'monitor' },
            { id: 'light', label: 'Light', icon: 'sun' },
            { id: 'dark', label: 'Dark', icon: 'moon' }
          ] as opt (opt.id)}
            <button
              type="button"
              aria-pressed={$themePreference === opt.id}
              on:click={() => setTheme(opt.id as 'system' | 'light' | 'dark')}
              class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-xs font-semibold transition-colors {$themePreference === opt.id
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-white'}"
            >
              <Icon name={opt.icon} className="w-3.5 h-3.5" />
              <span>{opt.label}</span>
            </button>
          {/each}
        </div>
        <span class="text-[11px] text-slate-500">Saved locally in this browser.</span>
      </div>
    </div>

    <div>
      <label for="timezone" class="block text-xs font-medium text-slate-300 mb-1.5">Timezone</label>
      <div class="flex flex-col sm:flex-row gap-2">
        <input
          id="timezone"
          type="text"
          list="iana-timezones"
          bind:value={timezone}
          placeholder="Europe/Zurich"
          class="glass-input flex-1"
        />
        <button
          type="button"
          on:click={detectBrowserTimezone}
          class="glass-control shrink-0"
        >
          Use browser timezone
        </button>
      </div>
      <datalist id="iana-timezones">
        {#each availableTimezones as tz (tz)}
          <option value={tz}></option>
        {/each}
      </datalist>
    </div>

    <div>
      <label for="watch-region" class="block text-xs font-medium text-slate-300 mb-1.5">Country</label>
      <select id="watch-region" bind:value={watchRegion} class="glass-input w-full sm:w-72 scroll-mt-28">
        {#each WATCH_REGIONS as region (region.code)}
          <option value={region.code}>{region.name}</option>
        {/each}
      </select>
      <p class="text-xs text-slate-400 mt-1.5">
        Used for &quot;Where to Watch&quot; on movie, TV show and anime pages.
      </p>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <ToggleSwitch id="show-adult" bind:checked={showAdult} />
      <div>
        <label for="show-adult" class="text-sm font-medium text-white cursor-pointer">Show 18+ adult content</label>
        <p class="text-xs text-slate-400 mt-0.5">
          Affects discovery surfaces only (IMDb Discover and Anime Discover/Trending). Titles you already track remain visible.
        </p>
      </div>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <ToggleSwitch id="hide-unmapped-anime" bind:checked={hideUnmappedAnime} />
      <div>
        <label for="hide-unmapped-anime" class="text-sm font-medium text-white cursor-pointer">
          Hide unmapped AniList sub-items
        </label>
        <p class="text-xs text-slate-400 mt-0.5">
          Hides unmapped anime seasons, specials, and franchise relations that are not matched with TMDB in AniBridge to prevent &quot;Anime entry not found&quot; screens.
        </p>
      </div>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <ToggleSwitch id="show-mdblist-ratings" bind:checked={showMdblistRatings} />
      <div>
        <label for="show-mdblist-ratings" class="text-sm font-medium text-white cursor-pointer">
          Show extra ratings from MDBList
        </label>
        <p class="text-xs text-slate-400 mt-0.5">
          Displays Rotten Tomatoes, Metacritic, Letterboxd, and Trakt ratings on Movie, TV Show, and Anime detail pages when an MDBList API key is configured.
        </p>
      </div>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <ToggleSwitch
        id="hide-spoilers"
        checked={$hideSpoilers}
        on:change={(e) => setHideSpoilers(e.detail)}
      />
      <div>
        <label for="hide-spoilers" class="text-sm font-medium text-white cursor-pointer">
          Hide spoilers
        </label>
        <p class="text-xs text-slate-400 mt-0.5">
          Blurs unwatched episode thumbnails, titles, and summaries (click to reveal), and blurs unwatched movie descriptions.
        </p>
      </div>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <ToggleSwitch
        id="hide-future-cw"
        checked={$hideFutureContinueWatching}
        on:change={(e) => setHideFutureContinueWatching(e.detail)}
      />
      <div>
        <label for="hide-future-cw" class="text-sm font-medium text-white cursor-pointer">
          Hide future-scheduled episodes from Continue Watching
        </label>
        <p class="text-xs text-slate-400 mt-0.5">
          Hides airing shows and anime from Continue Watching once you are caught up on all released episodes.
        </p>
      </div>
    </div>

    <div class="pt-2 space-y-1.5">
      <span class="block text-xs font-medium text-slate-300">Calendar look-ahead window</span>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="glass-inset p-1 inline-flex items-center gap-1" role="group" aria-label="Calendar look-ahead window">
          {#each CALENDAR_LOOKAHEAD_OPTIONS as days (days)}
            <button
              type="button"
              aria-pressed={$calendarLookaheadDays === days}
              on:click={() => setCalendarLookaheadDays(days)}
              class="px-3 py-1.5 rounded-full text-xs font-semibold transition-colors {$calendarLookaheadDays === days
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-white'}"
            >
              {days} days
            </button>
          {/each}
        </div>
        <span class="text-[11px] text-slate-500">Default window in Calendar list view (up to 90 days).</span>
      </div>
    </div>

    <div class="pt-2 space-y-1.5">
      <span class="block text-xs font-medium text-slate-300">Continue Watching default sort</span>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="glass-inset p-1 inline-flex items-center gap-1" role="group" aria-label="Continue Watching default sort">
          {#each [
            { id: 'last_watched', label: 'Last episode watched' },
            { id: 'created_at', label: 'Last added' }
          ] as opt (opt.id)}
            <button
              type="button"
              aria-pressed={$continueWatchingSort === opt.id}
              on:click={() => setContinueWatchingSort(opt.id as 'last_watched' | 'created_at')}
              class="px-3 py-1.5 rounded-full text-xs font-semibold transition-colors {$continueWatchingSort === opt.id
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-white'}"
            >
              {opt.label}
            </button>
          {/each}
        </div>
        <span class="text-[11px] text-slate-500">Used on Discover and Continue Watching.</span>
      </div>
    </div>

    {#if statusMessage}
      <p class="text-xs text-emerald-400 font-medium">{statusMessage}</p>
    {/if}
    {#if errorMessage}
      <p class="text-xs text-rose-400 font-medium">{errorMessage}</p>
    {/if}

    <button
      type="submit"
      disabled={saving}
      class="btn-primary-action disabled:opacity-50"
    >
      {saving ? 'Saving...' : 'Save Settings'}
    </button>
  </form>

  <!-- Data Imports Section (M4) -->
  <div class="glass-card p-6 space-y-5">
    <div>
      <h2 class="text-base font-bold text-white">Import Watch History &amp; Lists</h2>
      <p class="text-xs text-slate-400 mt-0.5">
        Re-uploading is idempotent. Most recent change wins; watch events within ±1h are deduplicated.
      </p>
    </div>

    <form on:submit|preventDefault={submitImport} class="glass-inset p-4 space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div>
          <label for="import-source" class="block text-xs font-medium text-slate-300 mb-1.5">Source</label>
          <select
            id="import-source"
            bind:value={importSource}
            class="glass-input w-full"
          >
            <option value="trakt">Trakt (.zip, .json)</option>
            <option value="mal">MyAnimeList (.xml, .xml.gz)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="import-file" class="block text-xs font-medium text-slate-300 mb-1.5">
            Export File
            <span class="text-slate-400 font-normal">
              (Max 50 MB upload · Max 500 MB / 1,000 files decompressed)
            </span>
          </label>
          <input
            id="import-file"
            type="file"
            accept={importSource === 'trakt' ? '.zip,.json' : '.xml,.gz'}
            on:change={handleFileChange}
            class="glass-input w-full !py-1.5 file:mr-3 file:py-1 file:px-2.5 file:rounded-[8px] file:border-0 file:text-xs file:font-semibold file:bg-indigo-500/20 file:text-indigo-300"
          />
        </div>
      </div>

      {#if uploadError}
        <div class="p-3 rounded-[12px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
          {uploadError}
        </div>
      {/if}
      {#if uploadSuccess}
        <div class="p-3 rounded-[12px] bg-emerald-500/15 border border-emerald-400/35 text-xs text-emerald-300">
          {uploadSuccess}
        </div>
      {/if}

      <button
        type="submit"
        disabled={uploading}
        class="btn-primary-action disabled:opacity-50"
      >
        {uploading ? 'Uploading...' : `Upload ${importSource.toUpperCase()} Export`}
      </button>
    </form>
  </div>

  <!-- Recent Import Runs -->
  <div class="glass-card p-6 space-y-4">
    <div class="flex items-center justify-between">
      <div>
        <h2 class="text-base font-bold text-white">Recent Import Runs</h2>
        <p class="text-xs text-slate-400 mt-0.5">
          Execution history and reconciliation reports for your uploaded exports.
        </p>
      </div>
      <div class="flex items-center gap-2">
        {#if hasActiveImport}
          <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-400/35">
            <span class="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse"></span>
            Live
          </span>
        {/if}
        <button
          type="button"
          on:click={loadImports}
          class="glass-control !h-8 !px-3"
        >
          Refresh
        </button>
      </div>
    </div>

    {#if importRuns.length === 0}
      <div class="glass-inset p-6 text-center text-xs text-slate-500">
        No import runs recorded yet.
      </div>
    {:else}
      <div class="divide-y divide-white/[0.06] border border-white/[0.08] rounded-[14px] overflow-hidden bg-[#080a12]/60">
        {#each importRuns as run (run.id)}
          {@const isExpanded = expandedRunId === run.id}
          <div class="transition-colors hover:bg-white/[0.02]">
            <div class="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <!-- Left: Status dot, Source, Filename, Timestamp -->
              <div class="flex items-start sm:items-center gap-3 min-w-0">
                <span
                  class="mt-1.5 sm:mt-0 w-2 h-2 rounded-full shrink-0 {run.status === 'done'
                    ? 'bg-emerald-400'
                    : run.status === 'failed'
                      ? 'bg-rose-400'
                      : 'bg-amber-400 animate-pulse'}"
                  title={run.status}
                ></span>

                <div class="min-w-0 space-y-0.5">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="text-[11px] font-mono uppercase tracking-wider font-semibold text-slate-300">
                      {run.source}
                    </span>
                    <span class="text-slate-600">·</span>
                    <span class="text-xs font-semibold text-slate-100 break-all">
                      {run.file_name}
                    </span>
                    <span class="text-[11px] font-mono text-slate-500 capitalize">
                      ({run.status})
                    </span>
                  </div>
                  <p class="text-[11px] font-mono text-slate-500">
                    {new Date(run.started_at).toLocaleString()}
                  </p>
                </div>
              </div>

              <!-- Right: Uniform Monochrome Metric Strip + Report Toggle -->
              <div class="flex flex-wrap items-center gap-3 lg:justify-end">
                <div class="w-full sm:w-auto grid grid-cols-3 sm:grid-cols-6 divide-x divide-white/[0.07] border border-white/[0.07] rounded-[10px] bg-black/30 text-[11px]">
                  {#each [
                    { label: 'Imported', val: run.counts?.imported ?? 0 },
                    { label: 'Updated', val: run.counts?.updated ?? 0 },
                    { label: 'Skipped', val: run.counts?.skipped ?? 0 },
                    { label: 'Unmatched', val: run.counts?.unmatched ?? 0 },
                    { label: 'Ambiguous', val: run.counts?.ambiguous ?? 0 },
                    { label: 'Anime Skip', val: run.counts?.anime_skipped ?? 0 }
                  ] as stat (stat.label)}
                    <div class="px-2.5 py-1.5 flex flex-col items-center justify-center">
                      <span class="text-[10px] text-slate-500">{stat.label}</span>
                      <span class="font-mono font-semibold {stat.val > 0 ? 'text-slate-100' : 'text-slate-600'}">
                        {stat.val}
                      </span>
                    </div>
                  {/each}
                </div>

                <button
                  type="button"
                  on:click={() => (expandedRunId = isExpanded ? null : run.id)}
                  class="glass-control !h-8 !px-3"
                >
                  <span>{isExpanded ? 'Hide Report' : 'Report'}</span>
                  <Icon
                    name="chevron-down"
                    className="w-3.5 h-3.5 text-slate-400 transition-transform duration-150 {isExpanded ? 'rotate-180' : ''}"
                  />
                </button>
              </div>
            </div>

            {#if isExpanded}
              <div class="px-4 pb-4 pt-3 border-t border-white/[0.06] bg-black/25 space-y-3 text-xs">
                {#if run.report?.error}
                  <div class="p-3 rounded-[10px] border border-rose-500/30 bg-rose-500/10 text-rose-200 font-mono text-[11px]">
                    {run.report.error}
                  </div>
                {/if}

                {#if (run.report?.warnings?.length ?? 0) > 0 || (run.report?.anime_skipped_count ?? 0) > 0}
                  <div class="p-3 rounded-[10px] border border-amber-500/25 bg-amber-500/[0.07] text-slate-200 space-y-1">
                    {#each run.report?.warnings ?? [] as warning}
                      <p class="text-xs text-amber-200/90">{warning}</p>
                    {/each}
                    {#if (run.report?.anime_skipped_titles?.length ?? 0) > 0}
                      <p class="text-[11px] font-mono text-slate-400 pt-1">
                        Skipped titles: {run.report?.anime_skipped_titles?.join(', ')}
                      </p>
                    {/if}
                  </div>
                {/if}

                {#if run.report?.ambiguous && run.report.ambiguous.length > 0}
                  <div class="space-y-1.5">
                    <span class="bento-label !text-[10px]">Ambiguous Entries ({run.report.ambiguous.length})</span>
                    <div class="max-h-44 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] rounded-[10px] bg-[#06070b]/60">
                      {#each run.report.ambiguous as item}
                        <div class="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px]">
                          <span class="font-medium text-slate-200">
                            {item.title}
                            {#if item.external_id}
                              <span class="font-mono text-slate-500">(#{item.external_id})</span>
                            {/if}
                          </span>
                          <span class="text-slate-400 font-mono">
                            {item.reason}
                            {#if item.matching_anilist_ids?.length}
                              (AniList: {item.matching_anilist_ids.join(', ')})
                            {/if}
                          </span>
                        </div>
                      {/each}
                    </div>
                  </div>
                {/if}

                {#if run.report?.unmatched && run.report.unmatched.length > 0}
                  <div class="space-y-1.5">
                    <span class="bento-label !text-[10px]">Unmatched Entries ({run.report.unmatched.length})</span>
                    <div class="max-h-44 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] rounded-[10px] bg-[#06070b]/60">
                      {#each run.report.unmatched as item}
                        <div class="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px]">
                          <span class="font-medium text-slate-200">
                            {item.title}
                            {#if item.external_id}
                              <span class="font-mono text-slate-500">(#{item.external_id})</span>
                            {/if}
                          </span>
                          <span class="text-slate-400">{item.reason}</span>
                        </div>
                      {/each}
                    </div>
                  </div>
                {/if}
              </div>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Data Export -->
  <div class="glass-card p-6 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div>
        <h2 class="text-base font-bold text-white">Export Your Data</h2>
        <p class="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
          Download a portable copy of your library, ratings, watch history, and custom lists as JSON,
          or export your library as a spreadsheet-ready CSV.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <button
          type="button"
          disabled={exportingFormat !== null}
          on:click={() => handleExport('json')}
          class="btn-primary-action disabled:opacity-50"
        >
          {exportingFormat === 'json' ? 'Exporting...' : 'Export Full Data (JSON)'}
        </button>
        <button
          type="button"
          disabled={exportingFormat !== null}
          on:click={() => handleExport('csv')}
          class="glass-control disabled:opacity-50"
        >
          {exportingFormat === 'csv' ? 'Exporting...' : 'Export Library (CSV)'}
        </button>
      </div>
    </div>
  </div>

  <!-- Danger Zone — Delete My Data (Item 5) -->
  <div class="glass-card p-6 border-rose-500/25 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div>
        <h2 class="text-base font-bold text-rose-400 flex items-center gap-2">
          <Icon name="alert-triangle" className="w-4 h-4 text-rose-400 shrink-0" />
          <span>Danger Zone — Delete My Data</span>
        </h2>
        <p class="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
          Permanently delete all your library entries, watch history, ratings, custom lists, and import records.
          Your user account, settings, and empty built-in Favourites list will be preserved.
        </p>
      </div>
      {#if !showDeleteConfirm}
        <button
          type="button"
          on:click={() => {
            showDeleteConfirm = true;
            deleteError = null;
            deleteSuccess = null;
          }}
          class="px-3.5 py-1.5 rounded-[10px] bg-rose-500/20 text-rose-300 border border-rose-500/40 text-xs font-semibold hover:bg-rose-500/30 transition-colors shrink-0"
        >
          Delete All Data
        </button>
      {/if}
    </div>

    {#if deleteSuccess}
      <div class="p-3 rounded-[10px] bg-emerald-500/15 border border-emerald-400/30 text-xs text-emerald-300">
        {deleteSuccess}
      </div>
    {/if}

    {#if deleteError}
      <div class="p-3 rounded-[10px] bg-rose-500/15 border border-rose-400/30 text-xs text-rose-300">
        {deleteError}
      </div>
    {/if}

    {#if showDeleteConfirm}
      <div class="p-4 rounded-[12px] bg-rose-950/40 border border-rose-500/40 space-y-3">
        <p class="text-xs text-rose-200 font-semibold">
          Are you absolutely sure? This action cannot be undone. All watched events, ratings, notes, and custom lists will be erased immediately.
        </p>
        <div class="flex items-center gap-3">
          <button
            type="button"
            disabled={deletingData}
            on:click={handleDeleteAllData}
            class="px-4 py-1.5 rounded-[8px] bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs disabled:opacity-50 transition-colors"
          >
            {deletingData ? 'Deleting...' : 'Yes, Permanently Delete Everything'}
          </button>
          <button
            type="button"
            disabled={deletingData}
            on:click={() => (showDeleteConfirm = false)}
            class="px-3 py-1.5 rounded-[8px] bg-white/[0.08] hover:bg-white/[0.12] text-slate-300 font-medium text-xs transition-colors"
          >
            Cancel
          </button>
        </div>
      </div>
    {/if}
  </div>
</section>
