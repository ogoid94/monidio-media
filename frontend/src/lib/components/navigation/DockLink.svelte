<script lang="ts">
  import type { NavItem } from './NavLinks';
  import Icon from './Icons.svelte';

  export let item: NavItem;
  export let active = false;
  export let collapsed = false;
  export let tone: 'default' | 'admin' = 'default';

  $: activeClass =
    tone === 'admin'
      ? 'bg-amber-500/15 border-amber-400/30 text-amber-100'
      : 'bg-indigo-500/15 border-indigo-400/30 text-white';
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
  class="group relative flex items-center gap-3 h-10 shrink-0 [@media(max-height:800px)]:h-8 [@media(max-height:640px)]:!h-7 rounded-[10px] border text-[13px] font-medium transition-colors duration-150 outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 {collapsed
    ? 'justify-center px-0'
    : 'px-3'} {active ? activeClass : idleClass}"
>
  {#if active}
    <span
      class="absolute -left-[7px] top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-r {tone === 'admin'
        ? 'bg-amber-400'
        : 'bg-indigo-400'}"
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
