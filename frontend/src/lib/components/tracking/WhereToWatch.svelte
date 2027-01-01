<script lang="ts">
  import { api, type WatchProvidersResponse } from '$lib/api';
  import { regionName } from '$lib/utils/regions';
  import { tmdbImageUrl } from '$lib/utils/media';

  export let kind: 'movie' | 'tv';
  export let tmdbId: number;
  /** Set for anime, where the offers cover the whole show rather than one season. */
  export let wholeShow = false;

  let offers: WatchProvidersResponse | null = null;
  let failed = false;
  let latest = 0;

  $: void load(kind, tmdbId);

  async function load(k: 'movie' | 'tv', id: number) {
    const request = ++latest;
    offers = null;
    failed = false;
    try {
      const { data } = await api.GET('/api/v1/watch-providers/{kind}/{tmdb_id}', {
        params: { path: { kind: k, tmdb_id: id } }
      });
      if (request !== latest) return;
      offers = data ?? null;
      failed = !data;
    } catch {
      if (request === latest) failed = true;
    }
  }

  $: groups = offers
    ? [
        { label: 'Stream', items: offers.stream ?? [] },
        { label: 'Free', items: offers.free ?? [] },
        { label: 'Rent or buy', items: offers.rent_or_buy ?? [] }
      ].filter((g) => g.items.length > 0)
    : [];
</script>

<section class="glass-card flat-section p-5 sm:p-6" aria-labelledby="where-to-watch">
  <div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 mb-4">
    <div class="flex flex-wrap items-center gap-x-2.5 gap-y-1">
      <h2 id="where-to-watch" class="bento-label">Where to Watch</h2>
      {#if offers}
        <a
          href="/settings#watch-region"
          title="Change your country in Settings"
          class="text-xs text-slate-400 hover:text-white underline underline-offset-2 decoration-white/20"
        >
          {regionName(offers.region)}
        </a>
      {/if}
      {#if wholeShow}
        <span class="text-[11px] font-semibold text-slate-400" title="Services may not have every season">
          Whole show
        </span>
      {/if}
    </div>
    <a
      href="https://www.justwatch.com"
      target="_blank"
      rel="noopener noreferrer"
      class="text-[11px] text-slate-400 hover:text-white"
    >
      Data by JustWatch
    </a>
  </div>

  {#if failed}
    <p class="text-xs text-slate-400">Could not load streaming services right now.</p>
  {:else if !offers}
    <div class="h-9 w-48 max-w-full rounded-[6px] bg-white/[0.05] animate-pulse" aria-hidden="true"></div>
  {:else if groups.length === 0}
    <p class="text-xs text-slate-400">
      Not available to stream, rent or buy in {regionName(offers.region)} right now.
    </p>
  {:else}
    <div class="flex flex-wrap gap-x-8 gap-y-4">
      {#each groups as group (group.label)}
        <div class="min-w-0">
          <h3 class="text-xs text-slate-400 mb-2">{group.label}</h3>
          <ul class="flex flex-wrap gap-2">
            {#each group.items as item (item.id)}
              <li class="min-w-0 max-w-full">
                <svelte:element
                  this={offers.link ? 'a' : 'span'}
                  {...offers.link
                    ? { href: offers.link, target: '_blank', rel: 'noopener noreferrer', title: `${item.name}: see offers on TMDB` }
                    : {}}
                  class="glass-control max-w-full !pl-1.5"
                >
                  {#if item.logo_path}
                    <img
                      src={tmdbImageUrl(item.logo_path, 'w200')}
                      alt=""
                      loading="lazy"
                      class="w-6 h-6 rounded-[6px] object-cover shrink-0"
                    />
                  {/if}
                  <span class="truncate">{item.name}</span>
                </svelte:element>
              </li>
            {/each}
          </ul>
        </div>
      {/each}
    </div>
  {/if}
</section>
