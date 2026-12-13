<script lang="ts">
  import type { ExternalRatingItem } from '$lib/api';

  export let ratings: ExternalRatingItem[] = [];

  type SourceMeta = {
    tag: string;
    badge: string;
    format: (v: number) => string;
  };

  const pct = (v: number) => `${Math.round(v)}%`;

  const SOURCE_META: Record<string, SourceMeta> = {
    rottentomatoes: {
      tag: 'RT',
      badge: 'text-rose-300 border-rose-400/35 bg-rose-500/15',
      format: pct
    },
    tomatoesaudience: {
      tag: 'RT Aud',
      badge: 'text-orange-300 border-orange-400/35 bg-orange-500/15',
      format: pct
    },
    metacritic: {
      tag: 'MC',
      badge: 'text-amber-300 border-amber-400/35 bg-amber-500/15',
      format: (v) => `${Math.round(v)} / 100`
    },
    metacriticuser: {
      tag: 'MC User',
      badge: 'text-amber-300 border-amber-400/35 bg-amber-500/15',
      format: (v) => `${v.toFixed(1)} / 10`
    },
    letterboxd: {
      tag: 'LB',
      badge: 'text-emerald-300 border-emerald-400/35 bg-emerald-500/15',
      format: (v) => `${v.toFixed(1)} / 5`
    },
    trakt: {
      tag: 'Trakt',
      badge: 'text-red-300 border-red-400/35 bg-red-500/15',
      format: pct
    },
    rogerebert: {
      tag: 'Ebert',
      badge: 'text-indigo-200 border-indigo-400/35 bg-indigo-500/15',
      format: (v) => `${v.toFixed(1)} / 4`
    }
  };

  const DEFAULT_META: SourceMeta = {
    tag: '',
    badge: 'text-indigo-200 border-indigo-400/35 bg-indigo-500/15',
    format: (v) => String(v)
  };
</script>

{#if ratings && ratings.length > 0}
  {#each ratings as item (item.source)}
    {@const meta = SOURCE_META[item.source] ?? DEFAULT_META}
    {@const linkProps = item.url
      ? { href: item.url, target: '_blank', rel: 'noopener noreferrer' }
      : {}}
    <svelte:element
      this={item.url ? 'a' : 'span'}
      {...linkProps}
      class="glass-control {item.url ? 'hover:!border-white/30' : ''}"
      title={item.label}
    >
      <span class="px-1.5 py-0.5 rounded text-[10px] font-bold uppercase tracking-wide border {meta.badge}">
        {meta.tag || item.source}
      </span>
      <span class="font-mono font-bold text-white">{meta.format(item.value)}</span>
      {#if item.votes != null}
        <span class="font-mono text-slate-400 text-[11px]">({item.votes.toLocaleString()})</span>
      {/if}
    </svelte:element>
  {/each}
{/if}
