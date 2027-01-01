<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  /** The title of a season's page. With more than one season it opens a menu to change it. */
  export let title: string;
  /** Stands after the title, such as the part of an anime season. */
  export let suffix: string | null = null;
  /** `note` stands on the right, such as the number of watched episodes. */
  export let seasons: { season_number: number; name?: string; note?: string }[];
  export let current: number;
  export let hrefFor: (seasonNumber: number) => string;

  let open = false;

  // Specials (season 0) come last
  $: sorted = [...seasons].sort(
    (a, b) => (a.season_number || Infinity) - (b.season_number || Infinity)
  );
  $: canChange = seasons.some((s) => s.season_number !== current);

  const nameOf = (s: { season_number: number; name?: string }) =>
    s.name || (s.season_number === 0 ? 'Specials' : `Season ${s.season_number}`);
</script>

<div class="relative min-w-0 {open ? 'z-40' : ''}">
  <h1 class="text-xl sm:text-2xl md:text-3xl font-extrabold text-white tracking-tight">
    {#if canChange}
      <button
        type="button"
        on:click={() => (open = !open)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Change season"
        class="text-left touch-manipulation py-1 -my-1"
      >
        {title}{#if suffix}<span class="text-accent-300 font-semibold">{` · ${suffix}`}</span>{/if}
        <Icon
          name="chevron-down"
          className="inline w-5 h-5 md:w-6 md:h-6 transition-transform duration-200 {open ? 'rotate-180' : ''}"
        />
      </button>
    {:else}
      {title}{#if suffix}<span class="text-accent-300 font-semibold">{` · ${suffix}`}</span>{/if}
    {/if}
  </h1>

  {#if open}
    <Sheet
      title="Seasons"
      role="menu"
      width={240}
      className="md:max-h-80 md:overflow-y-auto"
      on:close={() => (open = false)}
    >
      {#each sorted as s (s.season_number)}
        {@const active = s.season_number === current}
        <a
          href={hrefFor(s.season_number)}
          role="menuitem"
          aria-current={active ? 'page' : undefined}
          on:click={() => (open = false)}
          class="menu-item {active
            ? 'bg-accent-500/15 border-accent-400/30 text-white font-semibold'
            : 'border-transparent text-slate-200 hover:bg-white/[0.06] hover:text-white'}"
        >
          <span class="min-w-0 truncate">{nameOf(s)}</span>
          {#if s.note}<span class="text-slate-400 font-normal shrink-0">{s.note}</span>{/if}
        </a>
      {/each}
    </Sheet>
  {/if}
</div>
