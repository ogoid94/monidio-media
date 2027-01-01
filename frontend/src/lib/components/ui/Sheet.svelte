<script lang="ts">
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { get } from 'svelte/store';
  import { fade } from 'svelte/transition';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { computePopoverOffset, reveal } from '$lib/utils/media';
  import { closeOnBack, isPhone, lockScroll, overlayLinks, portal } from '$lib/utils/overlay';
  import { slideDown, slideUp, swipeDown } from '$lib/utils/swipe';

  /** A menu or window. On phones it slides up from the bottom; on computers it is a popover at its
   * button (put both in one `relative` element) or, with `modal`, a window in the middle.
   * Render it inside `{#if open}` and set `open` to false on `close`. */
  export let title: string;
  export let role: 'dialog' | 'menu' | 'listbox' = 'dialog';
  export let modal = false;
  /** Width of the popover in px. */
  export let width = 208;
  export let align: 'left' | 'right' = 'left';
  /** Only for phones: leave out the title row, when the content brings its own. */
  export let bare = false;
  /** Only for phones: the height that all long menus share, however much is in them. */
  export let tall = false;
  export let className = '';

  const dispatch = createEventDispatcher<{ close: void }>();
  const close = () => dispatch('close');

  // Decided when it opens, so that turning the phone does not change it halfway
  const asSheet = get(isPhone);
  const covers = asSheet || modal;
  const calm =
    typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;
  const duration = calm ? 0 : asSheet ? 280 : 200;

  let panel: HTMLElement;
  let backdrop: HTMLElement;
  let left = 0;
  let release = () => {};
  const opener = typeof document !== 'undefined' ? (document.activeElement as HTMLElement) : null;

  const place = () => {
    if (!covers && align === 'left') left = computePopoverOffset(panel.parentElement, width);
  };

  onMount(() => {
    if (!covers) {
      place();
      reveal(panel);
      return;
    }
    const unlock = lockScroll();
    const forget = closeOnBack(close);
    release = () => {
      release = () => {};
      unlock();
      forget();
    };
    panel.focus({ preventScroll: true });
  });

  onDestroy(() => leave());

  /** Runs as soon as it starts to slide away, not after. */
  function leave() {
    release();
    if (panel?.contains(document.activeElement)) opener?.focus({ preventScroll: true });
  }

  function onPointerDown(e: PointerEvent) {
    if (!covers && !panel.parentElement?.contains(e.target as Node)) close();
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') close();
  }
</script>

<svelte:window on:pointerdown={onPointerDown} on:keydown={onKeydown} on:resize={place} />

{#if covers}
  <div
    use:portal
    use:overlayLinks
    class="fixed inset-0 z-[60] flex justify-center {asSheet ? 'items-end' : 'items-center p-4'}"
  >
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div
      bind:this={backdrop}
      transition:fade|global={{ duration }}
      on:click={close}
      class="absolute inset-0 bg-black/60"
    ></div>
    {#if asSheet}
      <div
        bind:this={panel}
        use:swipeDown={{ close, backdrop }}
        in:slideUp|global={{ duration }}
        out:slideDown|global={{ duration }}
        on:outrostart={leave}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabindex="-1"
        class="sheet {tall ? 'sheet-tall' : ''} glass-popover relative w-full max-w-xl outline-none {className}"
      >
        <div class="mx-auto w-10 h-1 rounded-full bg-slate-500/60" aria-hidden="true"></div>
        {#if !bare}
          <div class="flex items-center justify-between gap-3">
            <slot name="header">
              <p class="text-base font-bold text-white truncate">{title}</p>
            </slot>
            <button
              type="button"
              on:click={close}
              class="glass-control !w-9 !px-0 shrink-0"
              aria-label="Close"
            >
              <Icon name="x" className="w-4 h-4" />
            </button>
          </div>
        {/if}
        <div role={role === 'dialog' ? undefined : role} aria-label={role === 'dialog' ? undefined : title}>
          <slot />
        </div>
      </div>
    {:else}
      <div
        bind:this={panel}
        transition:fade|global={{ duration: duration / 2 }}
        on:outrostart={leave}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabindex="-1"
        class="glass-popover relative w-full max-w-lg p-5 space-y-4 max-h-[80vh] overflow-y-auto outline-none {className}"
      >
        {#if !bare}
          <div class="flex items-center justify-between gap-3">
            <slot name="header">
              <p class="text-base font-bold text-white truncate">{title}</p>
            </slot>
            <button
              type="button"
              on:click={close}
              class="glass-control !h-8 !w-8 !px-0 shrink-0"
              aria-label="Close"
            >
              <Icon name="x" className="w-4 h-4" />
            </button>
          </div>
        {/if}
        <slot />
      </div>
    {/if}
  </div>
{:else}
  <div
    bind:this={panel}
    {role}
    aria-label={title}
    tabindex="-1"
    class="glass-popover absolute top-full mt-2 p-1.5 z-50 space-y-1 outline-none {className}"
    style="width: {width}px; {align === 'right' ? 'right: 0' : `left: ${left}px`};"
  >
    {#if !bare}<div class="px-2.5 py-1 bento-label !text-[10px]">{title}</div>{/if}
    <slot />
  </div>
{/if}
