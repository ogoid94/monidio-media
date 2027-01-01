<script lang="ts">
  import { page } from '$app/stores';
  import { visibleKinds } from '$lib/stores/preferences';
  import { catalogNavItems, isPathActive } from './NavLinks';
  import Icon from './Icons.svelte';

  $: pathname = $page.url.pathname;

  /** The section you are on already brings you back to its top. */
  function openSection(e: MouseEvent, path: string) {
    if (path !== pathname || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
</script>

<!-- Main menu on computers: the sections. Their tabs are in the header, the user's own pages in the
  account menu (Header.svelte). Its width is --panel-width (app.css). -->
<aside
  class="side-panel hidden md:flex flex-col fixed inset-y-0 left-0 z-40 border-r border-slate-900/[0.08] dark:border-white/[0.06] bg-white dark:bg-[#120e0f] select-none"
>
  <a
    href="/"
    class="grid place-items-center h-16 shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-400/50"
    aria-label="Monidio Media home"
    title="Monidio Media"
  >
    <img src="/logo-mark.png?v=2" alt="" class="w-9 h-9 object-contain" />
  </a>

  <nav class="flex-1 min-h-0 px-2 py-2 space-y-1 overflow-y-auto no-scrollbar" aria-label="Primary navigation">
    {#each catalogNavItems($visibleKinds) as item (item.path)}
      {@const active = isPathActive(item.path, pathname)}
      <a
        href={item.path}
        on:click={(e) => openSection(e, item.path)}
        aria-label={item.label}
        aria-current={active ? 'page' : undefined}
        class="panel-link {active
          ? 'text-white bg-accent-500/15'
          : 'text-slate-300 hover:text-white hover:bg-white/[0.06]'}"
      >
        <Icon
          name={item.icon}
          className="w-5 h-5 shrink-0 {active ? 'text-accent-400' : 'text-slate-400'}"
        />
        {item.short ?? item.label}
      </a>
    {/each}
  </nav>
</aside>
