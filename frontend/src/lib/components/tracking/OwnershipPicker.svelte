<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import { runAction } from '$lib/utils/action';
  import { type Ownership } from '$lib/utils/media';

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

  const dispatch = createEventDispatcher<{ change: void }>();
  let open = false;
  let saving = false;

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

<div class="relative inline-block text-left {open ? 'z-40' : ''}">
  <button
    type="button"
    disabled={saving}
    on:click={() => (open = !open)}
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
    <Sheet title="Owned" role="listbox" width={160} on:close={() => (open = false)}>
      {#each options as option (option.id)}
        {@const isCurrent = ownership === option.id}
        <button
          type="button"
          role="option"
          aria-selected={isCurrent}
          on:click={() => save(option.id)}
          class="menu-item {isCurrent
            ? 'bg-accent-500/20 border-accent-400/30 text-white font-semibold'
            : 'border-transparent text-slate-300 hover:bg-white/[0.06] hover:text-white'}"
        >
          <span>{option.label}</span>
          {#if isCurrent}
            <Icon name="check" className="w-3.5 h-3.5 text-accent-300" />
          {/if}
        </button>
      {/each}
    </Sheet>
  {/if}
</div>
