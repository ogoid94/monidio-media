<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ScreenCardItem,
    type ScreenRecommendationItem,
    type LibraryEntryResponse,
    type ListSummaryResponse
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import LibraryGridView from '$lib/components/tracking/LibraryGridView.svelte';
  import TriStateGenreFilter from '$lib/components/tracking/TriStateGenreFilter.svelte';
  import RatingVotesPresetFilter from '$lib/components/tracking/RatingVotesPresetFilter.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  export let section: 'movie' | 'tv';

  const sectionTitle = section === 'movie' ? 'Movies' : 'TV Shows';

  let mode: 'library' | 'trending' | 'discover' | 'for-you' = 'discover';

  // For You state
  let forYouItems: ScreenRecommendationItem[] = [];
  let forYouInsufficient = false;
  let forYouMinRequired = 3;
  let forYouCurrentCount = 0;

  // Library state
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let librarySortBy: 'updated_at' | 'rating' | 'title' | 'release_year' = 'updated_at';
  let libraryUnrated = false;
  let librarySortDir: 'asc' | 'desc' = 'desc';
  let libraryItems: LibraryEntryResponse[] = [];
  let userLists: ListSummaryResponse[] = [];

  // Shared Trending & Discover filters
  let hiddenStatuses: string[] = [];
  let hideUnreleased = false;

  const STATUS_PILLS = [
    { id: 'watching', label: 'Watching' },
    { id: 'completed', label: 'Completed' },
    { id: 'plan_to_watch', label: 'Plan to Watch' },
    { id: 'dropped', label: 'Dropped' }
  ];

  const MOVIE_GENRES = [
    'Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Fantasy', 'History', 'Horror', 'Music',
    'Mystery', 'Romance', 'Science Fiction', 'Thriller', 'War', 'Western'
  ];

  const TV_GENRES = [
    'Action & Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Kids', 'Mystery', 'News', 'Reality',
    'Sci-Fi & Fantasy', 'Soap', 'Talk', 'War & Politics', 'Western'
  ];

  const LANGUAGES = [
    { label: 'English', code: 'en' },
    { label: 'Hindi', code: 'hi' },
    { label: 'Punjabi', code: 'pa' },
    { label: 'Korean', code: 'ko' },
    { label: 'Japanese', code: 'ja' },
    { label: 'Spanish', code: 'es' },
    { label: 'French', code: 'fr' },
    { label: 'Tamil', code: 'ta' },
    { label: 'Telugu', code: 'te' },
    { label: 'Chinese', code: 'zh' }
  ];

  $: availableGenres = section === 'movie' ? MOVIE_GENRES : TV_GENRES;

  const MIN_YEAR = 1990;
  const MAX_YEAR = new Date().getFullYear() + 1;

  // Unified Discover state (either IMDb or TMDB rating filters)
  let items: ScreenCardItem[] = [];
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
  let selectedLanguages: string[] = [];
  let excludedLanguages: string[] = [];
  let yearFrom: number = MIN_YEAR;
  let yearTo: number = MAX_YEAR;
  let runtimeMin: number = 0;
  let runtimeMax: number = 300;
  let ratingSource: 'imdb' | 'tmdb' = 'imdb';
  let minTmdbRating = '';
  let minTmdbVotes = '';
  let minImdbRating = '';
  let minImdbVotes = '';
  let sortBy = 'popularity';
  let sortDir: 'desc' | 'asc' = 'desc';

  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;

  function switchRatingSource(newSource: 'imdb' | 'tmdb') {
    if (ratingSource === newSource) return;
    ratingSource = newSource;
    if (newSource === 'imdb') {
      minTmdbRating = '';
      minTmdbVotes = '';
      if (sortBy === 'tmdb_rating' || sortBy === 'tmdb_votes') {
        sortBy = 'popularity';
      }
    } else {
      minImdbRating = '';
      minImdbVotes = '';
      if (sortBy === 'imdb_wr' || sortBy === 'imdb_rating' || sortBy === 'imdb_votes') {
        sortBy = 'popularity';
      }
    }
    persistCurrentState();
  }

  function toggleHideStatus(s: string) {
    if (hiddenStatuses.includes(s)) {
      hiddenStatuses = hiddenStatuses.filter((item) => item !== s);
    } else {
      hiddenStatuses = [...hiddenStatuses, s];
    }
    fetchDiscoverOrTrending(true);
  }

  function handleToggleHideUnreleased() {
    fetchDiscoverOrTrending(true);
  }

  function toggleLanguage(code: string) {
    if (selectedLanguages.includes(code)) {
      selectedLanguages = selectedLanguages.filter((item) => item !== code);
      excludedLanguages = [...excludedLanguages, code];
    } else if (excludedLanguages.includes(code)) {
      excludedLanguages = excludedLanguages.filter((item) => item !== code);
    } else {
      selectedLanguages = [...selectedLanguages, code];
    }
  }

  function persistCurrentState() {
    if (mode === 'for-you' || mode === 'library') return;
    saveDiscoverState(section, {
      mode,
      libraryStatus,
      query: '',
      selectedGenres,
      excludedGenres,
      selectedLanguages,
      excludedLanguages,
      yearFrom,
      yearTo,
      runtimeMin,
      runtimeMax,
      minRating: minTmdbRating ? Number(minTmdbRating) : null,
      minVotes: minTmdbVotes ? Number(minTmdbVotes) : null,
      minImdbRating: minImdbRating ? Number(minImdbRating) : null,
      minImdbVotes: minImdbVotes ? Number(minImdbVotes) : null,
      ratingSource,
      hiddenStatuses,
      hideUnreleased,
      sortBy,
      sortDir,
      items,
      cursor: nextCursor,
      appliedQueryParams
    });
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (mode !== 'discover') params.set('tab', mode);
    if (mode === 'library' && libraryStatus) params.set('status', libraryStatus);
    if (mode === 'discover') {
      if (selectedGenres.length > 0) params.set('genre', selectedGenres.join(','));
      if (excludedGenres.length > 0) params.set('xgenre', excludedGenres.join(','));
      if (selectedLanguages.length > 0) params.set('lang', selectedLanguages.join(','));
      if (excludedLanguages.length > 0) params.set('xlang', excludedLanguages.join(','));
      if (yearFrom !== MIN_YEAR) params.set('yfrom', String(yearFrom));
      if (yearTo !== MAX_YEAR) params.set('yto', String(yearTo));
      if (runtimeMin !== 0) params.set('rmin', String(runtimeMin));
      if (runtimeMax !== 300) params.set('rmax', String(runtimeMax));
      if (ratingSource !== 'imdb') params.set('src', ratingSource);
      const activeRating = ratingSource === 'imdb' ? minImdbRating : minTmdbRating;
      const activeVotes = ratingSource === 'imdb' ? minImdbVotes : minTmdbVotes;
      if (activeRating) params.set('minr', activeRating);
      if (activeVotes) params.set('minv', activeVotes);
      if (sortBy !== 'popularity') params.set('sort', sortBy);
      if (sortDir !== 'desc') params.set('dir', sortDir);
      if (hideUnreleased) params.set('unrel', '1');
      if (hiddenStatuses.length > 0) params.set('hide', hiddenStatuses.join(','));
    }
    const qs = params.toString();
    const newUrl = qs ? `?${qs}` : window.location.pathname;
    if (window.location.search !== (qs ? `?${qs}` : '')) {
      goto(newUrl, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  $: discoverChips = (() => {
    const chips: { id: string; label: string }[] = [];
    for (const g of selectedGenres) chips.push({ id: `g:${g}`, label: `+ ${g}` });
    for (const g of excludedGenres) chips.push({ id: `xg:${g}`, label: `− ${g}` });
    for (const code of selectedLanguages) {
      const lbl = LANGUAGES.find((l) => l.code === code)?.label ?? code;
      chips.push({ id: `l:${code}`, label: `+ ${lbl}` });
    }
    for (const code of excludedLanguages) {
      const lbl = LANGUAGES.find((l) => l.code === code)?.label ?? code;
      chips.push({ id: `xl:${code}`, label: `− ${lbl}` });
    }
    if (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR) {
      chips.push({ id: 'year', label: `Year: ${yearFrom}–${yearTo}` });
    }
    if (runtimeMin !== 0 || runtimeMax !== 300) {
      chips.push({ id: 'runtime', label: `Runtime: ${runtimeMin}–${runtimeMax}m` });
    }
    const activeRating = ratingSource === 'imdb' ? minImdbRating : minTmdbRating;
    const activeVotes = ratingSource === 'imdb' ? minImdbVotes : minTmdbVotes;
    const srcLabel = ratingSource === 'imdb' ? 'IMDb' : 'TMDB';
    if (activeRating) chips.push({ id: 'minr', label: `${srcLabel} ≥ ${activeRating}★` });
    if (activeVotes) {
      const n = Number(activeVotes);
      const vLabel = n >= 1000 ? `${n / 1000}k+` : `${n}+`;
      chips.push({ id: 'minv', label: `${srcLabel} ${vLabel} votes` });
    }
    if (sortBy !== 'popularity' || sortDir !== 'desc') {
      chips.push({ id: 'sort', label: `Sort: ${sortBy.replace('_', ' ')} (${sortDir})` });
    }
    return chips;
  })();

  function removeDiscoverChip(chipId: string) {
    if (chipId.startsWith('g:')) {
      const g = chipId.slice(2);
      selectedGenres = selectedGenres.filter((x) => x !== g);
    } else if (chipId.startsWith('xg:')) {
      const g = chipId.slice(3);
      excludedGenres = excludedGenres.filter((x) => x !== g);
    } else if (chipId.startsWith('l:')) {
      const c = chipId.slice(2);
      selectedLanguages = selectedLanguages.filter((x) => x !== c);
    } else if (chipId.startsWith('xl:')) {
      const c = chipId.slice(3);
      excludedLanguages = excludedLanguages.filter((x) => x !== c);
    } else if (chipId === 'year') {
      yearFrom = MIN_YEAR;
      yearTo = MAX_YEAR;
    } else if (chipId === 'runtime') {
      runtimeMin = 0;
      runtimeMax = 300;
    } else if (chipId === 'minr') {
      minImdbRating = '';
      minTmdbRating = '';
    } else if (chipId === 'minv') {
      minImdbVotes = '';
      minTmdbVotes = '';
    } else if (chipId === 'sort') {
      sortBy = 'popularity';
      sortDir = 'desc';
    }
    fetchDiscoverOrTrending(true);
  }

  $: activeFiltersCount =
    selectedGenres.length +
    excludedGenres.length +
    selectedLanguages.length +
    excludedLanguages.length +
    (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR ? 1 : 0) +
    (runtimeMin !== 0 || runtimeMax !== 300 ? 1 : 0) +
    (ratingSource === 'imdb'
      ? (minImdbRating ? 1 : 0) + (minImdbVotes ? 1 : 0)
      : (minTmdbRating ? 1 : 0) + (minTmdbVotes ? 1 : 0)) +
    (hideUnreleased ? 1 : 0) +
    (hiddenStatuses.length > 0 ? 1 : 0) +
    (sortBy !== 'popularity' || sortDir !== 'desc' ? 1 : 0);

  function buildSortParam(): string {
    const releaseField = section === 'movie' ? 'primary_release_date' : 'first_air_date';
    if (sortBy === 'release_date') return `${releaseField}.${sortDir}`;
    if (sortBy === 'tmdb_rating') return `vote_average.${sortDir}`;
    if (sortBy === 'tmdb_votes') return `vote_count.${sortDir}`;
    if (sortBy === 'imdb_rating') return `imdb_rating.${sortDir}`;
    if (sortBy === 'imdb_votes') return `imdb_votes.${sortDir}`;
    if (sortBy === 'imdb_wr') return `imdb_wr.${sortDir}`;
    return `popularity.${sortDir}`;
  }

  async function fetchLibrary(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      libraryItems = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/library', {
      params: {
        query: {
          kind: section,
          status: libraryStatus || undefined,
          sort_by: librarySortBy,
          sort_dir: librarySortDir,
          unrated: libraryUnrated || undefined,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load library items.';
    } else {
      libraryItems = reset ? data.items : [...libraryItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
      persistCurrentState();
    }
  }

  function getActiveQueryParams(): Record<string, any> {
    const effectiveMode = mode === 'trending' ? 'trending' : 'discover';

    const queryParams: Record<string, any> = {
      mode: effectiveMode,
      exclude_status: hiddenStatuses.length > 0 ? [...hiddenStatuses] : undefined,
      hide_unreleased: hideUnreleased || undefined
    };

    if (effectiveMode === 'discover') {
      if (selectedGenres.length > 0) queryParams.genre = [...selectedGenres];
      if (excludedGenres.length > 0) queryParams.excluded_genre = [...excludedGenres];
      if (selectedLanguages.length > 0) queryParams.language = [...selectedLanguages];
      if (excludedLanguages.length > 0) queryParams.excluded_language = [...excludedLanguages];
      if (yearFrom !== MIN_YEAR) queryParams.year_from = yearFrom;
      if (yearTo !== MAX_YEAR) queryParams.year_to = yearTo;
      if (runtimeMin !== 0) queryParams.runtime_min = runtimeMin;
      if (runtimeMax !== 300) queryParams.runtime_max = runtimeMax;
      if (ratingSource === 'imdb') {
        if (minImdbRating) queryParams.min_imdb_rating = Number(minImdbRating);
        if (minImdbVotes) queryParams.min_imdb_votes = Number(minImdbVotes);
      } else {
        if (minTmdbRating) queryParams.min_rating = Number(minTmdbRating);
        if (minTmdbVotes) queryParams.min_votes = Number(minTmdbVotes);
      }
      queryParams.sort_by = buildSortParam();
    }
    return queryParams;
  }

  let appliedQueryParams: Record<string, any> | null = null;

  $: pendingFilterSignature = JSON.stringify({
    selectedGenres,
    excludedGenres,
    selectedLanguages,
    excludedLanguages,
    yearFrom,
    yearTo,
    runtimeMin,
    runtimeMax,
    ratingSource,
    minTmdbRating,
    minTmdbVotes,
    minImdbRating,
    minImdbVotes,
    sortBy,
    sortDir
  });
  let appliedFilterSignature = '';
  $: isFilterDirty =
    mode === 'discover' &&
    appliedFilterSignature !== '' &&
    pendingFilterSignature !== appliedFilterSignature;

  async function fetchDiscoverOrTrending(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset || !appliedQueryParams) {
      items = reset ? [] : items;
      nextCursor = reset ? null : nextCursor;
      appliedQueryParams = getActiveQueryParams();
      appliedFilterSignature = pendingFilterSignature;
      if (reset) syncUrl();
    }

    const queryParams: Record<string, any> = {
      ...appliedQueryParams,
      cursor: reset ? undefined : (nextCursor ?? undefined)
    };

    const { data, error: apiErr } = await (section === 'movie'
      ? api.GET('/api/v1/movies', { params: { query: queryParams as any } })
      : api.GET('/api/v1/tv', { params: { query: queryParams as any } }));

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = `Failed to load ${sectionTitle.toLowerCase()}.`;
    } else {
      if (reset) {
        items = data.items;
      } else {
        const seen = new Set(items.map((i) => `${i.kind}:${i.tmdb_id || i.imdb_id}`));
        const uniqueNew = data.items.filter((i) => !seen.has(`${i.kind}:${i.tmdb_id || i.imdb_id}`));
        items = [...items, ...uniqueNew];
      }
      nextCursor = data.next_cursor ?? null;
      persistCurrentState();
      resolveMissingPosters(data.items);
    }
  }

  async function resolveMissingPosters(newItems: ScreenCardItem[], pruneUnmatched = false) {
    const reqId = activeRequestId;
    const missing = newItems.filter(
      (it) => it.imdb_id && (!it.poster_path || it.tmdb_vote_average == null || it.tmdb_id === 0)
    );
    if (missing.length === 0) return;

    for (let i = 0; i < missing.length; i += 50) {
      const chunk = missing.slice(i, i + 50).map((it) => it.imdb_id as string);
      try {
        const { data } = await api.GET('/api/v1/imdb/posters', {
          params: {
            query: {
              tconst: chunk,
              section
            }
          }
        });
        if (reqId !== activeRequestId) return;
        if (data && data.posters) {
          const postersMap = data.posters;
          items = items
            .filter((it) => {
              if (!it.imdb_id) return true;
              const p = postersMap[it.imdb_id];
              if (!p) return true;
              if (p.is_anime) return false;
              if (pruneUnmatched && it.tmdb_id === 0 && !p.tmdb_id) return false;
              return true;
            })
            .map((it) => {
              if (it.imdb_id && postersMap[it.imdb_id]) {
                const p = postersMap[it.imdb_id];
                return {
                  ...it,
                  poster_path: it.poster_path || p.poster_path,
                  tmdb_id: it.tmdb_id && it.tmdb_id > 0 ? it.tmdb_id : (p.tmdb_id ?? it.tmdb_id),
                  tmdb_vote_average:
                    it.tmdb_vote_average != null ? it.tmdb_vote_average : (p.tmdb_vote_average ?? null)
                };
              }
              return it;
            });
          persistCurrentState();
        }
      } catch {
        // Ignore background poster resolution error
      }
    }
  }

  async function fetchForYou() {
    const reqId = ++activeRequestId;
    loading = true;
    loadingMore = false;
    error = null;
    forYouInsufficient = false;

    const { data, error: apiErr } = await (section === 'movie'
      ? api.GET('/api/v1/movies/for-you', { params: { query: { limit: 20 } } })
      : api.GET('/api/v1/tv/for-you', { params: { query: { limit: 20 } } }));

    if (reqId !== activeRequestId) return;
    loading = false;

    if (apiErr || !data) {
      error = `Failed to load personalized ${sectionTitle.toLowerCase()} recommendations.`;
    } else {
      forYouItems = data.items ?? [];
      forYouInsufficient = Boolean(data.insufficient_history);
      forYouMinRequired = data.min_required ?? 3;
      forYouCurrentCount = data.current_count ?? 0;
    }
  }

  function handleModeChange(newMode: 'library' | 'trending' | 'discover' | 'for-you') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    error = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'for-you') {
      if (forYouItems.length === 0 && !forYouInsufficient) fetchForYou();
    } else {
      fetchDiscoverOrTrending(true);
    }
    persistCurrentState();
  }

  function resetFilters() {
    selectedGenres = [];
    excludedGenres = [];
    selectedLanguages = [];
    excludedLanguages = [];
    yearFrom = MIN_YEAR;
    yearTo = MAX_YEAR;
    runtimeMin = 0;
    runtimeMax = 300;
    minTmdbRating = '';
    minTmdbVotes = '';
    minImdbRating = '';
    minImdbVotes = '';
    ratingSource = 'imdb';
    sortBy = 'popularity';
    sortDir = 'desc';
    hiddenStatuses = [];
    hideUnreleased = false;
    fetchDiscoverOrTrending(true);
  }

  onMount(() => {
    clearOtherSections(section);
    void api.GET('/api/v1/lists').then(({ data }) => {
      if (data) userLists = data;
    });
    const sp = $page.url.searchParams;
    const urlTab = sp.get('tab');
    if (urlTab === 'library' || urlTab === 'trending' || urlTab === 'discover' || urlTab === 'for-you') {
      mode = urlTab;
    }
    const urlStatus = sp.get('status');
    if (
      urlStatus === 'watching' ||
      urlStatus === 'completed' ||
      urlStatus === 'plan_to_watch' ||
      urlStatus === 'dropped'
    ) {
      libraryStatus = urlStatus;
    }

    const hasUrlFilters = [
      'genre', 'xgenre', 'lang', 'xlang', 'yfrom', 'yto', 'rmin', 'rmax',
      'src', 'minr', 'minv', 'sort', 'dir', 'unrel', 'hide'
    ].some((k) => sp.has(k));

    if (hasUrlFilters && (!urlTab || urlTab === 'discover')) {
      const splitCsv = (k: string) =>
        (sp.get(k) ?? '')
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean);
      selectedGenres = splitCsv('genre');
      excludedGenres = splitCsv('xgenre');
      selectedLanguages = splitCsv('lang');
      excludedLanguages = splitCsv('xlang');
      const yf = Number(sp.get('yfrom'));
      if (!Number.isNaN(yf) && yf >= MIN_YEAR) yearFrom = Math.min(MAX_YEAR, yf);
      const yt = Number(sp.get('yto'));
      if (!Number.isNaN(yt) && yt >= MIN_YEAR) yearTo = Math.min(MAX_YEAR, yt);
      const rmin = Number(sp.get('rmin'));
      if (sp.has('rmin') && !Number.isNaN(rmin)) runtimeMin = Math.max(0, rmin);
      const rmax = Number(sp.get('rmax'));
      if (sp.has('rmax') && !Number.isNaN(rmax)) runtimeMax = Math.min(300, rmax);
      ratingSource = sp.get('src') === 'tmdb' ? 'tmdb' : 'imdb';
      const minr = sp.get('minr') ?? '';
      const minv = sp.get('minv') ?? '';
      if (ratingSource === 'tmdb') {
        minTmdbRating = minr;
        minTmdbVotes = minv;
      } else {
        minImdbRating = minr;
        minImdbVotes = minv;
      }
      sortBy = sp.get('sort') || 'popularity';
      sortDir = sp.get('dir') === 'asc' ? 'asc' : 'desc';
      hideUnreleased = sp.get('unrel') === '1';
      hiddenStatuses = splitCsv('hide');
      fetchDiscoverOrTrending(true);
      return;
    }

    const saved = getDiscoverState(section);
    const canRestoreSaved =
      saved && saved.items && saved.items.length > 0 && (!urlTab || urlTab === saved.mode);
    if (canRestoreSaved) {
      mode = (saved.mode as any) || mode;
      selectedGenres = saved.selectedGenres || [];
      excludedGenres = saved.excludedGenres || [];
      selectedLanguages = saved.selectedLanguages || [];
      excludedLanguages = saved.excludedLanguages || [];
      yearFrom = Math.max(MIN_YEAR, saved.yearFrom ?? MIN_YEAR);
      yearTo = saved.yearTo ?? MAX_YEAR;
      runtimeMin = saved.runtimeMin ?? 0;
      runtimeMax = saved.runtimeMax ?? 300;
      minTmdbRating = saved.minRating != null ? String(saved.minRating) : '';
      minTmdbVotes = saved.minVotes != null ? String(saved.minVotes) : '';
      minImdbRating = saved.minImdbRating != null ? String(saved.minImdbRating) : '';
      minImdbVotes = saved.minImdbVotes != null ? String(saved.minImdbVotes) : '';
      if (saved.ratingSource) {
        ratingSource = saved.ratingSource;
      } else if (saved.minRating != null || saved.minVotes != null || saved.sortBy?.startsWith('tmdb_')) {
        ratingSource = 'tmdb';
      } else {
        ratingSource = 'imdb';
      }
      hiddenStatuses = saved.hiddenStatuses || [];
      hideUnreleased = Boolean(saved.hideUnreleased);
      sortBy = saved.sortBy || 'popularity';
      sortDir = saved.sortDir || 'desc';
      items = saved.items;
      nextCursor = saved.cursor;

      if (mode === 'library') {
        fetchLibrary(true);
      } else {
        appliedQueryParams = saved.appliedQueryParams ?? getActiveQueryParams();
        appliedFilterSignature = pendingFilterSignature;
        resolveMissingPosters(items, true);
      }
    } else if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'for-you') {
      fetchForYou();
    } else {
      fetchDiscoverOrTrending(true);
    }
  });
</script>

<svelte:head>
  <title>{sectionTitle} — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Section Header & Mode Navigation -->
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">{sectionTitle}</h1>
    </div>

    <!-- Mode Selector Tabs -->
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-4 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'discover'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Discover
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-4 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'trending'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Trending
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('for-you')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-4 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'for-you'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        For You
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-4 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'library'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        My Library
      </button>
    </div>
  </div>

  <!-- Compact Toolbar (Hide Statuses + Hide Unreleased) for Trending & Discover -->
  {#if mode === 'discover' || mode === 'trending'}
    <div class="glass-card p-3 flex flex-wrap items-center justify-between gap-3 text-xs">
      <div class="flex items-center gap-1.5 flex-wrap">
        <span class="text-slate-400 font-medium mr-0.5">Hide:</span>
        {#each STATUS_PILLS as st}
          {@const isHidden = hiddenStatuses.includes(st.id)}
          <button
            type="button"
            on:click={() => toggleHideStatus(st.id)}
            class="{isHidden
              ? 'inline-flex items-center gap-1 px-2 py-1 rounded-[8px] text-[11px] font-semibold bg-rose-500/20 text-rose-300 border border-rose-400/40'
              : 'meta-chip !text-[11px] !py-1'}"
          >
            {isHidden ? `✕ ${st.label}` : st.label}
          </button>
        {/each}
      </div>

      <ToggleSwitch
        bind:checked={hideUnreleased}
        label="Hide unreleased"
        on:change={handleToggleHideUnreleased}
      />
    </div>
  {/if}

  <!-- View Mode Content -->
  {#if mode === 'for-you'}
    {#if loading && forYouItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchForYou()}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if forYouInsufficient}
      <div class="glass-card p-10 text-center space-y-3">
        <p class="text-sm font-medium text-slate-200">
          Rate or complete at least {forYouMinRequired} {sectionTitle.toLowerCase()} to unlock personalized recommendations
          ({forYouCurrentCount}/{forYouMinRequired}).
        </p>
        <button
          type="button"
          on:click={() => handleModeChange('discover')}
          class="glass-control"
        >
          Browse Discover
        </button>
      </div>
    {:else if forYouItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No personalized {sectionTitle.toLowerCase()} recommendations found yet.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
        {#each forYouItems as item, idx (item.imdb_id || item.tmdb_id || idx)}
          <MediaCard
            mediaId={null}
            kind={section}
            title={item.title}
            releaseYear={item.release_year ?? null}
            releaseDate={item.release_date ?? null}
            isUnreleasedOverride={item.is_unreleased ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id}
            tconst={item.imdb_id ?? null}
            tmdbRating={item.tmdb_vote_average ?? null}
            imdbRating={item.imdb_rating ?? null}
            status={item.library_status ?? null}
            reason={item.reason}
          />
        {/each}
      </div>
    {/if}

  {:else if mode === 'library'}
    <LibraryGridView
      items={libraryItems}
      status={libraryStatus}
      sortBy={librarySortBy}
      sortDir={librarySortDir}
      {loading}
      {loadingMore}
      {error}
      {nextCursor}
      enableBulk={true}
      enableRandomPick={true}
      {userLists}
      emptyMessage="No {sectionTitle.toLowerCase()} found in this library category."
      emptyActionLabel="Discover {sectionTitle}"
      on:statusChange={(e) => {
        libraryStatus = e.detail;
        syncUrl();
        fetchLibrary(true);
      }}
      on:sortChange={(e) => {
        librarySortBy = e.detail.sortBy;
        librarySortDir = e.detail.sortDir;
        fetchLibrary(true);
      }}
      bind:unratedOnly={libraryUnrated}
      on:unratedChange={() => fetchLibrary(true)}
      on:bulkComplete={() => fetchLibrary(true)}
      on:retry={() => fetchLibrary(true)}
      on:loadMore={() => fetchLibrary(false)}
      on:emptyAction={() => handleModeChange('discover')}
    />
  {:else}
    <!-- Trending / Discover Modes -->
    {#if mode === 'discover'}
      <!-- Filter Panel for Discover Mode -->
      <FilterPanel
        activeCount={activeFiltersCount}
        chips={discoverChips}
        hasPendingChanges={isFilterDirty}
        on:removeChip={(e) => removeDiscoverChip(e.detail)}
        on:apply={() => fetchDiscoverOrTrending(true)}
        on:reset={resetFilters}
      >
        <div class="space-y-4">
          <!-- Tri-State Genre Pills -->
          <TriStateGenreFilter genres={availableGenres} bind:selectedGenres bind:excludedGenres />

          <!-- Language Filter (Include / Exclude) -->
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="bento-label">Original Language (Include / Exclude)</span>
              <span class="text-[10px] text-slate-400">Click to include (+), click again to exclude (−)</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              {#each LANGUAGES as lang (lang.code)}
                {@const isIncluded = selectedLanguages.includes(lang.code)}
                {@const isExcluded = excludedLanguages.includes(lang.code)}
                <button
                  type="button"
                  on:click={() => toggleLanguage(lang.code)}
                  class="{isIncluded
                    ? 'meta-chip bg-indigo-600/30 text-indigo-200 border-indigo-500/50 font-semibold shadow-sm'
                    : isExcluded
                      ? 'meta-chip bg-rose-600/30 text-rose-200 border-rose-500/50 font-semibold shadow-sm'
                      : 'meta-chip'}"
                  title={isIncluded ? 'Click to exclude' : isExcluded ? 'Click to clear' : 'Click to include'}
                >
                  {#if isIncluded}+ {lang.label}{:else if isExcluded}− {lang.label}{:else}{lang.label}{/if}
                </button>
              {/each}
            </div>
          </div>

          <!-- Dual Sliders: Year Span & Runtime -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2 pb-2">
            <RangeSlider
              label="Release Year"
              min={MIN_YEAR}
              max={MAX_YEAR}
              bind:valueMin={yearFrom}
              bind:valueMax={yearTo}
            />
            <RangeSlider
              label="Runtime (Minutes)"
              min={0}
              max={300}
              step={5}
              unit="min"
              bind:valueMin={runtimeMin}
              bind:valueMax={runtimeMax}
            />
          </div>

          <!-- Rating Source Filter Header & Toggle -->
          <RatingVotesPresetFilter
            {ratingSource}
            bind:minImdbRating
            bind:minImdbVotes
            bind:minTmdbRating
            bind:minTmdbVotes
            on:sourceChange={(e) => switchRatingSource(e.detail)}
          />

          <!-- Sort Controls -->
          <div class="pt-2">
            <label for="discover-sort" class="block text-[11px] font-medium text-slate-400 mb-1">
              Sort By &amp; Direction
            </label>
            <div class="flex items-center gap-2 max-w-md">
              <select
                id="discover-sort"
                bind:value={sortBy}
                class="glass-input flex-1"
              >
                <option value="popularity">Popularity</option>
                {#if ratingSource === 'imdb'}
                  <option value="imdb_wr">IMDb Weighted Rating</option>
                  <option value="imdb_rating">IMDb Rating</option>
                  <option value="imdb_votes">IMDb Vote Count</option>
                {:else}
                  <option value="tmdb_rating">TMDB Rating</option>
                  <option value="tmdb_votes">TMDB Vote Count</option>
                {/if}
                <option value="release_date">Release Date</option>
              </select>
              <select
                id="discover-sort-dir"
                bind:value={sortDir}
                aria-label="Sort direction"
                class="glass-input w-28"
              >
                <option value="desc">Desc ↓</option>
                <option value="asc">Asc ↑</option>
              </select>
            </div>
          </div>
        </div>
      </FilterPanel>
    {/if}

    <!-- Items Grid -->
    {#if loading && items.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchDiscoverOrTrending(true)}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if items.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No {sectionTitle.toLowerCase()} found.</p>
        <button
          type="button"
          on:click={resetFilters}
          class="mt-4 glass-control"
        >
          Reset Filters
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
        {#each items as item, idx (item.imdb_id || item.tmdb_id || idx)}
          <MediaCard
            mediaId={null}
            kind={section}
            title={item.title}
            releaseYear={item.release_year ?? null}
            releaseDate={item.release_date ?? null}
            isUnreleasedOverride={item.is_unreleased ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id}
            tconst={item.imdb_id ?? null}
            tmdbRating={item.tmdb_vote_average ?? null}
            imdbRating={item.imdb_rating ?? null}
            status={item.library_status ?? null}
            rank={mode === 'trending' ? idx + 1 : null}
          />
        {/each}
      </div>

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchDiscoverOrTrending(false)}
            disabled={loadingMore}
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : `Load More ${sectionTitle}`}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>
