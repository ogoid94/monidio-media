<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { canGoBack } from '$lib/stores/navigation';

  /** Where to go when the page was opened directly (no in-app history). */
  export let fallback: string;

  function handleClick(e: MouseEvent) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || !canGoBack()) return;
    e.preventDefault();
    history.back();
  }
</script>

<a href={fallback} on:click={handleClick} class="back-pill">
  <Icon name="chevron-left" className="w-4 h-4" />
  Back
</a>
