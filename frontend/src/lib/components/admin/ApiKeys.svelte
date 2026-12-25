<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ApiKeyItem } from '$lib/api';

  /** Tests the API keys of the server and says what to do about the ones that don't work. */
  let items: ApiKeyItem[] = [];
  let loading = true;
  let failed = false;

  const NAMES: Record<ApiKeyItem['api'], { name: string; use: string }> = {
    tmdb: { name: 'TMDB', use: 'Movies and TV' },
    mdblist: { name: 'MDBList (optional)', use: 'Extra ratings on movie, TV and anime pages' },
    igdb: { name: 'IGDB (optional)', use: 'Video games' }
  };
  const GOOD = 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35';
  const WARN = 'bg-amber-500/15 text-amber-300 border-amber-400/35';
  const BAD = 'bg-rose-500/15 text-rose-300 border-rose-400/35';
  const STATUS: Record<ApiKeyItem['status'], { label: string; style: string; help: string }> = {
    ok: { label: 'Works', style: GOOD, help: '' },
    missing: { label: 'Missing', style: WARN, help: '' },
    rejected: {
      label: 'Rejected',
      style: BAD,
      help: 'The key is set, but the site refuses it. Copy it again, without spaces or quotes.'
    },
    limited: {
      label: 'Limit reached',
      style: WARN,
      help: 'The key works, but too many requests were sent. Try again later.'
    },
    unreachable: {
      label: 'No answer',
      style: WARN,
      help: 'The key is set, but the site did not answer. Check the connection of the server.'
    }
  };

  export async function refresh() {
    loading = true;
    const { data } = await api
      .GET('/api/v1/admin/api-keys')
      .catch(() => ({ data: undefined }));
    loading = false;
    failed = !data;
    if (data) items = data.items;
  }

  onMount(refresh);

  const help = (key: ApiKeyItem) =>
    key.status === 'missing' ? `Empty: ${(key.missing ?? []).join(', ')}` : STATUS[key.status].help;
</script>

<div class="glass-card p-6 space-y-3.5">
  <h3 class="text-base font-bold text-white">API Keys</h3>
  {#if items.length > 0}
    <div class="grid grid-cols-1 md:grid-cols-3 gap-3" class:opacity-60={loading}>
      {#each items as key (key.api)}
        <div class="glass-inset p-3.5 text-xs space-y-1">
          <div class="flex items-center justify-between gap-2">
            <span class="font-bold text-white">{NAMES[key.api].name}</span>
            <span class="px-2.5 py-1 rounded-full font-medium border {STATUS[key.status].style}">
              {STATUS[key.status].label}
            </span>
          </div>
          <p class="text-slate-400">{NAMES[key.api].use}</p>
          {#if help(key)}
            <p class="text-slate-300 break-words">{help(key)}</p>
          {/if}
        </div>
      {/each}
    </div>
  {:else}
    <p class="text-xs text-slate-400">
      {failed && !loading ? 'The keys could not be tested.' : 'Testing the keys...'}
    </p>
  {/if}
  <p class="text-xs text-slate-400">
    Keys are set in the server's <code>.env</code> file, on a line that does not start with
    <code>#</code>. After a change, run <code>docker compose up -d</code>; a plain restart keeps the
    old values.
  </p>
</div>
