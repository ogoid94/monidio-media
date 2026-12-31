<script lang="ts">
  import { afterUpdate, onMount } from 'svelte';
  import { page } from '$app/stores';
  import { visibleKinds } from '$lib/stores/preferences';
  import { TRACKING_NAV_ITEMS, catalogNavItems, isPathActive } from './NavLinks';
  import Icon from './Icons.svelte';

  const GAP = 22;
  const MORE_WIDTH = 70;

  let nav: HTMLElement;
  let ruler: HTMLElement;
  let moreEl: HTMLElement | null = null;
  let fitting = 4;
  let open = false;

  $: pathname = $page.url.pathname;
  $: items = [...catalogNavItems($visibleKinds), ...TRACKING_NAV_ITEMS];
  $: shown = items.slice(0, fitting);
  $: hidden = items.slice(fitting);
  $: moreActive = hidden.some((item) => isPathActive(item.path, pathname));
  $: if (pathname) open = false;

  /** As many links as fit in one row; the others go under "More". */
  function measure() {
    if (!nav || !ruler) return;
    const ends = [...ruler.children].map((el) => {
      const link = el as HTMLElement;
      return link.offsetLeft + link.offsetWidth;
    });
    const all = ends.length === 0 || ends[ends.length - 1] <= nav.clientWidth;
    const count = all
      ? ends.length
      : ends.filter((end) => end + GAP + MORE_WIDTH <= nav.clientWidth).length;
    if (count !== fitting) fitting = count;
  }

  onMount(() => {
    const observer = new ResizeObserver(measure);
    observer.observe(nav);
    observer.observe(ruler);
    return () => observer.disconnect();
  });
  afterUpdate(measure);

  const linkClass = (active: boolean) =>
    `inline-flex items-center gap-1 h-11 shrink-0 whitespace-nowrap text-[15px] font-semibold outline-none transition-colors focus-visible:ring-2 focus-visible:ring-accent-400/50 ${
      active
        ? 'text-white shadow-[inset_0_-3px_0_#f2415a]'
        : 'text-slate-300 hover:text-white'
    }`;
</script>

<svelte:window
  on:pointerdown={(e) => {
    if (open && moreEl && !moreEl.contains(e.target as Node)) open = false;
  }}
  on:keydown={(e) => {
    if (e.key === 'Escape') open = false;
  }}
/>

<nav
  bind:this={nav}
  class="hidden md:flex relative flex-1 min-w-0 items-center"
  style="gap: {GAP}px;"
  aria-label="Primary navigation"
>
  <!-- Every link, unseen, to know their widths -->
  <div class="absolute inset-0 overflow-hidden invisible pointer-events-none" aria-hidden="true">
    <div bind:this={ruler} class="absolute left-0 top-0 flex" style="gap: {GAP}px;">
      {#each items as item (item.path)}
        <span class={linkClass(false)}>{item.label}</span>
      {/each}
    </div>
  </div>

  {#each shown as item (item.path)}
    {@const active = isPathActive(item.path, pathname)}
    <a href={item.path} aria-current={active ? 'page' : undefined} class={linkClass(active)}>
      {item.label}
    </a>
  {/each}

  {#if hidden.length > 0}
    <div bind:this={moreEl} class="relative shrink-0">
      <button
        type="button"
        on:click={() => (open = !open)}
        aria-expanded={open}
        class={linkClass(moreActive)}
      >
        More
        <Icon
          name="chevron-down"
          className="w-4 h-4 transition-transform duration-150 {open ? 'rotate-180' : ''}"
        />
      </button>
      {#if open}
        <div class="glass-popover absolute right-0 top-full mt-2 w-52 p-1.5 z-50">
          {#each hidden as item (item.path)}
            {@const active = isPathActive(item.path, pathname)}
            <a
              href={item.path}
              aria-current={active ? 'page' : undefined}
              on:click={() => (open = false)}
              class="flex items-center gap-3 h-10 px-3 rounded-[4px] text-sm font-semibold transition-colors {active
                ? 'glass-control-active'
                : 'text-slate-200 hover:bg-white/[0.06]'}"
            >
              <Icon name={item.icon} className="w-[18px] h-[18px] shrink-0" />
              {item.label}
            </a>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</nav>
