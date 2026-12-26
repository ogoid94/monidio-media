<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Explains a list in random order and offers a new one. */
  export let text: string;
  export let loading = false;

  const dispatch = createEventDispatcher<{ shuffle: void }>();
</script>

<div class="flex items-center justify-between gap-3">
  <p class="text-xs text-slate-400">{text}</p>
  <button
    type="button"
    disabled={loading}
    on:click={() => dispatch('shuffle')}
    class="glass-control shrink-0"
  >
    <Icon name="shuffle" className="w-4 h-4" />
    Shuffle
  </button>
</div>
