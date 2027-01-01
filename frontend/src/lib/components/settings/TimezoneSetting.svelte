<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import SettingRow from './SettingRow.svelte';

  /** Time zone: the one of this device first, then a list to search in. */
  export let value: string;

  const dispatch = createEventDispatcher<{ change: string }>();
  const FALLBACK = [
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

  const zones = (() => {
    try {
      const all = Intl.supportedValuesOf('timeZone');
      return all.length ? [...new Set(['UTC', ...all])] : FALLBACK;
    } catch {
      return FALLBACK;
    }
  })();
  const device = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const readable = (zone: string) => zone.replaceAll('_', ' ');

  let open = false;
  let query = '';
  $: if (!open) query = '';
  $: words = query.trim().toLowerCase();
  $: found = zones.filter((zone) => zone !== device && readable(zone).toLowerCase().includes(words));
  $: shown = [...(device && !words ? [device] : []), ...found];

  function pick(zone: string) {
    open = false;
    if (zone !== value) dispatch('change', zone);
  }
</script>

<SettingRow icon="calendar" label="Time zone" value={readable(value)} bind:open>
  <div class="px-1 pb-1">
    <input
      type="search"
      bind:value={query}
      aria-label="Search time zones"
      placeholder="Search a city"
      autocomplete="off"
      class="glass-input w-full"
    />
  </div>
  <div role="group" aria-label="Time zones" class="h-64 overflow-y-auto">
    {#each shown as zone (zone)}
      <button
        type="button"
        aria-pressed={zone === value}
        class="menu-item border-transparent md:!text-sm {zone === value
          ? 'font-semibold text-white bg-accent-500/15'
          : 'text-slate-300 hover:bg-white/[0.06]'}"
        on:click={() => pick(zone)}
      >
        <span>
          {readable(zone)}
          {#if zone === device}<span class="block text-xs text-slate-400">This device</span>{/if}
        </span>
        {#if zone === value}<Icon name="check" className="w-4 h-4 text-accent-400" />{/if}
      </button>
    {:else}
      <p class="px-2.5 py-2 text-sm text-slate-400">Nothing found.</p>
    {/each}
  </div>
</SettingRow>
