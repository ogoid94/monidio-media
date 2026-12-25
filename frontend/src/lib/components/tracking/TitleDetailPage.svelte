<script lang="ts">
  import { api, type MediaTrackingStateResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import BackLink from '$lib/components/ui/BackLink.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { runAction } from '$lib/utils/action';
  import { KINDS, type TitleKind } from '$lib/utils/media';
  import { loadTitleDetail, type TitleDetail } from '$lib/utils/titleDetails';
  import CompletionTimes from './CompletionTimes.svelte';
  import GameProgress from './GameProgress.svelte';
  import HistoryEventRow from './HistoryEventRow.svelte';
  import MediaDetailHero from './MediaDetailHero.svelte';
  import NotesEditor from './NotesEditor.svelte';
  import RatingInput from './RatingInput.svelte';
  import ScreenshotStrip from './ScreenshotStrip.svelte';
  import TrackingBar from './TrackingBar.svelte';

  /** The page of a book, board game or video game. */
  export let kind: TitleKind;
  export let externalId: string;

  let detail: TitleDetail | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let editingId: string | null = null;

  $: info = KINDS[kind];
  $: void load(externalId);

  async function load(id: string) {
    loading = true;
    error = null;
    detail = null;
    tracking = null;
    const result = await loadTitleDetail(kind, id);
    if (id !== externalId) return;
    loading = false;
    if ('error' in result) {
      error = result.error;
      return;
    }
    detail = result.detail;
    await loadTracking();
  }

  async function loadTracking() {
    if (!detail) return;
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: detail.mediaId } }
    });
    if (!data || data.media_id !== detail?.mediaId) return;
    tracking = data;
    syncMediaStatusInDiscoverState({
      kind,
      externalId,
      status: data.library_entry?.status ?? null
    });
  }

  $: events = tracking?.watch_events ?? [];
  $: groups = (detail?.groups ?? []).filter((g) => g.items.length > 0);
  $: factCards = [
    { label: 'Details', facts: detail?.facts ?? [] },
    { label: 'Rankings', facts: detail?.rankings ?? [] }
  ].filter((card) => card.facts.length > 0);

  async function saveDate(eventId: string, iso: string | null) {
    const saved = await runAction(
      api.PATCH('/api/v1/watch-events/{event_id}', {
        params: { path: { event_id: eventId } },
        body: { watched_at: iso }
      }),
      'Could not change the date'
    );
    if (!saved) return;
    editingId = null;
    await loadTracking();
  }

  async function deleteEvent(eventId: string) {
    await runAction(
      api.DELETE('/api/v1/watch-events/{event_id}', { params: { path: { event_id: eventId } } }),
      `Could not remove the ${info.history.one}`
    );
    await loadTracking();
  }
</script>

<svelte:head>
  <title>{detail?.title ?? info.label} — Monidio Media</title>
</svelte:head>

<div class="mb-4">
  <BackLink fallback={info.path} />
</div>

{#if loading}
  <LoadingCard message="Loading {info.label.toLowerCase()}..." />
{:else if error || !detail}
  <div class="glass-card p-8 border-rose-400/30 text-center space-y-4">
    <p class="text-sm text-rose-300">{error ?? 'Title not found.'}</p>
    <div class="flex flex-wrap items-center justify-center gap-2.5">
      <a href={info.path} class="glass-control">Back to {info.section}</a>
      <button type="button" on:click={() => load(externalId)} class="btn-primary-action">Try Again</button>
    </div>
  </div>
{:else}
  <article class="space-y-6">
    <MediaDetailHero
      title={detail.title}
      posterPath={detail.posterPath}
      posterFallback="No Cover"
      backdropPath={detail.backdropPath}
      type={detail.type}
      containPoster={kind === 'boardgame'}
      overview={detail.description}
      genres={detail.tags}
      directorsOrCreators={detail.people.map((name) => ({ name }))}
      directorsOrCreatorsLabel="{detail.peopleLabel}:"
    >
      <svelte:fragment slot="meta-top">
        {#if detail.summary.length > 0}
          <p class="text-xs text-slate-400 mt-2">{detail.summary.join(' · ')}</p>
        {/if}
      </svelte:fragment>

      <TrackingBar
        slot="actions"
        mediaId={detail.mediaId}
        {kind}
        {externalId}
        {tracking}
        isUnreleased={detail.isUnreleased}
        canFollow={kind === 'game'}
        single
        watchCount={events.length}
        on:change={loadTracking}
      />

      <div slot="ratings" class="relative z-20 flex flex-wrap gap-2.5 items-center">
        {#if detail.isUnreleased}
          <span class="meta-chip">Unreleased</span>
        {:else}
          <RatingInput
            mediaId={detail.mediaId}
            rating={tracking?.title_rating ?? null}
            label="Your Score"
            on:change={loadTracking}
          />
        {/if}
        {#each detail.scores as score, i (score.source)}
          {@const url = i === 0 ? detail.sourceUrl : null}
          <svelte:element
            this={url ? 'a' : 'span'}
            href={url || undefined}
            target={url ? '_blank' : undefined}
            rel={url ? 'noopener noreferrer' : undefined}
            class="glass-control"
          >
            <span class="text-slate-400">{score.source}</span>
            <span class="font-bold text-white">★ {score.value.toFixed(1)}</span>
            {#if score.votes}
              <span class="text-slate-400 text-[11px]">({score.votes.toLocaleString()})</span>
            {/if}
          </svelte:element>
        {/each}
        {#if detail.trailerUrl}
          <a
            href={detail.trailerUrl}
            target="_blank"
            rel="noopener noreferrer"
            class="glass-control hover:!border-rose-400/50"
          >
            <Icon name="play" className="w-4 h-4 text-rose-400" />
            <span>Watch Trailer</span>
          </a>
        {/if}
      </div>
    </MediaDetailHero>

    {#if factCards.length > 0 || groups.length > 0}
      <div class="grid grid-cols-1 md:grid-cols-2 gap-5">
        {#each factCards as card (card.label)}
          <div class="glass-card p-6">
            <h2 class="bento-label mb-3.5">{card.label}</h2>
            <dl class="grid grid-cols-2 gap-x-6 gap-y-3 text-xs">
              {#each card.facts as fact (fact.label)}
                <div>
                  <dt class="text-slate-400">{fact.label}</dt>
                  <dd class="font-semibold text-slate-200 mt-0.5">{fact.value}</dd>
                </div>
              {/each}
            </dl>
          </div>
        {/each}
        {#if kind === 'game' && !detail.isUnreleased}
          <CompletionTimes {externalId} />
        {/if}
        {#each groups as group (group.label)}
          <div class="glass-card p-6">
            <h2 class="bento-label mb-3.5">{group.label}</h2>
            <div class="flex flex-wrap gap-1.5">
              {#each group.items as item (item)}
                <span class="meta-chip">{item}</span>
              {/each}
            </div>
          </div>
        {/each}
      </div>
    {/if}

    {#if detail.screenshots.length > 0}
      <ScreenshotStrip title={detail.title} screenshots={detail.screenshots} />
    {/if}

    {#if kind === 'game' && tracking?.library_entry && !detail.isUnreleased}
      <div class="glass-card p-6 space-y-3">
        <h2 class="bento-label">Your Game</h2>
        <GameProgress
          mediaId={detail.mediaId}
          hours={tracking.library_entry.hours_played ?? null}
          platform={tracking.library_entry.platform ?? null}
          platforms={detail.platforms}
          on:change={loadTracking}
        />
      </div>
    {/if}

    {#if events.length > 0}
      <div class="glass-card p-6">
        <h2 class="bento-label mb-1.5">History</h2>
        <div class="divide-y divide-white/[0.06] max-h-80 overflow-y-auto">
          {#each events as event (event.id)}
            <HistoryEventRow
              {event}
              bind:editingId
              on:saveDate={(e) => saveDate(e.detail.eventId, e.detail.iso)}
              on:deleteEvent={(e) => deleteEvent(e.detail)}
            />
          {/each}
        </div>
      </div>
    {/if}

    <div class="glass-card p-6">
      <NotesEditor
        mediaId={detail.mediaId}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={loadTracking}
      />
    </div>

    <p class="text-[11px] text-slate-500">
      Data from
      {#if detail.sourceUrl}
        <a
          href={detail.sourceUrl}
          target="_blank"
          rel="noopener noreferrer"
          class="underline decoration-white/20 hover:text-indigo-300">{detail.source}</a
        >{:else}{detail.source}{/if}.
      {detail.sourceNote ? `${detail.sourceNote}.` : ''}
    </p>
  </article>
{/if}
