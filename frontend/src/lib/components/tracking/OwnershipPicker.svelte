<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { runAction } from '$lib/utils/action';
  import { computePopoverOffset, reveal, type Ownership } from '$lib/utils/media';

  /** Whether the user has a book, board game or video game, or wants to get it (S-18). */
  export let mediaId: string;
  export let ownership: Ownership = 'none';

  const BUTTON: Record<Ownership, string> = {
    none: 'Owned?',
    owned: 'Owned',
    wishlist: 'On Wishlist'
  };
  const OPTIONS: { id: Ownership; label: string }[] = [
    { id: 'owned', label: 'Yes' },
    { id: 'wishlist', label: 'Wishlist' },
    { id: 'none', label: 'No' }
  ];
  // Nothing is preselected: "No" is only there to take an answer back
  $: options = OPTIONS.filter((o) => o.id !== 'none' || ownership !== 'none');
  const MENU_WIDTH = 160;

  const dispatch = createEventDispatcher<{ change: void }>();
  let open = false;
  let saving = false;
  let containerEl: HTMLElement;
  let buttonEl: HTMLButtonElement;
  let menuLeft = 0;

  function place() {
    if (open) menuLeft = computePopoverOffset(containerEl, MENU_WIDTH);
  }

  function toggle() {
    open = !open;
    place();
  }

  function onWindowClick(e: MouseEvent) {
    if (open && !containerEl.contains(e.target as Node)) open = false;
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      open = false;
      buttonEl.focus();
    }
  }

  async function save(next: Ownership) {
    open = false;
    if (next === ownership) return;
    saving = true;
    const saved = await runAction(
      api.PUT('/api/v1/library', { body: { media_id: mediaId, ownership: next } }),
      'Could not save'
    );
    saving = false;
    if (saved) {
      ownership = next;
      dispatch('change');
    }
  }
</script>

<svelte:window on:click={onWindowClick} on:keydown={onKeydown} on:resize={place} />

<div bind:this={containerEl} class="relative inline-block text-left {open ? 'z-40' : ''}">
  <button
    bind:this={buttonEl}
    type="button"
    disabled={saving}
    on:click={toggle}
    class="glass-control {ownership === 'none' ? '' : 'glass-control-active'} {saving
      ? 'cursor-wait'
      : 'cursor-pointer'}"
    aria-haspopup="listbox"
    aria-expanded={open}
  >
    <span>{BUTTON[ownership]}</span>
    <Icon
      name="chevron-down"
      className="w-3.5 h-3.5 text-slate-400 transition-transform duration-200 {open
        ? 'rotate-180'
        : ''}"
    />
  </button>

  {#if open}
    <div
      use:reveal
      class="glass-popover absolute top-full mt-2 p-1.5 z-50 space-y-1"
      style="left: {menuLeft}px; width: {MENU_WIDTH}px;"
      role="listbox"
      aria-label="Owned"
    >
      <div class="px-2.5 py-1 bento-label !text-[10px]">Owned</div>
      {#each options as option (option.id)}
        {@const isCurrent = ownership === option.id}
        <button
          type="button"
          role="option"
          aria-selected={isCurrent}
          on:click={() => save(option.id)}
          class="w-full text-left px-2.5 py-2 rounded-[9px] text-xs flex items-center justify-between border transition-colors {isCurrent
            ? 'bg-indigo-500/20 border-indigo-400/30 text-white font-semibold'
            : 'border-transparent text-slate-300 hover:bg-white/[0.06] hover:text-white'}"
        >
          <span>{option.label}</span>
          {#if isCurrent}
            <Icon name="check" className="w-3.5 h-3.5 text-indigo-300" />
          {/if}
        </button>
      {/each}
    </div>
  {/if}
</div>
