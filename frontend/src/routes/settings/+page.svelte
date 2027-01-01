<script lang="ts">
  import { currentUser, isAdmin } from '$lib/stores/auth';
  import { clearAllResults } from '$lib/stores/discoverState';
  import { themePreference, setTheme } from '$lib/stores/theme';
  import { saveSettings, shownSettings } from '$lib/stores/settings';
  import {
    hideSpoilers,
    setHideSpoilers,
    hideFutureContinueWatching,
    setHideFutureContinueWatching,
    calendarLookaheadDays,
    setCalendarLookaheadDays,
    CALENDAR_LOOKAHEAD_OPTIONS,
    continueWatchingSort,
    setContinueWatchingSort
  } from '$lib/stores/preferences';
  import { ALL_KINDS, KINDS, type MediaKind } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ChoiceSetting from '$lib/components/settings/ChoiceSetting.svelte';
  import ConnectionsPanel from '$lib/components/settings/ConnectionsPanel.svelte';
  import DataPanel from '$lib/components/settings/DataPanel.svelte';
  import ImportPanel from '$lib/components/settings/ImportPanel.svelte';
  import SettingRow from '$lib/components/settings/SettingRow.svelte';
  import TimezoneSetting from '$lib/components/settings/TimezoneSetting.svelte';
  import WeeklyRefreshSetting from '$lib/components/settings/WeeklyRefreshSetting.svelte';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  const ON_OFF = [
    { id: true, label: 'On' },
    { id: false, label: 'Off' }
  ];
  const SHOW_HIDE = [
    { id: true, label: 'Shown' },
    { id: false, label: 'Hidden' }
  ];

  let importPanel: ImportPanel | undefined;
  let connectionsPanel: ConnectionsPanel | undefined;

  $: prefs = $shownSettings.preferences;
  $: animePrefs = prefs.anime as Record<string, unknown> | undefined;
  $: hideUnmapped = Boolean(prefs.hide_unmapped_anime ?? animePrefs?.hide_unmapped_anime);
  $: hidden = (Array.isArray(prefs.hidden_sections) ? prefs.hidden_sections : []) as MediaKind[];
  $: shownCount = ALL_KINDS.filter((kind) => !hidden.includes(kind)).length;

  const savePreference = (name: string, value: unknown) =>
    saveSettings({ preferences: { [name]: value } });

  /** These are also kept in this browser, which wins over the server. */
  async function change<T>(name: string, set: (value: T) => void, before: T, value: T) {
    set(value);
    if (!(await savePreference(name, value))) set(before);
  }

  const toggleSection = (kind: MediaKind) =>
    savePreference(
      'hidden_sections',
      ALL_KINDS.filter((k) => hidden.includes(k) !== (k === kind))
    );

  async function setAdult(value: boolean) {
    await saveSettings({ show_adult: value });
    clearAllResults(); // it changes what is listed
  }

  async function setHideUnmapped(value: boolean) {
    await saveSettings({
      preferences: { hide_unmapped_anime: value, anime: { ...animePrefs, hide_unmapped_anime: value } }
    });
    clearAllResults();
  }
</script>

<svelte:head>
  <title>Settings - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <PageTop title="Settings" />
    <p class="mt-1 text-sm text-slate-400">
      {$currentUser ? `${$currentUser.email}. Changes are saved at once.` : 'Loading…'}
    </p>
  </div>

  {#if $currentUser}
    <div class="grid grid-cols-1 items-start gap-x-12 gap-y-8 md:grid-cols-2 xl:grid-cols-3">
      <section>
        <h2 class="text-base font-bold text-white mb-1">General</h2>
        <ChoiceSetting
          icon="sun"
          label="Appearance"
          help="Only for this device."
          options={[
            { id: 'system', label: 'Like the device', icon: 'monitor' },
            { id: 'light', label: 'Light', icon: 'sun' },
            { id: 'dark', label: 'Dark', icon: 'moon' }
          ]}
          value={$themePreference}
          on:change={(e) => setTheme(e.detail)}
        />
        <TimezoneSetting
          value={$shownSettings.timezone}
          on:change={(e) => saveSettings({ timezone: e.detail })}
        />
        <SettingRow
          icon="grid"
          label="Sections"
          value={shownCount === ALL_KINDS.length ? 'All' : `${shownCount} of ${ALL_KINDS.length}`}
        >
          <p class="px-2.5 pb-1.5 text-xs text-slate-400">
            A section you turn off is gone from the menu and search. Your data stays.
          </p>
          <div role="group" aria-label="Sections">
            {#each ALL_KINDS as kind (kind)}
              {@const shown = !hidden.includes(kind)}
              <button
                type="button"
                aria-pressed={shown}
                class="menu-item border-transparent md:!text-sm hover:bg-white/[0.06] {shown
                  ? 'font-semibold text-white'
                  : 'text-slate-400'}"
                on:click={() => toggleSection(kind)}
              >
                {KINDS[kind].section}
                {#if shown}<Icon name="check" className="w-4 h-4 text-accent-400" />{/if}
              </button>
            {/each}
          </div>
        </SettingRow>
      </section>

      <section>
        <h2 class="text-base font-bold text-white mb-1">Watching</h2>
        <ChoiceSetting
          icon="sparkles"
          label="Hide spoilers"
          help="Blurs pictures, names and texts of what you have not watched. A click shows them."
          options={ON_OFF}
          value={$hideSpoilers}
          on:change={(e) => change('hide_spoilers', setHideSpoilers, $hideSpoilers, e.detail)}
        />
        <ChoiceSetting
          icon="play"
          label="Hide episodes not out yet"
          help="A show leaves Continue Watching while you wait for its next episode."
          options={ON_OFF}
          value={$hideFutureContinueWatching}
          on:change={(e) =>
            change(
              'hide_future_continue_watching',
              setHideFutureContinueWatching,
              $hideFutureContinueWatching,
              e.detail
            )}
        />
        <ChoiceSetting
          icon="list"
          label="Continue Watching"
          help="What comes first."
          options={[
            { id: 'last_watched', label: 'Last watched first' },
            { id: 'created_at', label: 'Last added first' }
          ]}
          value={$continueWatchingSort}
          on:change={(e) =>
            change(
              'continue_watching_sort',
              setContinueWatchingSort,
              $continueWatchingSort,
              e.detail
            )}
        />
        <ChoiceSetting
          icon="calendar"
          label="Calendar looks ahead"
          options={CALENDAR_LOOKAHEAD_OPTIONS.map((days) => ({ id: days, label: `${days} days` }))}
          value={$calendarLookaheadDays}
          on:change={(e) =>
            change(
              'calendar_lookahead_days',
              setCalendarLookaheadDays,
              $calendarLookaheadDays,
              e.detail
            )}
        />
        <ChoiceSetting
          icon="star"
          label="Extra ratings"
          help="Rotten Tomatoes, Metacritic, Letterboxd and Trakt on title pages. Needs an MDBList key on the server."
          options={SHOW_HIDE}
          value={prefs.show_mdblist_ratings !== false}
          on:change={(e) => savePreference('show_mdblist_ratings', e.detail)}
        />
        <ChoiceSetting
          icon="film"
          label="18+ titles"
          help="Only for discovery. Titles in your library always stay visible."
          options={SHOW_HIDE}
          value={$shownSettings.show_adult}
          on:change={(e) => setAdult(e.detail)}
        />
        <ChoiceSetting
          icon="anime"
          label="Anime without a page"
          help="Specials and side stories that have no title on TMDB, so they can't be opened."
          options={SHOW_HIDE}
          value={!hideUnmapped}
          on:change={(e) => setHideUnmapped(!e.detail)}
        />
      </section>

      <section>
        <h2 class="text-base font-bold text-white mb-1">Apps and data</h2>
        <ConnectionsPanel bind:this={connectionsPanel} />
        <ImportPanel bind:this={importPanel} />
        {#if $isAdmin}<WeeklyRefreshSetting options={ON_OFF} />{/if}
        <DataPanel
          on:deleted={() => {
            importPanel?.refresh();
            connectionsPanel?.refresh();
          }}
        />
      </section>
    </div>
  {/if}
</section>
