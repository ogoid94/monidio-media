<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type {
    ApiKeyItem,
    BackupHistoryResponse,
    IngestionRunsResponse,
    LanesStatusResponse,
    LatestRunsResponse
  } from '$lib/api';
  import { visibleKinds } from '$lib/stores/preferences';
  import { KEY_NAMES } from './ApiKeys.svelte';
  import { formatBytes, formatShortTime } from './format';
  import { SOURCES, describeRun, firstLine, jobName, runName } from './sources';

  /** How the server is doing, what needs the admin, and what ran last. */
  export let lanes: LanesStatusResponse | null;
  export let backups: BackupHistoryResponse | null;
  export let latest: LatestRunsResponse | null;
  export let runs: IngestionRunsResponse | null;
  /** Null while the keys are being tested. */
  export let keys: ApiKeyItem[] | null;
  /** False once an answer came or failed to come. */
  export let loading: boolean;

  $: waiting = loading ? 'Loading…' : 'Could not be loaded.';

  const dispatch = createEventDispatcher<{ open: 'sources' | 'runs' | 'system' }>();

  interface Need {
    id: string;
    title: string;
    text: string;
    open: 'sources' | 'runs' | 'system';
    action: string;
  }

  // A failed import is in the report of its user, and a failed sync in their settings
  const USER_JOBS = ['import_file', 'remote_sync'];

  $: running = lanes ? lanes.bulk.running + lanes.other.running : 0;
  $: queued = lanes ? lanes.bulk.queued + lanes.other.queued : 0;
  // A job that worked later does not count as failed any more
  $: failed = (latest?.jobs ?? []).filter(
    (job) => job.status === 'failed' && !USER_JOBS.includes(job.type)
  );
  // The optional keys may be empty on purpose
  $: badKeys = (keys ?? []).filter((k) => k.status !== 'ok' && (k.status !== 'missing' || k.api === 'tmdb'));
  $: loadedSources = new Set((latest?.runs ?? []).map((run) => run.source));
  $: empty = latest
    ? SOURCES.filter(
        (s) =>
          s.whenEmpty &&
          s.run &&
          !loadedSources.has(s.run) &&
          s.kinds.some((kind) => $visibleKinds.includes(kind))
      )
    : [];

  let needs: Need[];
  $: needs = [
    ...(backups?.warnings ?? []).map((text) => ({
      id: text,
      title: 'Backup',
      text,
      open: 'runs' as const,
      action: 'Show'
    })),
    ...failed.map((job) => ({
      id: job.type,
      title: `${jobName(job.type)} failed`,
      text: firstLine(job.error) || formatShortTime(job.finished_at),
      open: 'runs' as const,
      action: 'Show'
    })),
    ...badKeys.map((key) => ({
      id: key.api,
      title:
        key.status === 'missing'
          ? `The ${KEY_NAMES[key.api].name} key is empty`
          : `The ${KEY_NAMES[key.api].name} key does not work`,
      text: KEY_NAMES[key.api].use,
      open: 'system' as const,
      action: 'Show'
    })),
    ...empty.map((source) => ({
      id: source.name,
      title: source.name,
      text: source.whenEmpty ?? '',
      open: 'sources' as const,
      action: source.uploadOnly ? 'Upload' : 'Load'
    }))
  ];

  $: history = [
    ...(runs?.items ?? []).map((run) => ({
      id: run.id,
      status: run.status,
      name: runName(run.source),
      text: describeRun(run),
      at: run.started_at
    })),
    ...(backups?.items ?? []).map((run) => ({
      id: run.id,
      status: run.status,
      name: 'Backup',
      text: run.status === 'failed' ? firstLine(run.error_message) : formatBytes(run.size_bytes),
      at: run.started_at
    }))
  ]
    .sort((a, b) => b.at.localeCompare(a.at))
    .slice(0, 8);

  const DOTS: Record<string, string> = { done: 'bg-emerald-400', failed: 'bg-rose-400' };
  $: lastBackup = backups?.summary.last_success_at;
  $: tiles = [
    {
      label: 'Jobs',
      value: running || queued ? `${running} running` : 'None running',
      note: queued ? `${queued} waiting` : '',
      dot: running || queued ? 'bg-amber-400 animate-pulse' : 'bg-emerald-400'
    },
    {
      label: 'Last backup',
      value: lastBackup ? formatShortTime(lastBackup) : backups ? 'Never' : '…',
      note: '',
      dot: backups?.warnings?.length ? 'bg-rose-400' : 'bg-emerald-400'
    },
    {
      label: 'API keys',
      value: !keys
        ? 'Testing…'
        : badKeys.length
          ? `${badKeys.length} not working`
          : `${keys.filter((k) => k.status === 'ok').length} working`,
      note: '',
      dot: !keys ? 'bg-slate-500' : badKeys.length ? 'bg-rose-400' : 'bg-emerald-400'
    },
    {
      label: 'Failed',
      value: failed.length === 0 ? 'Nothing' : failed.length === 1 ? '1 job' : `${failed.length} jobs`,
      note: '',
      dot: failed.length ? 'bg-rose-400' : 'bg-emerald-400'
    }
  ];
</script>

<div class="grid grid-cols-2 md:grid-cols-4 gap-2.5">
  {#each tiles as tile (tile.label)}
    <div class="soft-tile p-4">
      <p class="flex items-center gap-2 text-xs text-slate-400">
        <span class="w-2 h-2 rounded-full {tile.dot}" aria-hidden="true"></span>
        {tile.label}
      </p>
      <p class="mt-1.5 text-lg md:text-2xl font-extrabold text-white leading-tight">{tile.value}</p>
      {#if tile.note}<p class="text-xs text-slate-400">{tile.note}</p>{/if}
    </div>
  {/each}
</div>

<div class="grid grid-cols-1 gap-x-12 gap-y-8 md:grid-cols-[minmax(0,1fr)_22rem]">
  <section class="md:order-last">
    <h2 class="text-base font-bold text-white mb-1">Needs you</h2>
    {#each needs as need (need.id)}
      <div class="line-row">
        <div class="min-w-0 flex-1">
          <p class="font-semibold text-white">{need.title}</p>
          <p class="text-xs text-slate-400 line-clamp-2 break-words">{need.text}</p>
        </div>
        <button
          type="button"
          class="glass-control !h-8 !px-3 shrink-0"
          aria-label="{need.action}: {need.title}"
          on:click={() => dispatch('open', need.open)}
        >
          {need.action}
        </button>
      </div>
    {:else}
      <p class="py-3 text-sm text-slate-400">{latest && backups ? 'Nothing. Everything works.' : waiting}</p>
    {/each}
  </section>

  <section>
    <h2 class="text-base font-bold text-white mb-1">Latest runs</h2>
    {#each history as run (run.id)}
      <div class="line-row">
        <span
          class="w-2 h-2 rounded-full shrink-0 {DOTS[run.status] ?? 'bg-amber-400 animate-pulse'}"
          role="img"
          aria-label={run.status}
        ></span>
        <div class="min-w-0 flex-1 md:flex md:gap-4">
          <p class="font-semibold text-white md:w-36 md:shrink-0">{run.name}</p>
          <p class="text-slate-400 truncate">{run.text}</p>
        </div>
        <p class="text-slate-400 whitespace-nowrap">{formatShortTime(run.at)}</p>
      </div>
    {:else}
      <p class="py-3 text-sm text-slate-400">{runs ? 'Nothing ran yet.' : waiting}</p>
    {/each}
  </section>
</div>
