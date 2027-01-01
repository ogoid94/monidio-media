<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LatestRunsResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import CatalogUpload from './CatalogUpload.svelte';
  import { formatShortTime } from './format';
  import { SOURCES, describeRun, firstLine, type Run, type Source } from './sources';

  /** One row per source: how the last load went, and buttons to load it again. */
  export let latest: LatestRunsResponse | null;
  /** Recent runs, to find the last uploaded MyAnimeList file. */
  export let runs: Run[];
  /** Status of the jobs that wait or run now, by type. */
  export let active: Record<string, string>;
  /** The job that is being started. */
  export let starting: string | null;

  const dispatch = createEventDispatcher<{ run: string; uploaded: void }>();
  let uploading: 'mal' | 'boardgames' | null = null;

  $: lastRun = (source: string) => latest?.runs.find((run) => run.source === source) ?? null;
  $: malFile =
    [lastRun('mal'), ...runs].find((run) => run?.source === 'mal' && run.counts?.from_upload) ?? null;

  function describe(source: Source, latest: LatestRunsResponse | null) {
    const run = latest?.runs.find((r) => r.source === source.run);
    const job = latest?.jobs.find((j) => j.type === source.job);
    const jobIsNewer = (job?.finished_at ?? '') > (run?.finished_at ?? run?.started_at ?? '');
    // A job can fail before it writes a run
    if (job?.status === 'failed' && (!run || jobIsNewer)) {
      return { status: 'failed', text: firstLine(job.error) || 'Failed', at: job.finished_at };
    }
    if (run) return { status: run.status, text: describeRun(run), at: run.finished_at ?? run.started_at };
    if (job) return { status: 'done', text: 'Refreshed', at: job.finished_at };
    return { status: 'none', text: latest ? (source.uploadOnly ? 'No file yet' : 'Never run') : '', at: null };
  }

  $: rows = SOURCES.map((source) => ({ source, ...describe(source, latest) }));
  const DOTS: Record<string, string> = {
    done: 'bg-emerald-400',
    failed: 'bg-rose-400',
    none: 'bg-slate-600'
  };
</script>

<div>
  {#each rows as { source, status, text, at } (source.name)}
    {@const busy = active[source.job]}
    <div class="line-row">
      <span
        class="w-2 h-2 rounded-full shrink-0 {busy
          ? 'bg-amber-400 animate-pulse'
          : (DOTS[status] ?? 'bg-amber-400 animate-pulse')}"
        aria-hidden="true"
      ></span>
      <div class="min-w-0 flex-1 md:grid md:grid-cols-[9rem_16rem_minmax(0,1fr)_9rem] md:gap-4">
        <p class="font-semibold text-white">{source.name}</p>
        <p class="hidden md:block text-slate-400">{source.use}</p>
        <p class="truncate {status === 'failed' && !busy ? 'text-rose-300' : 'text-slate-400 md:text-slate-200'}">
          {busy ? (busy === 'queued' ? 'Waiting to start' : 'Running') : text}
        </p>
        <p class="text-slate-400">{busy ? '' : formatShortTime(at)}</p>
      </div>
      <div class="flex justify-end gap-1.5 shrink-0 md:w-44">
        {#if source.upload}
          <button
            type="button"
            class="glass-control !h-9 !px-3"
            aria-label="Upload a file for {source.name}"
            on:click={() => (uploading = source.upload ?? null)}
          >
            <Icon name="upload" className="w-4 h-4" />
            <span class={source.uploadOnly ? '' : 'hidden md:inline'}>Upload</span>
          </button>
        {/if}
        {#if !source.uploadOnly}
          <button
            type="button"
            class="glass-control !h-9 !px-3.5"
            aria-label="Run {source.name}"
            disabled={Boolean(busy) || starting === source.job}
            on:click={() => dispatch('run', source.job)}
          >
            Run
          </button>
        {/if}
      </div>
    </div>
  {/each}
</div>

{#if uploading === 'mal'}
  <Sheet modal title="MyAnimeList file" on:close={() => (uploading = null)}>
    <CatalogUpload
      url="/api/v1/admin/mal/upload"
      accept=".csv,.zip"
      maxSize="50 MB"
      counts={[
        ['upserted', 'anime loaded'],
        ['matched', 'in your catalogue'],
        ['rejected', 'rejected']
      ]}
      lastRun={malFile}
      busy={Boolean(active['mal_sync'])}
      on:uploaded={() => dispatch('uploaded')}
    >
      Fills in scores and member counts, also of older anime. The file needs a column mal_id,
      anime_id or id, and score or members. Empty cells never erase anything. Press Run afterwards
      to update the newest seasons.
      <svelte:fragment slot="note">
        {#if malFile?.log_tail?.startsWith('None of them')}{malFile.log_tail}{/if}
      </svelte:fragment>
    </CatalogUpload>
  </Sheet>
{:else if uploading === 'boardgames'}
  <Sheet modal title="Board games file" on:close={() => (uploading = null)}>
    <CatalogUpload
      url="/api/v1/admin/boardgames/upload"
      accept=".csv"
      maxSize="50 MB"
      counts={[
        ['added', 'added'],
        ['updated', 'updated'],
        ['expansions_skipped', 'expansions skipped'],
        ['rejected', 'rejected']
      ]}
      lastRun={lastRun('boardgames')}
      busy={Boolean(active['boardgame_import'])}
      on:uploaded={() => dispatch('uploaded')}
    >
      A CSV with your own columns or BoardGameGeek's rankings file. Every game in it is imported,
      expansions are skipped. Known games are updated, empty cells never erase anything, and no game
      is ever deleted.
    </CatalogUpload>
  </Sheet>
{/if}
