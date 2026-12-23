<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';

  /** A destructive button that asks for a second click before it acts. */
  export let label: string;
  export let confirmLabel: string;
  export let busy = false;
  export let title: string | undefined = undefined;
  export let className = 'glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15';

  const dispatch = createEventDispatcher<{ confirm: void }>();
  let armed = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function disarm() {
    clearTimeout(timer);
    armed = false;
  }

  function handleClick() {
    if (armed) {
      disarm();
      dispatch('confirm');
      return;
    }
    armed = true;
    timer = setTimeout(disarm, 4000);
  }

  onDestroy(() => clearTimeout(timer));
</script>

<button
  type="button"
  disabled={busy}
  on:click={handleClick}
  on:blur={disarm}
  {title}
  class="{className} {armed ? '!bg-rose-600 !border-rose-500 !text-white font-semibold' : ''}"
>
  <span aria-live="polite">{busy ? '...' : armed ? confirmLabel : label}</span>
</button>
