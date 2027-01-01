<script lang="ts" module>
  /** One tile: a fact with a line of smaller facts that belong to it. */
  export type Fact = {
    label: string;
    value: string | number | null | undefined;
    sub?: string | null;
    tone?: string;
  };
</script>

<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import TrailerLink from './TrailerLink.svelte';

  /** The facts of a title as small tiles, then the links to its trailer and to Reddit. */
  export let title: string;
  export let facts: Fact[];
  export let trailerUrl: string | null | undefined = null;

  // Without a value the smaller facts take its place; a tile without anything is left out
  $: tiles = facts
    .map((f) => (f.value ? f : { ...f, value: f.sub, sub: null }))
    .filter((f) => f.value);
</script>

<section class="space-y-3" aria-label="Details">
  {#if tiles.length > 0}
    <dl class="fact-tiles">
      {#each tiles as fact (fact.label)}
        {@const short = String(fact.value).length <= 9}
        <div class="glass-inset p-3.5 md:p-4 min-w-0">
          <dt class="text-xs text-slate-400">{fact.label}</dt>
          <dd
            title={String(fact.value)}
            class="mt-1 break-words {short
              ? 'text-xl font-extrabold'
              : 'text-sm font-bold leading-snug line-clamp-3'} {fact.tone ?? 'text-slate-100'}"
          >
            {fact.value}
          </dd>
          {#if fact.sub}
            <dd class="mt-1 text-xs text-slate-400 line-clamp-2" title={fact.sub}>{fact.sub}</dd>
          {/if}
        </div>
      {/each}
    </dl>
  {/if}

  <div class="flex gap-2.5 max-md:[&>*]:flex-1">
    {#if trailerUrl}
      <TrailerLink url={trailerUrl} />
    {/if}
    <a
      href="https://www.google.com/search?q={encodeURIComponent(`${title} reddit`)}"
      target="_blank"
      rel="noopener noreferrer"
      title="Search Reddit discussions on Google"
      class="glass-control hover:!border-orange-400/50"
    >
      <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
      <span>Reddit</span>
    </a>
  </div>
</section>
