<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { runAction } from '$lib/utils/action';
  import type { Ownership } from '$lib/utils/media';

  /** Whether the user has a book, board game or video game, or wants to get it (S-18). */
  export let mediaId: string;
  export let ownership: Ownership = 'none';

  const LABELS: Record<Ownership, string> = {
    none: 'Owned: No',
    owned: 'Owned: Yes',
    wishlist: 'On Wishlist'
  };

  const dispatch = createEventDispatcher<{ change: void }>();
  let saving = false;

  async function save(e: Event) {
    const select = e.currentTarget as HTMLSelectElement;
    saving = true;
    const saved = await runAction(
      api.PUT('/api/v1/library', {
        body: { media_id: mediaId, ownership: select.value as Ownership }
      }),
      'Could not save'
    );
    saving = false;
    if (saved) dispatch('change');
    else select.value = ownership;
  }
</script>

<!-- The select is invisible above the button: phones need its text at 16 px, or they zoom in. -->
<label
  class="glass-control relative focus-within:!border-indigo-400/60 {ownership === 'none'
    ? ''
    : 'glass-control-active'}"
>
  <span aria-hidden="true">{LABELS[ownership]}</span>
  <Icon name="chevron-down" className="w-3.5 h-3.5 text-slate-400" />
  <select
    aria-label="Owned"
    value={ownership}
    disabled={saving}
    on:change={save}
    class="picker absolute inset-0 w-full h-full opacity-0 cursor-pointer"
  >
    <option value="none">No</option>
    <option value="owned">Yes</option>
    <option value="wishlist">Wishlist</option>
  </select>
</label>

<style>
  .picker {
    color-scheme: dark;
  }
  .picker option {
    background-color: #0b0e18;
    color: #f3f5f8;
  }
  :global(html.light) .picker {
    color-scheme: light;
  }
  :global(html.light) .picker option {
    background-color: #ffffff;
    color: #0f172a;
  }
</style>
