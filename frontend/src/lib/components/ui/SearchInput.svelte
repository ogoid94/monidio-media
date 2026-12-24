<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /**
   * Search box that reports the text once the typing has stopped, or on Enter.
   * `value` is the search in use; the box follows it, e.g. when filters are cleared.
   */
  export let value = '';
  export let label: string;
  export let delay = 300;
  export let className = 'w-full lg:w-80';

  const dispatch = createEventDispatcher<{ search: string }>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let text = value;
  let sent = value;

  function follow(current: string) {
    if (current !== sent) text = sent = current;
  }
  $: follow(value);

  function submit() {
    clearTimeout(timer);
    sent = text.trim();
    dispatch('search', sent);
  }

  function handleInput() {
    clearTimeout(timer);
    timer = setTimeout(submit, delay);
  }

  onDestroy(() => clearTimeout(timer));
</script>

<form role="search" on:submit|preventDefault={submit} class="relative shrink-0 {className}">
  <span class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
    <Icon name="search" className="w-3.5 h-3.5" />
  </span>
  <input
    type="search"
    bind:value={text}
    on:input={handleInput}
    placeholder="{label}..."
    aria-label={label}
    maxlength="200"
    class="glass-input w-full !pl-9"
  />
</form>
