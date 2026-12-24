<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  type Fact = { label: string; value: string | number | null | undefined; tone?: string };
  type Group = { label: string; items: string[] };

  /** The three info cards of a title: facts, production, languages and links. */
  export let title: string;
  export let factsTitle: string;
  export let facts: Fact[];
  export let production: Group[];
  export let languages: string[] = [];
  export let trailerUrl: string | null | undefined = null;

  $: shownFacts = facts.filter((f) => f.value != null && f.value !== '');
  $: shownGroups = production.filter((g) => g.items.length > 0);
</script>

<div class="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
  <div class="glass-card p-6">
    <h2 class="bento-label mb-3.5">{factsTitle}</h2>
    <dl class="space-y-1.5">
      {#each shownFacts as fact (fact.label)}
        <div class="flex items-center justify-between gap-3 text-xs py-1">
          <dt class="text-slate-400">{fact.label}</dt>
          <dd class="font-semibold text-right {fact.tone ?? 'text-slate-200'}">{fact.value}</dd>
        </div>
      {/each}
    </dl>
    <slot name="facts-extra" />
  </div>

  <div class="glass-card p-6">
    <h2 class="bento-label mb-3.5">Production</h2>
    <div class="space-y-3 text-xs">
      {#each shownGroups as group (group.label)}
        <div>
          <span class="text-slate-400 block mb-1.5">{group.label}</span>
          <div class="flex flex-wrap gap-1.5">
            {#each group.items as item, i (i)}
              <span class="meta-chip">{item}</span>
            {/each}
          </div>
        </div>
      {:else}
        <p class="text-slate-500">No production details reported.</p>
      {/each}
    </div>
  </div>

  <div class="glass-card p-6">
    <h2 class="bento-label mb-3.5">Audio &amp; Languages</h2>
    <div class="flex flex-wrap gap-1.5">
      {#each languages as language, i (i)}
        <span class="meta-chip">{language}</span>
      {:else}
        <p class="text-xs text-slate-500">No language details reported.</p>
      {/each}
    </div>

    <div class="pt-4 mt-4 border-t border-white/[0.07]">
      <span class="bento-label block mb-2.5">Watch &amp; Discuss</span>
      <div class="flex flex-wrap items-center gap-2.5">
        {#if trailerUrl}
          <a
            href={trailerUrl}
            target="_blank"
            rel="noopener noreferrer"
            class="glass-control hover:!border-rose-400/50"
          >
            <Icon name="play" className="w-4 h-4 text-rose-400" />
            <span>Watch Trailer</span>
          </a>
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
    </div>
  </div>
</div>
