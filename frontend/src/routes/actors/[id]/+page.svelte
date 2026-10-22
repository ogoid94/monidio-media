<script lang="ts">
  import { page } from '$app/stores';
  import { api, type PersonDetailResponse, type ActorCreditItem } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  const PAGE_SIZE = 12;

  let person: PersonDetailResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let bioExpanded = false;
  let kindFilter: 'all' | 'movie' | 'tv' = 'all';
  let sortBy: 'popularity' | 'newest' | 'rating' = 'popularity';
  let visibleCount = PAGE_SIZE;

  $: rawId = $page.params.id;
  $: if (rawId) {
    const num = Number(rawId);
    if (!isNaN(num) && num > 0) {
      loadPerson(num);
    } else {
      error = 'Invalid actor identifier.';
      loading = false;
    }
  }

  async function loadPerson(personId: number) {
    loading = true;
    error = null;
    bioExpanded = false;
    kindFilter = 'all';
    sortBy = 'popularity';
    visibleCount = PAGE_SIZE;

    const { data, error: apiErr } = await api.GET('/api/v1/actors/{person_id}', {
      params: { path: { person_id: personId } }
    });
    if (apiErr || !data) {
      error = 'Actor details not found.';
      person = null;
    } else {
      person = data;
    }
    loading = false;
  }

  function formatDate(d: string | null | undefined): string | null {
    if (!d) return null;
    try {
      const dt = new Date(d + 'T00:00:00');
      return dt.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
    } catch {
      return d;
    }
  }

  function computeAge(birthday: string | null | undefined, deathday?: string | null): number | null {
    if (!birthday) return null;
    try {
      const birth = new Date(birthday + 'T00:00:00');
      const end = deathday ? new Date(deathday + 'T00:00:00') : new Date();
      let age = end.getFullYear() - birth.getFullYear();
      const m = end.getMonth() - birth.getMonth();
      if (m < 0 || (m === 0 && end.getDate() < birth.getDate())) {
        age--;
      }
      return age >= 0 ? age : null;
    } catch {
      return null;
    }
  }

  function handleFilterChange(nextFilter: 'all' | 'movie' | 'tv') {
    kindFilter = nextFilter;
    visibleCount = PAGE_SIZE;
  }

  function handleSortChange() {
    visibleCount = PAGE_SIZE;
  }

  function loadMore() {
    visibleCount += PAGE_SIZE;
  }

  $: allCredits = person?.credits ?? [];
  $: movieCount = allCredits.filter((c) => c.kind === 'movie').length;
  $: tvCount = allCredits.filter((c) => c.kind === 'tv').length;

  $: filteredCredits = allCredits
    .filter((c) => (kindFilter === 'all' ? true : c.kind === kindFilter))
    .slice()
    .sort((a: ActorCreditItem, b: ActorCreditItem) => {
      if (sortBy === 'newest') {
        return (b.release_year ?? 0) - (a.release_year ?? 0);
      }
      if (sortBy === 'rating') {
        const scoreA = a.imdb_rating ?? a.tmdb_vote_average ?? 0;
        const scoreB = b.imdb_rating ?? b.tmdb_vote_average ?? 0;
        return scoreB - scoreA;
      }
      return 0;
    });

  $: visibleCredits = filteredCredits.slice(0, visibleCount);
  $: remainingCount = Math.max(0, filteredCredits.length - visibleCount);
  $: age = computeAge(person?.birthday, person?.deathday);
  $: isLongBio = (person?.biography?.length ?? 0) > 550;
</script>

<svelte:head>
  <title>{person ? `${person.name} — Monidio Media` : 'Actor Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <button
    type="button"
    on:click={() => history.back()}
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back
  </button>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading actor profile...</span>
  </div>
{:else if error || !person}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Actor not found.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Profile Card -->
    <div class="glass-card relative overflow-visible p-6 md:p-7">
      <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
        <div
          class="absolute -right-24 -top-24 w-96 h-96 rounded-full bg-indigo-500/15 blur-[90px]"
          aria-hidden="true"
        ></div>
      </div>

      <div class="relative z-10 flex flex-col md:flex-row gap-7">
        <!-- Interactive 3D Tilt Portrait (2:3, no overlay buttons) -->
        <div
          use:tilt
          class="w-48 md:w-[230px] aspect-[2/3] rounded-[16px] overflow-hidden border border-white/15 shadow-2xl shrink-0 relative self-center md:self-start bg-[#080a12]"
        >
          {#if person.profile_path}
            <img
              src="https://image.tmdb.org/t/p/w500{person.profile_path}"
              alt={person.name}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs text-slate-500">
              No Photo
            </div>
          {/if}
        </div>

        <div class="flex-1 space-y-5 min-w-0">
          <div>
            <div class="flex items-center gap-2.5 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
                {person.name}
              </h1>
              {#if person.known_for_department}
                <span class="meta-chip !border-indigo-400/35 !bg-indigo-500/15 !text-indigo-200">
                  {person.known_for_department}
                </span>
              {/if}
            </div>

            <!-- Personal Info Pills -->
            <div class="flex flex-wrap items-center gap-2 text-xs text-slate-300 mt-3">
              {#if person.birthday}
                <span class="meta-chip">
                  <span class="text-slate-400">Born:</span>
                  <span>{formatDate(person.birthday)}</span>
                  {#if age != null && !person.deathday}
                    <span class="font-mono text-slate-400">({age}y)</span>
                  {/if}
                </span>
              {/if}
              {#if person.deathday}
                <span class="meta-chip">
                  <span class="text-slate-400">Died:</span>
                  <span>{formatDate(person.deathday)}</span>
                  {#if age != null}
                    <span class="font-mono text-slate-400">(aged {age})</span>
                  {/if}
                </span>
              {/if}
              {#if person.place_of_birth}
                <span class="meta-chip">
                  <span class="text-slate-400">Birthplace:</span>
                  <span>{person.place_of_birth}</span>
                </span>
              {/if}
              <span class="meta-chip">
                <span class="text-slate-400">Credits:</span>
                <span class="font-mono font-semibold text-white">{allCredits.length}</span>
              </span>
            </div>
          </div>

          <!-- External Links -->
          <div class="flex flex-wrap gap-2.5 items-center">
            <a
              href={person.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span>TMDB Profile</span>
            </a>

            {#if person.imdb_url}
              <a
                href={person.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-amber-400/50"
              >
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span>IMDb Profile</span>
              </a>
            {/if}
          </div>

          <!-- Biography -->
          <div class="space-y-2 pt-1">
            <h2 class="bento-label">Biography</h2>
            {#if person.biography}
              <div class="text-sm text-slate-300 leading-relaxed max-w-4xl whitespace-pre-line">
                {#if isLongBio && !bioExpanded}
                  {person.biography.slice(0, 550).trimEnd()}…
                {:else}
                  {person.biography}
                {/if}
              </div>
              {#if isLongBio}
                <button
                  type="button"
                  on:click={() => (bioExpanded = !bioExpanded)}
                  class="text-xs font-semibold text-indigo-300 hover:text-indigo-200 transition-colors"
                >
                  {bioExpanded ? 'Show less' : 'Read full biography'}
                </button>
              {/if}
            {:else}
              <p class="text-sm text-slate-500 italic">
                No biography available for {person.name}.
              </p>
            {/if}
          </div>
        </div>
      </div>
    </div>

    <!-- Starring In / Filmography Section -->
    <div class="space-y-5">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 class="text-lg font-semibold text-white">Starring In</h2>
          <p class="text-xs text-slate-400 font-mono">
            Showing {visibleCredits.length} of {filteredCredits.length} titles
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-3">
          <!-- Kind Filter Pills -->
          <div class="glass-inset p-1 inline-flex items-center gap-1">
            <button
              type="button"
              on:click={() => handleFilterChange('all')}
              class="h-8 px-3 rounded-[9px] text-xs font-semibold transition-all {kindFilter === 'all'
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              All <span class="font-mono">({allCredits.length})</span>
            </button>
            <button
              type="button"
              on:click={() => handleFilterChange('movie')}
              class="h-8 px-3 rounded-[9px] text-xs font-semibold transition-all {kindFilter === 'movie'
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              Movies <span class="font-mono">({movieCount})</span>
            </button>
            <button
              type="button"
              on:click={() => handleFilterChange('tv')}
              class="h-8 px-3 rounded-[9px] text-xs font-semibold transition-all {kindFilter === 'tv'
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-slate-200'}"
            >
              TV Shows <span class="font-mono">({tvCount})</span>
            </button>
          </div>

          <!-- Sort Selector -->
          <label for="actor-credits-sort" class="sr-only">Sort credits</label>
          <select
            id="actor-credits-sort"
            bind:value={sortBy}
            on:change={handleSortChange}
            aria-label="Sort credits"
            class="glass-input h-9 px-3 text-xs font-semibold"
          >
            <option value="popularity">Most Popular</option>
            <option value="newest">Newest First</option>
            <option value="rating">Highest Rated</option>
          </select>
        </div>
      </div>

      {#if visibleCredits.length === 0}
        <div class="glass-card p-8 text-center text-xs text-slate-500">
          No credits found for this filter.
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each visibleCredits as credit (`${credit.kind}-${credit.tmdb_id}`)}
            <div class="flex flex-col space-y-1.5">
              <MediaCard
                kind={credit.kind === 'tv' ? 'tv' : 'movie'}
                tmdbId={credit.tmdb_id}
                title={credit.title}
                releaseYear={credit.release_year ?? null}
                releaseDate={credit.release_date ?? null}
                posterPath={credit.poster_path ?? null}
                tmdbRating={credit.tmdb_vote_average ?? null}
                imdbRating={credit.imdb_rating ?? null}
                status={credit.library_status ?? null}
              />
              {#if credit.character}
                <p
                  class="px-1 text-[11px] text-indigo-300/90 font-medium line-clamp-1"
                  title={`as ${credit.character}`}
                >
                  as {credit.character}
                </p>
              {/if}
            </div>
          {/each}
        </div>

        {#if remainingCount > 0}
          <div class="pt-4 flex justify-center">
            <button
              type="button"
              on:click={loadMore}
              class="glass-control !px-6"
            >
              Load More <span class="font-mono text-slate-400">({remainingCount} remaining)</span>
            </button>
          </div>
        {/if}
      {/if}
    </div>
  </article>
{/if}
