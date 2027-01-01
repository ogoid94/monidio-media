<script lang="ts">
  import type {
    BackupHistoryResponse,
    IngestionRunsResponse,
    JobFailuresResponse,
    LanesStatusResponse
  } from '$lib/api';
  import RunRow from './RunRow.svelte';
  import {
    formatBytes,
    formatDuration,
    formatDurationBetween,
    formatShortTime
  } from './format';
  import { describeRun, firstLine, jobName, runName } from './sources';

  /** Everything that runs, ran or failed. */
  export let lanes: LanesStatusResponse | null;
  export let failures: JobFailuresResponse | null;
  export let runs: IngestionRunsResponse | null;
  export let backups: BackupHistoryResponse | null;

  // Large jobs run one at a time, the others next to them
  $: laneRows = lanes
    ? [
        { name: 'Large jobs', lane: lanes.bulk },
        { name: 'Other jobs', lane: lanes.other }
      ]
    : [];
  const joined = (...parts: string[]) => parts.filter((p) => p && p !== '—').join(' · ');
</script>

<section>
  <h2 class="text-base font-bold text-white mb-1">Running now</h2>
  {#each laneRows as { name, lane } (name)}
    <div class="line-row">
      <p class="font-semibold text-white flex-1">{name}</p>
      <p class="text-slate-400">
        {lane.running} of {lane.concurrency_limit} running{lane.queued ? `, ${lane.queued} waiting` : ''}
      </p>
    </div>
    {#each lane.jobs ?? [] as job (job.id)}
      <div class="line-row pl-5">
        <span class="w-2 h-2 rounded-full shrink-0 bg-amber-400 animate-pulse" aria-hidden="true"></span>
        <p class="text-slate-200 flex-1">{jobName(job.type)}</p>
        <p class="text-slate-400 text-right">
          {joined(
            job.status === 'queued' ? 'waiting' : 'running',
            job.attempts > 1 ? `attempt ${job.attempts}` : '',
            job.heartbeat_age_seconds != null
              ? `last sign of life ${Math.round(job.heartbeat_age_seconds)} s ago`
              : ''
          )}
        </p>
      </div>
    {/each}
  {/each}
</section>

{#if failures}
  <section>
    <div class="flex flex-wrap items-baseline justify-between gap-x-4 mb-1">
      <h2 class="text-base font-bold text-white">Failed jobs</h2>
      <p class="text-xs text-slate-400">
        {failures.failed_count} in total, {failures.lost_leases_count} interrupted
      </p>
    </div>
    {#each failures.items ?? [] as job (job.id)}
      <RunRow
        status="failed"
        name={jobName(job.type)}
        text={firstLine(job.error)}
        details={joined(
          job.attempts > 1 ? `${job.attempts} attempts` : '',
          formatShortTime(job.finished_at ?? job.created_at)
        )}
        log={job.error}
      />
    {:else}
      <p class="py-3 text-sm text-slate-400">No job has failed.</p>
    {/each}
  </section>
{/if}

{#if runs}
  <section>
    <h2 class="text-base font-bold text-white mb-1">Sources</h2>
    {#each runs.items as run (run.id)}
      <RunRow
        status={run.status}
        name={runName(run.source)}
        text={describeRun(run)}
        details={joined(
          formatDurationBetween(run.started_at, run.finished_at),
          formatShortTime(run.started_at)
        )}
        log={run.log_tail}
        counts={run.counts}
      />
    {:else}
      <p class="py-3 text-sm text-slate-400">No source was loaded yet.</p>
    {/each}
  </section>
{/if}

{#if backups}
  <section>
    <div class="flex flex-wrap items-baseline justify-between gap-x-4 mb-1">
      <h2 class="text-base font-bold text-white">Backups</h2>
      <p class="text-xs text-slate-400">{backups.summary.total_runs} in total</p>
    </div>
    {#each backups.items as run (run.id)}
      <RunRow
        status={run.status}
        name={formatShortTime(run.started_at)}
        text={run.file_name ?? (firstLine(run.error_message) || 'No file')}
        details={joined(formatBytes(run.size_bytes), formatDuration(run.duration_ms))}
        log={run.error_message}
      />
    {:else}
      <p class="py-3 text-sm text-slate-400">No backup yet.</p>
    {/each}
  </section>
{/if}
