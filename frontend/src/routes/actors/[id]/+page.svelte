<script lang="ts">
  import { page } from '$app/stores';
  import { api, type PersonDetailResponse, type ActorCreditItem } from '$lib/api';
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
      return 0; // default backend order (vote_count + popularity)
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
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back
  </button>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900/90 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading actor profile...</span>
  </div>
{:else if error || !person}
  <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Actor not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Hero Profile Card -->
    <div class="relative rounded-3xl border border-neutral-800/80 bg-neutral-900 shadow-2xl overflow-hidden">
      <div class="absolute inset-0 bg-gradient-to-br from-indigo-950/25 via-neutral-900 to-neutral-950 pointer-events-none"></div>

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-8">
        {#if person.profile_path}
          <img
            src="https://image.tmdb.org/t/p/w500{person.profile_path}"
            alt={person.name}
            class="w-48 md:w-64 aspect-[2/3] rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl flex-shrink-0"
          />
        {:else}
          <div class="w-48 md:w-64 aspect-[2/3] rounded-2xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start flex-shrink-0">
            No Photo
          </div>
        {/if}

        <div class="flex-1 space-y-5 min-w-0">
          <div>
            <div class="flex items-center gap-2.5 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-neutral-100 tracking-tight">
                {person.name}
              </h1>
              {#if person.known_for_department}
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-950/60 border border-indigo-800/60 text-indigo-300">
                  {person.known_for_department}
                </span>
              {/if}
            </div>

            <!-- Personal Info Pills -->
            <div class="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-neutral-400 mt-3 font-medium">
              {#if person.birthday}
                <div>
                  <span class="text-neutral-500">Born:</span>
                  <span class="text-neutral-200 ml-1">{formatDate(person.birthday)}</span>
                  {#if age != null && !person.deathday}
                    <span class="text-neutral-400 ml-1">({age} years old)</span>
                  {/if}
                </div>
              {/if}
              {#if person.deathday}
                <div>
                  <span class="text-neutral-500">Died:</span>
                  <span class="text-neutral-200 ml-1">{formatDate(person.deathday)}</span>
                  {#if age != null}
                    <span class="text-neutral-400 ml-1">(aged {age})</span>
                  {/if}
                </div>
              {/if}
              {#if person.place_of_birth}
                <div>
                  <span class="text-neutral-500">Birthplace:</span>
                  <span class="text-neutral-200 ml-1">{person.place_of_birth}</span>
                </div>
              {/if}
              <div>
                <span class="text-neutral-500">Credits:</span>
                <span class="text-neutral-200 font-mono ml-1">{allCredits.length}</span>
              </div>
            </div>
          </div>

          <!-- External Links -->
          <div class="flex flex-wrap gap-3 items-center">
            <a
              href={person.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-cyan-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-semibold text-neutral-200">TMDB Profile</span>
            </a>

            {#if person.imdb_url}
              <a
                href={person.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span class="font-semibold text-neutral-200">IMDb Profile</span>
              </a>
            {/if}
          </div>

          <!-- Biography -->
          <div class="space-y-2 pt-1">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Biography</h2>
            {#if person.biography}
              <div class="text-sm text-neutral-300 leading-relaxed max-w-4xl whitespace-pre-line">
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
                  class="text-xs font-semibold text-indigo-400 hover:text-indigo-300 transition-colors"
                >
                  {bioExpanded ? 'Show less' : 'Read full biography'}
                </button>
              {/if}
            {:else}
              <p class="text-sm text-neutral-500 italic">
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
          <h2 class="text-lg font-semibold text-neutral-100">Starring In</h2>
          <p class="text-xs text-neutral-400">
            Showing {visibleCredits.length} of {filteredCredits.length} titles
          </p>
        </div>

        <div class="flex flex-wrap items-center gap-3">
          <!-- Kind Filter Pills -->
          <div class="inline-flex rounded-xl bg-neutral-900 p-1 border border-neutral-800">
            <button
              type="button"
              on:click={() => handleFilterChange('all')}
              class="px-3 py-1 rounded-lg text-xs font-semibold transition-colors {kindFilter === 'all'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-neutral-400 hover:text-neutral-200'}"
            >
              All ({allCredits.length})
            </button>
            <button
              type="button"
              on:click={() => handleFilterChange('movie')}
              class="px-3 py-1 rounded-lg text-xs font-semibold transition-colors {kindFilter === 'movie'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-neutral-400 hover:text-neutral-200'}"
            >
              Movies ({movieCount})
            </button>
            <button
              type="button"
              on:click={() => handleFilterChange('tv')}
              class="px-3 py-1 rounded-lg text-xs font-semibold transition-colors {kindFilter === 'tv'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-neutral-400 hover:text-neutral-200'}"
            >
              TV Shows ({tvCount})
            </button>
          </div>

          <!-- Sort Selector -->
          <select
            bind:value={sortBy}
            on:change={handleSortChange}
            aria-label="Sort credits"
            class="rounded-xl bg-neutral-900 border border-neutral-800 px-3 py-1.5 text-xs font-semibold text-neutral-200 focus:border-indigo-500 focus:outline-none"
          >
            <option value="popularity">Most Popular</option>
            <option value="newest">Newest First</option>
            <option value="rating">Highest Rated</option>
          </select>
        </div>
      </div>

      {#if visibleCredits.length === 0}
        <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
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
                posterPath={credit.poster_path ?? null}
                tmdbRating={credit.tmdb_vote_average ?? null}
                imdbRating={credit.imdb_rating ?? null}
                status={credit.library_status ?? null}
              />
              {#if credit.character}
                <p
                  class="px-1 text-[11px] text-indigo-400/90 font-medium line-clamp-1"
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
              class="px-6 py-2.5 rounded-xl bg-neutral-900 hover:bg-neutral-800 border border-neutral-700/80 hover:border-indigo-500/50 text-xs font-semibold text-neutral-100 transition-all shadow-sm"
            >
              Load More ({remainingCount} remaining)
            </button>
          </div>
        {/if}
      {/if}
    </div>
  </article>
{/if}
