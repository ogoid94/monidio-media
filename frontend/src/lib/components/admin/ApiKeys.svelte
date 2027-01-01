<script lang="ts" context="module">
  import type { ApiKeyItem } from '$lib/api';

  export const KEY_NAMES: Record<ApiKeyItem['api'], { name: string; use: string }> = {
    tmdb: { name: 'TMDB', use: 'Movies and TV' },
    mdblist: { name: 'MDBList', use: 'Extra ratings, optional' },
    igdb: { name: 'IGDB', use: 'Video games, optional' }
  };
</script>

<script lang="ts">
  /** The result of testing the API keys of the server, and what to do about the ones that don't
   * work. Null while they are being tested. */
  export let items: ApiKeyItem[] | null;
  export let failed = false;

  const STATUS: Record<ApiKeyItem['status'], { label: string; dot: string; help: string }> = {
    ok: { label: 'Works', dot: 'bg-emerald-400', help: '' },
    missing: { label: 'Empty', dot: 'bg-slate-500', help: '' },
    rejected: {
      label: 'Rejected',
      dot: 'bg-rose-400',
      help: 'The key is set, but the site refuses it. Copy it again, without spaces or quotes.'
    },
    limited: {
      label: 'Limit reached',
      dot: 'bg-amber-400',
      help: 'The key works, but too many requests were sent. Try again later.'
    },
    unreachable: {
      label: 'No answer',
      dot: 'bg-amber-400',
      help: 'The key is set, but the site did not answer. Check the connection of the server.'
    }
  };

  const help = (key: ApiKeyItem) =>
    key.status === 'missing' ? `Empty: ${(key.missing ?? []).join(', ')}` : STATUS[key.status].help;
</script>

<section>
  <h2 class="text-base font-bold text-white mb-1">API keys</h2>
  {#each items ?? [] as key (key.api)}
    <div class="line-row">
      <span class="w-2 h-2 rounded-full shrink-0 {STATUS[key.status].dot}" aria-hidden="true"></span>
      <div class="min-w-0 flex-1">
        <p class="font-semibold text-white">{KEY_NAMES[key.api].name}</p>
        <p class="text-xs text-slate-400 break-words">{help(key) || KEY_NAMES[key.api].use}</p>
      </div>
      <p class="text-slate-300">{STATUS[key.status].label}</p>
    </div>
  {:else}
    <p class="py-3 text-sm text-slate-400">
      {failed ? 'The keys could not be tested.' : 'Testing the keys…'}
    </p>
  {/each}
  <p class="mt-3 text-xs text-slate-400">
    Keys are set in <code>compose.override.yaml</code> on the server. After a change, run
    <code>docker compose up -d</code>; a plain restart keeps the old values.
  </p>
</section>
