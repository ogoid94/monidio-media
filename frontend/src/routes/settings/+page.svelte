<script lang="ts">
  import { api } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';
  import { clearAllResults } from '$lib/stores/discoverState';
  import { themePreference, setTheme } from '$lib/stores/theme';
  import {
    hideSpoilers,
    setHideSpoilers,
    hiddenSections,
    hideFutureContinueWatching,
    setHideFutureContinueWatching,
    calendarLookaheadDays,
    setCalendarLookaheadDays,
    CALENDAR_LOOKAHEAD_OPTIONS,
    continueWatchingSort,
    setContinueWatchingSort
  } from '$lib/stores/preferences';
  import { ALL_KINDS, KINDS, type MediaKind } from '$lib/utils/media';
  import { DEFAULT_WATCH_REGION, WATCH_REGIONS } from '$lib/utils/regions';
  import ConnectionsPanel from '$lib/components/settings/ConnectionsPanel.svelte';
  import DataPanel from '$lib/components/settings/DataPanel.svelte';
  import ImportPanel from '$lib/components/settings/ImportPanel.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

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
  let shownSections: MediaKind[] = ALL_KINDS;
  let saving = false;
  let statusMessage: string | null = null;
  let errorMessage: string | null = null;

  let importPanel: ImportPanel | undefined;
  let connectionsPanel: ConnectionsPanel | undefined;

  // Fill the form once: later updates must not overwrite what the user is changing
  let loaded = false;
  $: if ($currentUser?.settings && !loaded) {
    loaded = true;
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
    shownSections = ALL_KINDS.filter((kind) => !$hiddenSections.includes(kind));
  }

  function toggleSection(kind: MediaKind) {
    shownSections = shownSections.includes(kind)
      ? shownSections.filter((k) => k !== kind)
      : [...shownSections, kind];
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
          hidden_sections: ALL_KINDS.filter((kind) => !shownSections.includes(kind)),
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
      clearAllResults(); // the 18+ setting changes what is listed
      await authStore.fetchMe();
      statusMessage = 'Settings saved.';
    }
    saving = false;
  }
</script>

<svelte:head>
  <title>Settings - Monidio Media</title>
</svelte:head>

<section class="space-y-8 max-w-4xl">
  <h1 class="page-title">Settings</h1>

  <form on:submit|preventDefault={saveSettings} class="glass-card p-6">
    <fieldset disabled={!loaded} class="space-y-5 min-w-0">
      <h2 class="text-base font-bold text-white">Preferences</h2>
      <div class="space-y-1 text-sm text-slate-400">
        <p><span class="text-slate-200 font-semibold">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
      </div>

      <div>
        <span class="block text-xs font-medium text-slate-300 mb-1.5">Appearance</span>
        <div class="flex flex-wrap items-center justify-between gap-3">
          <SegmentedTabs
            label="Theme preference"
            tabs={[
              { id: 'system', label: 'Device', icon: 'monitor' },
              { id: 'light', label: 'Light', icon: 'sun' },
              { id: 'dark', label: 'Dark', icon: 'moon' }
            ]}
            value={$themePreference}
            on:change={(e) => setTheme(e.detail)}
          />
          <span class="text-[11px] text-slate-500">
            {$themePreference === 'system'
              ? "Follows this device's light or dark mode."
              : 'Always this one, on this device only.'}
          </span>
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

      <div role="group" aria-label="Sections">
        <span class="block text-xs font-medium text-slate-300 mb-1.5">Sections</span>
        <div class="flex flex-wrap gap-1.5">
          {#each ALL_KINDS as kind (kind)}
            {@const shown = shownSections.includes(kind)}
            <button
              type="button"
              aria-pressed={shown}
              on:click={() => toggleSection(kind)}
              class="filter-chip {shown ? 'glass-control-active font-semibold' : ''}"
            >
              {shown ? '✓ ' : ''}{KINDS[kind].section}
            </button>
          {/each}
        </div>
        <p class="text-xs text-slate-400 mt-1.5">
          Sections you turn off are hidden from the navigation and search. Your data is kept.
        </p>
      </div>

      <ToggleSwitch
        label="Show 18+ adult content"
        description="Affects discovery surfaces only (IMDb Discover, Anime and Video Games). Titles you already track remain visible."
        bind:checked={showAdult}
      />

      <ToggleSwitch
        label="Hide unmapped AniList sub-items"
        description="Hides unmapped anime seasons, specials, and franchise relations that are not matched with TMDB in AniBridge to prevent &quot;Anime entry not found&quot; screens."
        bind:checked={hideUnmappedAnime}
      />

      <ToggleSwitch
        label="Show extra ratings from MDBList"
        description="Displays Rotten Tomatoes, Metacritic, Letterboxd, and Trakt ratings on Movie, TV Show, and Anime detail pages when an MDBList API key is configured."
        bind:checked={showMdblistRatings}
      />

      <ToggleSwitch
        label="Hide spoilers"
        description="Blurs unwatched episode thumbnails, titles, and summaries (click to reveal), and blurs unwatched movie descriptions."
        checked={$hideSpoilers}
        on:change={(e) => setHideSpoilers(e.detail)}
      />

      <ToggleSwitch
        label="Hide future-scheduled episodes from Continue Watching"
        description="Hides airing shows and anime from Continue Watching once you are caught up on all released episodes."
        checked={$hideFutureContinueWatching}
        on:change={(e) => setHideFutureContinueWatching(e.detail)}
      />

      <div class="pt-2 space-y-1.5">
        <span class="block text-xs font-medium text-slate-300">Calendar look-ahead window</span>
        <div class="flex flex-wrap items-center justify-between gap-3">
          <SegmentedTabs
            label="Calendar look-ahead window"
            tabs={CALENDAR_LOOKAHEAD_OPTIONS.map((days) => ({ id: days, label: `${days} days` }))}
            value={$calendarLookaheadDays}
            on:change={(e) => setCalendarLookaheadDays(e.detail)}
          />
          <span class="text-[11px] text-slate-500">Default window in Calendar list view (up to 90 days).</span>
        </div>
      </div>

      <div class="pt-2 space-y-1.5">
        <span class="block text-xs font-medium text-slate-300">Continue Watching default sort</span>
        <div class="flex flex-wrap items-center justify-between gap-3">
          <SegmentedTabs
            label="Continue Watching default sort"
            tabs={[
              { id: 'last_watched', label: 'Last episode watched' },
              { id: 'created_at', label: 'Last added' }
            ]}
            value={$continueWatchingSort}
            on:change={(e) => setContinueWatchingSort(e.detail)}
          />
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
    </fieldset>
  </form>

  <ConnectionsPanel bind:this={connectionsPanel} />

  <ImportPanel bind:this={importPanel} />

  <DataPanel
    on:deleted={() => {
      importPanel?.refresh();
      connectionsPanel?.refresh();
    }}
  />
</section>
