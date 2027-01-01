<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  /** One setting in a line: its name, and its value on the right. A click opens what changes it. */
  export let icon: string;
  export let label: string;
  export let value = '';
  /** Opens a window instead of a menu, for more than a few choices. */
  export let modal = false;
  export let danger = false;
  /** Width of a window; the default is that of Sheet. */
  export let className = '';
  export let open = false;
  /** Red dot before the value: something is wrong. */
  export let alert = false;
</script>

<div class="relative">
  <button
    type="button"
    class="line-row group w-full text-left outline-none focus-visible:ring-2 focus-visible:ring-accent-400/50"
    aria-haspopup="dialog"
    aria-expanded={open}
    on:click={() => (open = !open)}
  >
    <Icon name={icon} className="w-5 h-5 shrink-0 {danger ? 'text-rose-400' : 'text-slate-400'}" />
    <span class="font-semibold shrink-0 {danger ? 'text-rose-400' : 'text-white'}">{label}</span>
    <span class="ml-auto min-w-0 truncate text-slate-400 group-hover:text-slate-200">
      {#if alert}<span class="inline-block w-2 h-2 mr-1 rounded-full bg-rose-400"></span>{/if}
      {value}
    </span>
    <Icon name="chevron-right" className="w-4 h-4 shrink-0 text-slate-500" />
  </button>
  {#if open}
    <Sheet title={label} {modal} {className} width={288} align="right" on:close={() => (open = false)}>
      <slot close={() => (open = false)} />
    </Sheet>
  {/if}
</div>
