<script lang="ts" generics="T extends string | number | boolean">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import SettingRow from './SettingRow.svelte';

  /** A setting with a few choices; picking one saves it and closes the menu. */
  export let icon: string;
  export let label: string;
  export let help = '';
  export let options: readonly { id: T; label: string; icon?: string }[];
  export let value: T;

  const dispatch = createEventDispatcher<{ change: T }>();

  function pick(id: T, close: () => void) {
    close();
    if (id !== value) dispatch('change', id);
  }
</script>

<SettingRow {icon} {label} value={options.find((o) => o.id === value)?.label ?? ''} let:close>
  {#if help}<p class="px-2.5 pb-1.5 text-xs text-slate-400">{help}</p>{/if}
  <div role="group" aria-label={label}>
    {#each options as option (option.id)}
      <button
        type="button"
        aria-pressed={option.id === value}
        class="menu-item border-transparent md:!text-sm {option.id ===
        value
          ? 'font-semibold text-white bg-accent-500/15'
          : 'text-slate-300 hover:bg-white/[0.06]'}"
        on:click={() => pick(option.id, close)}
      >
        {#if option.icon}<Icon name={option.icon} className="w-4 h-4 shrink-0" />{/if}
        <span class="flex-1">{option.label}</span>
        {#if option.id === value}<Icon name="check" className="w-4 h-4 text-accent-400" />{/if}
      </button>
    {/each}
  </div>
</SettingRow>
