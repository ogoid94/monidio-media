<script lang="ts">
  import type { NavItem } from './NavLinks';
  import Icon from './Icons.svelte';

  export let item: NavItem;
  export let active = false;
  export let collapsed = false;
  export let tone: 'default' | 'admin' = 'default';

  $: activeClass =
    tone === 'admin'
      ? 'bg-gradient-to-br from-amber-500/20 to-orange-500/10 border-amber-400/35 text-amber-100'
      : 'bg-gradient-to-br from-indigo-500/25 to-purple-500/15 border-indigo-400/35 text-white';
  $: idleClass =
    tone === 'admin'
      ? 'border-transparent text-amber-300/80 hover:text-amber-200 hover:bg-amber-500/10'
      : 'border-transparent text-slate-400 hover:text-slate-100 hover:bg-white/[0.06]';
  $: iconClass = active
    ? tone === 'admin'
      ? 'text-amber-300'
      : 'text-indigo-300'
    : tone === 'admin'
      ? 'text-amber-400/80'
      : 'text-slate-400 group-hover:text-slate-200';
</script>

<a
  href={item.path}
  aria-label={collapsed ? item.label : undefined}
  aria-current={active ? 'page' : undefined}
  class="group relative flex items-center gap-3 h-10 rounded-[12px] border text-[13px] font-medium transition-all duration-150 outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 {collapsed
    ? 'justify-center px-0'
    : 'px-3'} {active ? activeClass : idleClass}"
>
  {#if active}
    <span
      class="absolute -left-[7px] top-1/2 -translate-y-1/2 w-1 h-5 rounded-r {tone === 'admin'
        ? 'bg-amber-400 shadow-[0_0_8px_#fbbf24]'
        : 'bg-indigo-400 shadow-[0_0_8px_#818cf8]'}"
      aria-hidden="true"
    ></span>
  {/if}

  <Icon name={item.icon} className="w-[18px] h-[18px] shrink-0 transition-colors {iconClass}" />

  {#if !collapsed}
    <span class="truncate">{item.label}</span>
    <slot name="trailing" />
  {:else}
    <!-- Floating tooltip (collapsed dock only) -->
    <span
      role="tooltip"
      class="glass-popover pointer-events-none absolute left-[calc(100%+12px)] top-1/2 -translate-y-1/2 whitespace-nowrap px-2.5 py-1.5 !rounded-[8px] text-xs font-semibold text-slate-100 opacity-0 -translate-x-1 transition-all duration-150 group-hover:opacity-100 group-hover:translate-x-0 group-focus-visible:opacity-100 group-focus-visible:translate-x-0 z-50"
    >
      {item.label}
    </span>
  {/if}
</a>
