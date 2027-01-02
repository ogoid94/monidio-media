<script lang="ts" context="module">
  import type { ConnectionResponse } from '$lib/api';
  import { formatRelativeTime } from '$lib/components/admin/format';

  const DOTS = {
    ok: 'bg-emerald-400',
    waiting: 'bg-amber-400 animate-pulse',
    running: 'bg-amber-400 animate-pulse',
    choose_profile: 'bg-amber-400',
    error: 'bg-rose-400',
    signed_out: 'bg-rose-400'
  };

  /** How the sync is doing, in a few words. */
  export function describe(item: ConnectionResponse): string {
    if (item.status === 'waiting') return 'Sync starts in a moment...';
    if (item.status === 'running') {
      const { done, total } = item.progress ?? {};
      return total ? `Syncing, ${done} of ${total} titles...` : 'Syncing...';
    }
    if (item.status === 'signed_out') return 'Signed out';
    if (item.status === 'choose_profile') return 'Choose a profile to start';
    const when = item.last_synced_at
      ? `Synced ${formatRelativeTime(new Date(item.last_synced_at))}`
      : 'Not synced yet';
    return item.status === 'error' ? `${when}, last try failed` : when;
  }
</script>

<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { api } from '$lib/api';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import { errorDetail } from '$lib/utils/action';
  import { webUrl } from '$lib/utils/webUrl';

  /** One streaming app: connect it, see how the sync is doing, disconnect it. */
  export let service: ConnectionResponse['service'];
  export let name: string;
  export let connection: ConnectionResponse | null;

  const LINK_CHECK_MS = 3000;
  const LINK_LIFETIME_MS = 10 * 60 * 1000;

  const dispatch = createEventDispatcher<{ change: ConnectionResponse | null }>();

  let connecting = false;
  let busy = false;
  let error: string | null = null;
  let link: { code: string; link: string } | null = null;
  let destroyed = false;
  let linkTimer: ReturnType<typeof setTimeout> | undefined;
  let email = '';
  let password = '';

  type Result<T> = { data?: T; error?: unknown; response: Response };

  /** Run a request; returns its answer, or null after showing what went wrong. */
  async function run<T>(request: Promise<Result<T>>): Promise<T | null> {
    busy = true;
    error = null;
    try {
      const { data, error: failure, response } = await request;
      if (response.ok) return data ?? null;
      error = errorDetail(failure) ?? `That didn't work (${response.status}).`;
    } catch {
      error = "Can't reach the server.";
    } finally {
      busy = false;
    }
    return null;
  }

  function stopConnecting() {
    clearTimeout(linkTimer);
    connecting = false;
    link = null;
    password = '';
    error = null;
  }

  async function startConnecting() {
    connecting = true;
    error = null;
    if (service !== 'stremio') return;
    link = await run(api.POST('/api/v1/connections/stremio/link'));
    if (destroyed) return;
    if (link) waitForSignIn(link.code, Date.now() + LINK_LIFETIME_MS);
    else connecting = false;
  }

  /** Ask until the user has signed in on Stremio's page. */
  function waitForSignIn(code: string, until: number) {
    linkTimer = setTimeout(async () => {
      if (Date.now() > until) {
        stopConnecting();
        error = 'The sign-in link has expired. Try again.';
        return;
      }
      try {
        const answer = await api.POST('/api/v1/connections/stremio', { body: { code } });
        if (link?.code !== code) return;
        if (answer.data?.connection) {
          stopConnecting();
          dispatch('change', answer.data.connection);
          return;
        }
        error = answer.data ? null : (errorDetail(answer.error) ?? 'Stremio did not answer.');
      } catch {
        error = "Can't reach the server.";
      }
      if (link?.code === code) waitForSignIn(code, until);
    }, LINK_CHECK_MS);
  }

  async function signInToNuvio() {
    const data = await run(api.POST('/api/v1/connections/nuvio', { body: { email, password } }));
    if (!data) return;
    stopConnecting();
    dispatch('change', data);
  }

  async function update(body: { send_changes?: boolean; profile_id?: number }) {
    const data = await run(
      api.PATCH('/api/v1/connections/{service}', { params: { path: { service } }, body })
    );
    dispatch('change', data ?? connection);
  }

  async function syncNow() {
    const data = await run(
      api.POST('/api/v1/connections/{service}/sync', { params: { path: { service } } })
    );
    if (data) dispatch('change', data);
  }

  async function disconnect() {
    await run(api.DELETE('/api/v1/connections/{service}', { params: { path: { service } } }));
    if (!error) dispatch('change', null);
  }

  const plural = (count: number, word: string) =>
    `${count.toLocaleString()} ${word}${count === 1 ? '' : /ch$/.test(word) ? 'es' : 's'}`;

  function describeResult(item: ConnectionResponse): string {
    const { watches = 0, titles = 0, sent = 0 } = item.last_result ?? {};
    const parts = [
      watches && `${plural(watches, 'watch')} added`,
      titles && `${plural(titles, 'new title')}`,
      sent && `${plural(sent, 'title')} sent to ${name}`
    ].filter(Boolean);
    return parts.length ? parts.join(', ') : 'nothing new';
  }

  $: profiles = connection?.profiles ?? [];
  $: problems = connection?.problems ?? [];
  $: isWorking = connection?.status === 'waiting' || connection?.status === 'running';

  onDestroy(() => {
    destroyed = true;
    stopConnecting();
  });
</script>

<div class="space-y-4" data-service={service}>
  <p class="text-sm text-slate-400">
    Movies, shows and anime you watch or save in {name} are added here, checked every 30 minutes.
    Nothing is ever deleted on either side.
  </p>
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="min-w-0">
      {#if connection}
        <p class="text-sm font-semibold text-white break-all">{connection.account_name}</p>
        <p class="text-xs text-slate-300 mt-0.5" role="status">
          <span class="inline-block w-2 h-2 mr-1 rounded-full {DOTS[connection.status]}"></span>
          {describe(connection)}{#if connection.status === 'ok' && connection.last_result}: {describeResult(connection)}{/if}
        </p>
      {:else}
        <p class="text-sm text-slate-300">Not connected</p>
      {/if}
    </div>

    <div class="flex items-center gap-2">
      {#if connecting}
        <button type="button" class="glass-control" on:click={stopConnecting}>Cancel</button>
      {:else}
        {#if !connection || connection.status === 'signed_out'}
          <button type="button" class="btn-primary-action" disabled={busy} on:click={startConnecting}>
            {connection ? 'Connect again' : 'Connect'}
          </button>
        {:else if connection.status !== 'choose_profile'}
          <button type="button" class="glass-control" disabled={busy || isWorking} on:click={syncNow}>
            {isWorking ? 'Syncing...' : 'Sync now'}
          </button>
        {/if}
        {#if connection}
          <ConfirmButton
            label="Disconnect"
            confirmLabel="Click again to disconnect"
            title="Everything that was synced stays"
            {busy}
            on:confirm={disconnect}
          />
        {/if}
      {/if}
    </div>
  </div>

  {#if connecting && link}
    <div class="space-y-2">
      <a href={webUrl(link.link)} target="_blank" rel="noopener noreferrer" class="btn-primary-action inline-flex">
        Sign in on Stremio's page
      </a>
      <p class="text-xs text-slate-400">
        Sign in there and come back. This page notices it by itself.
      </p>
    </div>
  {:else if connecting && service === 'nuvio'}
    <form on:submit|preventDefault={signInToNuvio} class="space-y-2">
      <div class="flex flex-wrap items-end gap-3">
        <label class="block text-xs text-slate-400 space-y-1 grow sm:grow-0">
          <span>Nuvio email</span>
          <input type="email" bind:value={email} required autocomplete="off" class="glass-input w-full" />
        </label>
        <label class="block text-xs text-slate-400 space-y-1 grow sm:grow-0">
          <span>Password</span>
          <input type="password" bind:value={password} required autocomplete="off" class="glass-input w-full" />
        </label>
        <button type="submit" disabled={busy} class="btn-primary-action">
          {busy ? 'Signing in...' : 'Sign in'}
        </button>
      </div>
      <p class="text-xs text-slate-400">
        The password is only used to sign in and is not saved.
      </p>
    </form>
  {/if}

  {#if error}
    <p class="text-xs text-rose-400 font-medium" role="alert">{error}</p>
  {:else if connection?.error}
    <p class="text-xs text-rose-300">{connection.error}</p>
  {/if}

  {#if connection && connection.status !== 'signed_out'}
    {#if profiles.length > 1}
      <label class="flex flex-wrap items-center gap-2 text-xs text-slate-300">
        Profile
        <select
          class="glass-input"
          value={connection.profile_id ?? ''}
          disabled={busy}
          on:change={(e) => update({ profile_id: Number(e.currentTarget.value) })}
        >
          {#if connection.profile_id == null}<option value="" disabled>Choose...</option>{/if}
          {#each profiles as profile (profile.id)}
            <option value={profile.id}>{profile.name}</option>
          {/each}
        </select>
      </label>
    {/if}
    <ToggleSwitch
      label="Also send my changes to {name}"
      description="Episodes and movies you mark as watched here, and titles you are watching or planning."
      checked={connection.send_changes}
      on:change={(e) => update({ send_changes: e.detail })}
    />
    {#if connection.problem_count}
      <details class="text-xs text-slate-300">
        <summary class="cursor-pointer py-1">
          {plural(connection.problem_count, 'title')} could not be matched completely
        </summary>
        <ul class="mt-2 max-h-60 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] squircle">
          {#each problems as problem (problem.external_id + problem.title)}
            <li class="px-3 py-2 flex flex-col sm:flex-row sm:justify-between gap-x-4 gap-y-0.5">
              <span class="font-medium text-slate-200">{problem.title}</span>
              <span class="text-slate-400 sm:text-right">{problem.reason}</span>
            </li>
          {/each}
        </ul>
        {#if connection.problem_count > problems.length}
          <p class="mt-1 text-slate-400">The first {problems.length} are listed.</p>
        {/if}
      </details>
    {/if}
  {/if}
</div>
