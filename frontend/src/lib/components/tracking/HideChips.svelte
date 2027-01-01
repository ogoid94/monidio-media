<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { statusOptions, type MediaKind } from '$lib/utils/media';

  /** Chips that leave out titles with a status, or titles that are not released yet. */
  export let kind: MediaKind;
  export let hiddenStatuses: string[];
  export let hideUnreleased: boolean;
  export let showUnreleased: boolean;

  const dispatch = createEventDispatcher<{ change: void }>();

  $: chips = [
    ...statusOptions(kind).map((s) => ({ ...s, hidden: hiddenStatuses.includes(s.id) })),
    ...(showUnreleased ? [{ id: 'unreleased', label: 'Unreleased', hidden: hideUnreleased }] : [])
  ];

  function toggle(id: string) {
    if (id === 'unreleased') hideUnreleased = !hideUnreleased;
    else
      hiddenStatuses = hiddenStatuses.includes(id)
        ? hiddenStatuses.filter((s) => s !== id)
        : [...hiddenStatuses, id];
    dispatch('change');
  }
</script>

<div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="Hide titles by status">
  <span class="text-xs text-slate-400 font-medium mr-0.5">Hide:</span>
  {#each chips as chip (chip.id)}
    <button
      type="button"
      aria-pressed={chip.hidden}
      on:click={() => toggle(chip.id)}
      class="filter-chip {chip.hidden
        ? 'bg-rose-500/20 text-rose-300 border-rose-400/40 font-semibold'
        : ''}"
    >
      {chip.hidden ? '✕ ' : ''}{chip.label}
    </button>
  {/each}
</div>
