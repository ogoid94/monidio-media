<script lang="ts" generics="T extends string | number">
  import { createEventDispatcher, tick } from 'svelte';
  import { edgeFade } from '$lib/utils/edgeFade';
  import Icon from '$lib/components/navigation/Icons.svelte';

  type Tab = {
    id: T;
    label: string;
    count?: number;
    icon?: string;
    /** Show only the icon; the label is read by screen readers. */
    iconOnly?: boolean;
  };

  export let tabs: readonly Tab[];
  export let value: T;
  /** Describes the group to screen readers. */
  export let label: string;
  export let className = '';

  const dispatch = createEventDispatcher<{ change: T }>();
  let strip: HTMLDivElement | undefined;

  /** On phones the strip can scroll: keep the selected tab visible. */
  async function revealActive(..._deps: unknown[]) {
    await tick();
    const active = strip?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (strip && active) {
      strip.scrollLeft = active.offsetLeft - (strip.clientWidth - active.offsetWidth) / 2;
    }
  }
  $: void revealActive(value, tabs);

  function select(id: T) {
    if (id === value) return;
    value = id;
    dispatch('change', id);
  }
</script>

<div
  bind:this={strip}
  use:edgeFade
  role="group"
  aria-label={label}
  class="glass-inset relative p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto overscroll-x-contain no-scrollbar max-w-full {className}"
>
  {#each tabs as tab (tab.id)}
    <button
      type="button"
      aria-pressed={value === tab.id}
      aria-label={tab.iconOnly ? tab.label : undefined}
      title={tab.iconOnly ? tab.label : undefined}
      on:click={() => select(tab.id)}
      class="segment {tab.iconOnly ? 'w-9 sm:w-8 !px-0' : ''} {value === tab.id
        ? 'glass-control-active'
        : 'text-slate-400 hover:text-white'}"
    >
      {#if tab.icon}
        <Icon name={tab.icon} className="w-4 h-4" />
      {/if}
      {#if !tab.iconOnly}
        {tab.label}
        {#if tab.count != null}
          <span class="text-[11px] opacity-90">{tab.count}</span>
        {/if}
      {/if}
    </button>
  {/each}
</div>
