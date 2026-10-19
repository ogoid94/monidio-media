<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ImportRunResponse, type DismissalItemResponse } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';

  let timezone = 'Europe/Zurich';
  let theme: 'system' | 'dark' | 'light' = 'system';
  let defaultPage = '/anime';
  let showAdult = false;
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

  // Recommendation Preferences state (M6, D-3)
  let recSection: 'anime' | 'movie' | 'tv' = 'anime';

  let animeLikedGenres: string[] = [];
  let animeExcludedGenres: string[] = [];
  let animeExcludedTags: string[] = [];
  let animeExcludedFormats: string[] = [];
  let animeMinScore: string = '';
  let animeYearFrom: string = '';
  let animeYearTo: string = '';

  let movieLikedGenres: string[] = [];
  let movieExcludedGenres: string[] = [];
  let movieMinScore: string = '';
  let movieYearFrom: string = '';
  let movieYearTo: string = '';

  let tvLikedGenres: string[] = [];
  let tvExcludedGenres: string[] = [];
  let tvMinScore: string = '';
  let tvYearFrom: string = '';
  let tvYearTo: string = '';

  let tagInput = '';
  let savingPreferences = false;
  let prefStatusMessage: string | null = null;
  let prefErrorMessage: string | null = null;

  // Dismissals state (M6, D-7)
  let dismissals: DismissalItemResponse[] = [];
  let loadingDismissals = false;
  let restoringMediaId: string | null = null;
  let dismissalStatusMessage: string | null = null;
  let dismissalErrorMessage: string | null = null;

  const ANIME_GENRES = [
    'Action', 'Adventure', 'Comedy', 'Drama', 'Ecchi', 'Fantasy', 'Horror',
    'Mahou Shoujo', 'Mecha', 'Music', 'Mystery', 'Psychological', 'Romance',
    'Sci-Fi', 'Slice of Life', 'Sports', 'Supernatural', 'Thriller'
  ];

  const ANIME_FORMATS = ['TV', 'TV_SHORT', 'MOVIE', 'SPECIAL', 'OVA', 'ONA', 'MUSIC'];

  const MOVIE_GENRES = [
    'Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Fantasy', 'History', 'Horror', 'Music', 'Mystery',
    'Romance', 'Science Fiction', 'TV Movie', 'Thriller', 'War', 'Western'
  ];

  const TV_GENRES = [
    'Action & Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Kids', 'Mystery', 'News', 'Reality',
    'Sci-Fi & Fantasy', 'Soap', 'Talk', 'War & Politics', 'Western'
  ];

  $: if ($currentUser?.settings && !saving) {
    timezone = $currentUser.settings.timezone ?? 'Europe/Zurich';
    theme = ($currentUser.settings.theme as 'system' | 'dark' | 'light') ?? 'system';
    defaultPage = $currentUser.settings.default_page ?? '/anime';
    showAdult = Boolean($currentUser.settings.show_adult);
  }

  async function saveSettings() {
    saving = true;
    statusMessage = null;
    errorMessage = null;

    const { error } = await api.PATCH('/api/v1/me/settings', {
      body: {
        timezone,
        theme,
        default_page: defaultPage,
        show_adult: showAdult
      }
    });

    if (error) {
      errorMessage = 'Failed to save settings.';
    } else {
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

  let lastSyncedVersion: number | null = null;

  $: if ($currentUser?.settings && !savingPreferences && $currentUser.data_version !== lastSyncedVersion) {
    lastSyncedVersion = $currentUser.data_version;
    const prefs = ($currentUser.settings.preferences || {}) as any;
    const a = prefs.anime || {};
    animeLikedGenres = a.liked_genres || [];
    animeExcludedGenres = a.excluded_genres || [];
    animeExcludedTags = a.excluded_tags || [];
    animeExcludedFormats = a.excluded_formats || [];
    animeMinScore = a.min_score != null ? String(a.min_score) : '';
    animeYearFrom = a.year_from != null ? String(a.year_from) : '';
    animeYearTo = a.year_to != null ? String(a.year_to) : '';

    const m = prefs.movie || {};
    movieLikedGenres = m.liked_genres || [];
    movieExcludedGenres = m.excluded_genres || [];
    movieMinScore = m.min_score != null ? String(m.min_score) : '';
    movieYearFrom = m.year_from != null ? String(m.year_from) : '';
    movieYearTo = m.year_to != null ? String(m.year_to) : '';

    const t = prefs.tv || {};
    tvLikedGenres = t.liked_genres || [];
    tvExcludedGenres = t.excluded_genres || [];
    tvMinScore = t.min_score != null ? String(t.min_score) : '';
    tvYearFrom = t.year_from != null ? String(t.year_from) : '';
    tvYearTo = t.year_to != null ? String(t.year_to) : '';
  }

  async function savePreferences() {
    savingPreferences = true;
    prefStatusMessage = null;
    prefErrorMessage = null;

    try {
      const { error } = await api.PATCH('/api/v1/me/settings', {
        body: {
          preferences: {
            anime: {
              liked_genres: animeLikedGenres,
              excluded_genres: animeExcludedGenres,
              excluded_tags: animeExcludedTags,
              excluded_formats: animeExcludedFormats,
              min_score: animeMinScore ? Number(animeMinScore) : null,
              year_from: animeYearFrom ? Number(animeYearFrom) : null,
              year_to: animeYearTo ? Number(animeYearTo) : null
            },
            movie: {
              liked_genres: movieLikedGenres,
              excluded_genres: movieExcludedGenres,
              min_score: movieMinScore ? Number(movieMinScore) : null,
              year_from: movieYearFrom ? Number(movieYearFrom) : null,
              year_to: movieYearTo ? Number(movieYearTo) : null
            },
            tv: {
              liked_genres: tvLikedGenres,
              excluded_genres: tvExcludedGenres,
              min_score: tvMinScore ? Number(tvMinScore) : null,
              year_from: tvYearFrom ? Number(tvYearFrom) : null,
              year_to: tvYearTo ? Number(tvYearTo) : null
            }
          }
        }
      });

      if (error) {
        prefErrorMessage = 'Failed to save recommendation preferences.';
      } else {
        const updated = await authStore.fetchMe();
        if (updated?.data_version != null) {
          lastSyncedVersion = updated.data_version;
        }
        prefStatusMessage = 'Recommendation preferences saved.';
      }
    } catch {
      prefErrorMessage = 'Error saving recommendation preferences.';
    } finally {
      savingPreferences = false;
    }
  }

  function toggleLiked(section: 'anime' | 'movie' | 'tv', genre: string) {
    if (section === 'anime') {
      if (animeLikedGenres.includes(genre)) {
        animeLikedGenres = animeLikedGenres.filter((g) => g !== genre);
      } else {
        animeLikedGenres = [...animeLikedGenres, genre];
        animeExcludedGenres = animeExcludedGenres.filter((g) => g !== genre);
      }
    } else if (section === 'movie') {
      if (movieLikedGenres.includes(genre)) {
        movieLikedGenres = movieLikedGenres.filter((g) => g !== genre);
      } else {
        movieLikedGenres = [...movieLikedGenres, genre];
        movieExcludedGenres = movieExcludedGenres.filter((g) => g !== genre);
      }
    } else {
      if (tvLikedGenres.includes(genre)) {
        tvLikedGenres = tvLikedGenres.filter((g) => g !== genre);
      } else {
        tvLikedGenres = [...tvLikedGenres, genre];
        tvExcludedGenres = tvExcludedGenres.filter((g) => g !== genre);
      }
    }
  }

  function toggleExcluded(section: 'anime' | 'movie' | 'tv', genre: string) {
    if (section === 'anime') {
      if (animeExcludedGenres.includes(genre)) {
        animeExcludedGenres = animeExcludedGenres.filter((g) => g !== genre);
      } else {
        animeExcludedGenres = [...animeExcludedGenres, genre];
        animeLikedGenres = animeLikedGenres.filter((g) => g !== genre);
      }
    } else if (section === 'movie') {
      if (movieExcludedGenres.includes(genre)) {
        movieExcludedGenres = movieExcludedGenres.filter((g) => g !== genre);
      } else {
        movieExcludedGenres = [...movieExcludedGenres, genre];
        movieLikedGenres = movieLikedGenres.filter((g) => g !== genre);
      }
    } else {
      if (tvExcludedGenres.includes(genre)) {
        tvExcludedGenres = tvExcludedGenres.filter((g) => g !== genre);
      } else {
        tvExcludedGenres = [...tvExcludedGenres, genre];
        tvLikedGenres = tvLikedGenres.filter((g) => g !== genre);
      }
    }
  }

  function toggleFormat(fmt: string) {
    if (animeExcludedFormats.includes(fmt)) {
      animeExcludedFormats = animeExcludedFormats.filter((f) => f !== fmt);
    } else {
      animeExcludedFormats = [...animeExcludedFormats, fmt];
    }
  }

  function addAnimeTag() {
    const t = tagInput.trim();
    if (t && !animeExcludedTags.includes(t)) {
      animeExcludedTags = [...animeExcludedTags, t];
      tagInput = '';
    }
  }

  function removeAnimeTag(tag: string) {
    animeExcludedTags = animeExcludedTags.filter((t) => t !== tag);
  }

  async function loadDismissals() {
    loadingDismissals = true;
    dismissalErrorMessage = null;
    try {
      const { data, error } = await api.GET('/api/v1/dismissals');
      if (error || !data) {
        dismissalErrorMessage = 'Failed to load dismissed items.';
      } else {
        dismissals = data.items ?? [];
      }
    } catch {
      dismissalErrorMessage = 'Network error loading dismissals.';
    } finally {
      loadingDismissals = false;
    }
  }

  async function restoreDismissal(item: DismissalItemResponse) {
    restoringMediaId = item.media_id;
    dismissalStatusMessage = null;
    dismissalErrorMessage = null;
    try {
      const { error } = await api.DELETE('/api/v1/dismissals/{media_id}', {
        params: { path: { media_id: item.media_id } }
      });
      if (error) {
        dismissalErrorMessage = `Could not restore "${item.title}".`;
      } else {
        dismissals = dismissals.filter((d) => d.media_id !== item.media_id);
        dismissalStatusMessage = `Restored "${item.title}". It can now appear in recommendations again.`;
      }
    } catch {
      dismissalErrorMessage = `Network error restoring "${item.title}".`;
    } finally {
      restoringMediaId = null;
    }
  }

  onMount(() => {
    loadImports();
    loadDismissals();
  });
</script>

<svelte:head>
  <title>Settings — Monidio Media</title>
</svelte:head>

<section class="space-y-8 max-w-4xl">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Settings</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Account configuration, timezone preferences, discovery filters, and data imports.
    </p>
  </div>

  <form on:submit|preventDefault={saveSettings} class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-5">
    <h2 class="text-base font-semibold text-neutral-100">Preferences</h2>
    <div class="space-y-1 text-sm text-neutral-400">
      <p><span class="text-neutral-300 font-medium">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
    </div>

    <div>
      <label for="timezone" class="block text-xs font-medium text-neutral-300 mb-1">Timezone</label>
      <input
        id="timezone"
        type="text"
        bind:value={timezone}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      />
    </div>

    <div>
      <label for="theme" class="block text-xs font-medium text-neutral-300 mb-1">Theme</label>
      <select
        id="theme"
        bind:value={theme}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      >
        <option value="system">System</option>
        <option value="dark">Dark</option>
        <option value="light">Light</option>
      </select>
    </div>

    <div>
      <label for="default-page" class="block text-xs font-medium text-neutral-300 mb-1">Default Page</label>
      <select
        id="default-page"
        bind:value={defaultPage}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      >
        <option value="/anime">Anime</option>
        <option value="/movies">Movies</option>
        <option value="/tv">TV Shows</option>
      </select>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <input
        id="show-adult"
        type="checkbox"
        bind:checked={showAdult}
        class="mt-1 rounded border-neutral-700 bg-neutral-950 text-indigo-600"
      />
      <div>
        <label for="show-adult" class="text-sm font-medium text-neutral-200">Show 18+ adult content</label>
        <p class="text-xs text-neutral-400">
          Affects discovery surfaces only (IMDb Discover and Anime Discover/Trending/For You). Titles you already track remain visible.
        </p>
      </div>
    </div>

    {#if statusMessage}
      <p class="text-xs text-emerald-400">{statusMessage}</p>
    {/if}
    {#if errorMessage}
      <p class="text-xs text-rose-400">{errorMessage}</p>
    {/if}

    <button
      type="submit"
      disabled={saving}
      class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold text-white transition-colors"
    >
      {saving ? 'Saving...' : 'Save Settings'}
    </button>
  </form>

  <!-- Data Imports Section (M4) -->
  <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-5">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
      <div>
        <h2 class="text-base font-semibold text-neutral-100">Import Watch History & Lists</h2>
        <p class="text-xs text-neutral-400 mt-0.5">
          Re-uploading is idempotent. Most recent change wins; watch events within ±1h are deduplicated.
        </p>
      </div>
      <button
        type="button"
        on:click={loadImports}
        class="px-3 py-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-200 self-start sm:self-auto"
      >
        Refresh Status
      </button>
    </div>

    <form on:submit|preventDefault={submitImport} class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div>
          <label for="import-source" class="block text-xs font-medium text-neutral-300 mb-1">Source</label>
          <select
            id="import-source"
            bind:value={importSource}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          >
            <option value="trakt">Trakt (.zip, .json)</option>
            <option value="mal">MyAnimeList (.xml, .xml.gz)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="import-file" class="block text-xs font-medium text-neutral-300 mb-1">
            Export File
            <span class="text-neutral-400 font-normal">
              (Max 50 MB upload · Max 500 MB / 1,000 files decompressed)
            </span>
          </label>
          <input
            id="import-file"
            type="file"
            accept={importSource === 'trakt' ? '.zip,.json' : '.xml,.gz'}
            on:change={handleFileChange}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-1.5 text-xs text-neutral-200 file:mr-3 file:py-1 file:px-2.5 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-indigo-600/20 file:text-indigo-300"
          />
        </div>
      </div>

      {#if uploadError}
        <div class="p-3 rounded-lg bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
          {uploadError}
        </div>
      {/if}
      {#if uploadSuccess}
        <div class="p-3 rounded-lg bg-emerald-950/40 border border-emerald-800/60 text-xs text-emerald-300">
          {uploadSuccess}
        </div>
      {/if}

      <button
        type="submit"
        disabled={uploading}
        class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold text-white transition-colors"
      >
        {uploading ? 'Uploading...' : `Upload ${importSource.toUpperCase()} Export`}
      </button>
    </form>

    {#if importRuns.length > 0}
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
        <div class="space-y-2">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Recent Runs</h3>
          {#each importRuns as run (run.id)}
            <button
              type="button"
              on:click={() => (selectedRun = run)}
              class="w-full text-left p-3 rounded-lg border text-xs transition-colors {selectedRun?.id === run.id
                ? 'bg-neutral-800 border-indigo-500/50 text-white'
                : 'bg-neutral-950 border-neutral-800 text-neutral-300 hover:bg-neutral-800/50'}"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold uppercase text-[10px] px-1.5 py-0.5 rounded bg-neutral-900 text-indigo-300">
                  {run.source}
                </span>
                <span class="text-[10px] font-bold uppercase {run.status === 'done'
                  ? 'text-emerald-400'
                  : run.status === 'failed'
                    ? 'text-rose-400'
                    : 'text-amber-400'}">
                  {run.status}
                </span>
              </div>
              <p class="mt-1.5 font-medium truncate">{run.file_name}</p>
              <p class="text-[10px] text-neutral-400 mt-0.5">
                {new Date(run.started_at).toLocaleString()}
              </p>
            </button>
          {/each}
        </div>

        <div class="md:col-span-2 space-y-4">
          {#if selectedRun}
            <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 space-y-4">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-800 pb-3">
                <div>
                  <h3 class="text-sm font-semibold text-neutral-100">
                    {selectedRun.file_name} ({selectedRun.source.toUpperCase()})
                  </h3>
                  <p class="text-[11px] text-neutral-400">
                    Status: <span class="uppercase font-semibold">{selectedRun.status}</span>
                  </p>
                </div>
                <div class="flex flex-wrap gap-2 text-xs">
                  <span class="px-2 py-1 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-800/40">
                    Imported: {selectedRun.counts?.imported ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-indigo-950/60 text-indigo-300 border border-indigo-800/40">
                    Updated: {selectedRun.counts?.updated ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-neutral-900 text-neutral-300 border border-neutral-800">
                    Skipped: {selectedRun.counts?.skipped ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-amber-950/60 text-amber-300 border border-amber-800/40">
                    Ambiguous: {selectedRun.counts?.ambiguous ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-rose-950/60 text-rose-300 border border-rose-800/40">
                    Unmatched: {selectedRun.counts?.unmatched ?? 0}
                  </span>
                </div>
              </div>

              <!-- Prominent Trakt Anime Skipped Warning (AN-SEG-4 / R29) -->
              {#if (selectedRun.report?.anime_skipped_count ?? 0) > 0 || (selectedRun.report?.warnings?.length ?? 0) > 0}
                <div class="p-4 rounded-xl bg-amber-950/40 border border-amber-600/60 space-y-2">
                  <div class="flex items-center gap-2 text-amber-300 font-semibold text-xs">
                    <span>Anime Skipped ({selectedRun.report?.anime_skipped_count ?? 0})</span>
                  </div>
                  {#each selectedRun.report?.warnings ?? [] as warn}
                    <p class="text-xs text-amber-200 leading-relaxed">{warn}</p>
                  {/each}
                  {#if selectedRun.report?.anime_skipped_titles?.length}
                    <div class="text-[11px] text-amber-300/90 pt-1">
                      Skipped titles: {selectedRun.report.anime_skipped_titles.join(', ')}
                    </div>
                  {/if}
                </div>
              {/if}

              {#if selectedRun.report?.error}
                <div class="p-3 rounded-lg bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
                  {selectedRun.report.error}
                </div>
              {/if}

              <!-- Ambiguous MAL IDs List (R9) -->
              {#if selectedRun.report?.ambiguous?.length}
                <div class="space-y-1.5">
                  <h4 class="text-xs font-semibold text-amber-300">
                    Ambiguous Entries ({selectedRun.report.ambiguous.length})
                  </h4>
                  <div class="max-h-40 overflow-y-auto space-y-1">
                    {#each selectedRun.report.ambiguous as item}
                      <div class="p-2 rounded bg-neutral-900 border border-amber-900/40 text-xs flex justify-between gap-2">
                        <span class="font-medium text-neutral-200">{item.title} (MAL #{item.external_id})</span>
                        <span class="text-neutral-400 text-[11px]">{item.reason}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              {/if}

              <!-- Unmatched Entries List -->
              {#if selectedRun.report?.unmatched?.length}
                <div class="space-y-1.5">
                  <h4 class="text-xs font-semibold text-rose-300">
                    Unmatched Entries ({selectedRun.report.unmatched.length})
                  </h4>
                  <div class="max-h-40 overflow-y-auto space-y-1">
                    {#each selectedRun.report.unmatched as item}
                      <div class="p-2 rounded bg-neutral-900 border border-rose-900/40 text-xs flex justify-between gap-2">
                        <span class="font-medium text-neutral-200">{item.title}</span>
                        <span class="text-neutral-400 text-[11px]">{item.reason}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              {/if}
            </div>
          {/if}
        </div>
      </div>
    {/if}
  </div>

  <!-- Recommendation Preferences (D-3) -->
  <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-6">
    <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-neutral-800 pb-4">
      <div>
        <h2 class="text-base font-semibold text-neutral-100">Recommendation Preferences</h2>
        <p class="text-xs text-neutral-400 mt-0.5">
          Per-section filters and scoring boosts for your "For You" recommendations.
        </p>
      </div>

      <!-- Section Switcher Tabs -->
      <div class="inline-flex rounded-xl bg-neutral-950 p-1 border border-neutral-800">
        <button
          type="button"
          on:click={() => (recSection = 'anime')}
          class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all {recSection === 'anime'
            ? 'bg-indigo-600 text-white shadow'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Anime
        </button>
        <button
          type="button"
          on:click={() => (recSection = 'movie')}
          class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all {recSection === 'movie'
            ? 'bg-indigo-600 text-white shadow'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Movies
        </button>
        <button
          type="button"
          on:click={() => (recSection = 'tv')}
          class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-all {recSection === 'tv'
            ? 'bg-indigo-600 text-white shadow'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          TV Shows
        </button>
      </div>
    </div>

    <!-- Anime Preferences Form -->
    {#if recSection === 'anime'}
      <div class="space-y-5">
        <!-- Liked Genres (+2 Boost) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Liked Genres <span class="text-emerald-400 text-[11px] font-normal">(+2 score boost per match)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each ANIME_GENRES as g}
              {@const isLiked = animeLikedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleLiked('anime', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isLiked
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isLiked ? `✓ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Excluded Genres (Hard Filter) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Excluded Genres <span class="text-rose-400 text-[11px] font-normal">(never recommended)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each ANIME_GENRES as g}
              {@const isExcluded = animeExcludedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleExcluded('anime', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isExcluded
                  ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isExcluded ? `✕ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Excluded Formats -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Excluded Formats <span class="text-neutral-500 text-[11px] font-normal">(exclude OVAs, movies, specials)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each ANIME_FORMATS as fmt}
              {@const isExFmt = animeExcludedFormats.includes(fmt)}
              <button
                type="button"
                on:click={() => toggleFormat(fmt)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isExFmt
                  ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isExFmt ? `✕ ${fmt}` : fmt}
              </button>
            {/each}
          </div>
        </div>

        <!-- Excluded Tags -->
        <div>
          <label for="anime-tag-input" class="block text-xs font-medium text-neutral-300 mb-1.5">
            Excluded Tags <span class="text-neutral-500 text-[11px] font-normal">(type tag name and press Enter)</span>
          </label>
          <div class="flex gap-2">
            <input
              id="anime-tag-input"
              type="text"
              bind:value={tagInput}
              on:keydown={(e) => e.key === 'Enter' && (e.preventDefault(), addAnimeTag())}
              placeholder="e.g. Isekai, Harem, Gore"
              class="flex-1 rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-1.5 text-xs text-neutral-100 placeholder-neutral-500"
            />
            <button
              type="button"
              on:click={addAnimeTag}
              class="px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700 transition-colors"
            >
              Add Tag
            </button>
          </div>
          {#if animeExcludedTags.length > 0}
            <div class="flex flex-wrap gap-1.5 mt-2">
              {#each animeExcludedTags as tag}
                <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs bg-rose-950/40 border border-rose-800/50 text-rose-300">
                  <span>{tag}</span>
                  <button
                    type="button"
                    on:click={() => removeAnimeTag(tag)}
                    class="text-rose-400 hover:text-rose-200 text-sm leading-none ml-1"
                  >
                    &times;
                  </button>
                </span>
              {/each}
            </div>
          {/if}
        </div>

        <!-- Minimum Score & Year Range Grid -->
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label for="anime-min-score" class="block text-xs font-medium text-neutral-300 mb-1">
              Minimum AniList Score (0–10)
            </label>
            <input
              id="anime-min-score"
              type="number"
              step="0.1"
              min="0"
              max="10"
              bind:value={animeMinScore}
              placeholder="e.g. 7.0 (leave blank for none)"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="anime-year-from" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (From)
            </label>
            <input
              id="anime-year-from"
              type="number"
              min="1960"
              max="2030"
              bind:value={animeYearFrom}
              placeholder="e.g. 2000"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="anime-year-to" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (To)
            </label>
            <input
              id="anime-year-to"
              type="number"
              min="1960"
              max="2030"
              bind:value={animeYearTo}
              placeholder="e.g. 2026"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
        </div>
      </div>

    <!-- Movie Preferences Form -->
    {:else if recSection === 'movie'}
      <div class="space-y-5">
        <!-- Liked Genres (+2 Boost) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Liked TMDB Genres <span class="text-emerald-400 text-[11px] font-normal">(+2 score boost per match)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each MOVIE_GENRES as g}
              {@const isLiked = movieLikedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleLiked('movie', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isLiked
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isLiked ? `✓ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Excluded Genres (Hard Filter) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Excluded TMDB Genres <span class="text-rose-400 text-[11px] font-normal">(never recommended)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each MOVIE_GENRES as g}
              {@const isExcluded = movieExcludedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleExcluded('movie', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isExcluded
                  ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isExcluded ? `✕ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Minimum Score & Year Range Grid -->
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label for="movie-min-score" class="block text-xs font-medium text-neutral-300 mb-1">
              Minimum Score (IMDb / TMDB)
            </label>
            <input
              id="movie-min-score"
              type="number"
              step="0.1"
              min="0"
              max="10"
              bind:value={movieMinScore}
              placeholder="e.g. 7.0 (leave blank for none)"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="movie-year-from" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (From)
            </label>
            <input
              id="movie-year-from"
              type="number"
              min="1900"
              max="2030"
              bind:value={movieYearFrom}
              placeholder="e.g. 1990"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="movie-year-to" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (To)
            </label>
            <input
              id="movie-year-to"
              type="number"
              min="1900"
              max="2030"
              bind:value={movieYearTo}
              placeholder="e.g. 2026"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
        </div>
      </div>

    <!-- TV Preferences Form -->
    {:else if recSection === 'tv'}
      <div class="space-y-5">
        <!-- Liked Genres (+2 Boost) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Liked TMDB Genres <span class="text-emerald-400 text-[11px] font-normal">(+2 score boost per match)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each TV_GENRES as g}
              {@const isLiked = tvLikedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleLiked('tv', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isLiked
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isLiked ? `✓ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Excluded Genres (Hard Filter) -->
        <div>
          <div class="block text-xs font-medium text-neutral-300 mb-1.5">
            Excluded TMDB Genres <span class="text-rose-400 text-[11px] font-normal">(never recommended)</span>
          </div>
          <div class="flex flex-wrap gap-1.5">
            {#each TV_GENRES as g}
              {@const isExcluded = tvExcludedGenres.includes(g)}
              <button
                type="button"
                on:click={() => toggleExcluded('tv', g)}
                class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {isExcluded
                  ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 shadow-sm'
                  : 'bg-neutral-950 text-neutral-400 border border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
              >
                {isExcluded ? `✕ ${g}` : g}
              </button>
            {/each}
          </div>
        </div>

        <!-- Minimum Score & Year Range Grid -->
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label for="tv-min-score" class="block text-xs font-medium text-neutral-300 mb-1">
              Minimum Score (IMDb / TMDB)
            </label>
            <input
              id="tv-min-score"
              type="number"
              step="0.1"
              min="0"
              max="10"
              bind:value={tvMinScore}
              placeholder="e.g. 7.0 (leave blank for none)"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="tv-year-from" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (From)
            </label>
            <input
              id="tv-year-from"
              type="number"
              min="1900"
              max="2030"
              bind:value={tvYearFrom}
              placeholder="e.g. 1990"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
          <div>
            <label for="tv-year-to" class="block text-xs font-medium text-neutral-300 mb-1">
              Release Year (To)
            </label>
            <input
              id="tv-year-to"
              type="number"
              min="1900"
              max="2030"
              bind:value={tvYearTo}
              placeholder="e.g. 2026"
              class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100 placeholder-neutral-500"
            />
          </div>
        </div>
      </div>
    {/if}

    <!-- Save Preferences Button and Alerts -->
    <div class="pt-2 border-t border-neutral-800 flex flex-wrap items-center justify-between gap-3">
      <div>
        {#if prefStatusMessage}
          <span class="text-xs font-medium text-emerald-400">{prefStatusMessage}</span>
        {:else if prefErrorMessage}
          <span class="text-xs font-medium text-rose-400">{prefErrorMessage}</span>
        {/if}
      </div>

      <button
        type="button"
        on:click={savePreferences}
        disabled={savingPreferences}
        class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow transition-colors disabled:opacity-50"
      >
        {savingPreferences ? 'Saving Preferences...' : 'Save Recommendation Preferences'}
      </button>
    </div>
  </div>

  <!-- Dismissed Recommendations Undo List (D-7) -->
  <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-4">
    <div class="flex items-center justify-between border-b border-neutral-800 pb-3">
      <div>
        <h2 class="text-base font-semibold text-neutral-100">
          Dismissed Recommendations ({dismissals.length})
        </h2>
        <p class="text-xs text-neutral-400 mt-0.5">
          Titles marked "Not interested" in For You. Restoring a title allows it to be recommended again.
        </p>
      </div>

      <button
        type="button"
        on:click={loadDismissals}
        disabled={loadingDismissals}
        class="px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-950 border border-neutral-800 text-neutral-300 hover:bg-neutral-800 transition-colors disabled:opacity-50"
      >
        {loadingDismissals ? 'Refreshing...' : 'Refresh List'}
      </button>
    </div>

    {#if dismissalStatusMessage}
      <div class="p-3 rounded-lg bg-emerald-950/60 border border-emerald-800/60 text-xs text-emerald-300">
        {dismissalStatusMessage}
      </div>
    {:else if dismissalErrorMessage}
      <div class="p-3 rounded-lg bg-rose-950/60 border border-rose-800/60 text-xs text-rose-300">
        {dismissalErrorMessage}
      </div>
    {/if}

    {#if loadingDismissals && dismissals.length === 0}
      <div class="text-xs text-neutral-400 py-6 text-center">Loading dismissed titles...</div>
    {:else if dismissals.length === 0}
      <div class="p-8 rounded-xl bg-neutral-950 border border-neutral-800 text-center text-neutral-400 space-y-1">
        <p class="text-xs font-medium text-neutral-300">No dismissed titles</p>
        <p class="text-[11px] text-neutral-500">
          When you click "Not interested" on a recommendation in any section, it will appear here so you can undo it.
        </p>
      </div>
    {:else}
      <div class="divide-y divide-neutral-800/60 border border-neutral-800 rounded-xl overflow-hidden bg-neutral-950">
        {#each dismissals as item (item.media_id)}
          <div class="p-3 flex items-center justify-between gap-3 hover:bg-neutral-900/40 transition-colors">
            <div class="flex items-center gap-3 min-w-0">
              <div class="w-10 h-14 rounded bg-neutral-900 overflow-hidden shrink-0 border border-neutral-800">
                {#if item.poster_path}
                  <img
                    src={item.kind === 'anime' ? item.poster_path : `https://image.tmdb.org/t/p/w200${item.poster_path}`}
                    alt={item.title}
                    class="w-full h-full object-cover"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-[9px] text-neutral-600">No img</div>
                {/if}
              </div>

              <div class="min-w-0">
                <div class="flex items-center gap-2 flex-wrap">
                  <h4 class="text-xs font-semibold text-neutral-200 truncate">
                    {item.title}
                  </h4>
                  <span class="px-1.5 py-0.2 rounded text-[10px] font-bold uppercase {item.kind === 'anime'
                    ? 'bg-sky-950 text-sky-400 border border-sky-800/40'
                    : item.kind === 'movie'
                    ? 'bg-amber-950 text-amber-400 border border-amber-800/40'
                    : 'bg-emerald-950 text-emerald-400 border border-emerald-800/40'}">
                    {item.kind}
                  </span>
                </div>
                <div class="flex items-center gap-2 text-[11px] text-neutral-400 mt-0.5">
                  <span>{item.release_year ?? 'TBA'}</span>
                  <span>•</span>
                  <span>Dismissed {new Date(item.dismissed_at).toLocaleDateString()}</span>
                </div>
              </div>
            </div>

            <button
              type="button"
              disabled={restoringMediaId === item.media_id}
              on:click={() => restoreDismissal(item)}
              class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-neutral-900 hover:bg-neutral-800 border border-neutral-700/60 hover:border-neutral-600 text-neutral-200 transition-colors shrink-0 disabled:opacity-50"
            >
              {restoringMediaId === item.media_id ? 'Restoring...' : 'Undo'}
            </button>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</section>
