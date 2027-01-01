<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** The summary of a title: three lines until it is opened with a click. */
  export let text: string;
  /** Blurred until the first click, which also opens it. */
  export let spoiler = false;

  let open = false;
  let revealed = false;
  let clientHeight = 0;
  let paragraph: HTMLParagraphElement;
  let long = false;

  $: text, (open = revealed = false);
  $: hidden = spoiler && !revealed;
  // Measured while it is closed: an open text never overflows
  $: if (paragraph && clientHeight && !open) {
    long = paragraph.scrollHeight > paragraph.clientHeight + 1;
  }
  $: clickable = long || hidden;

  function toggle() {
    if (getSelection()?.toString()) return; // the user is copying text
    if (hidden) {
      revealed = true;
      open = true;
    } else {
      open = !open;
    }
  }
</script>

<svelte:element
  this={clickable ? 'button' : 'div'}
  type={clickable ? 'button' : undefined}
  role={clickable ? 'button' : undefined}
  aria-expanded={clickable ? open : undefined}
  on:click={clickable ? toggle : undefined}
  class="block w-full max-w-4xl pt-1 text-left select-text group"
>
  <p
    bind:this={paragraph}
    bind:clientHeight
    class="text-sm text-slate-300 leading-relaxed whitespace-pre-line {open ? '' : 'line-clamp-3'} {hidden
      ? 'blur-sm select-none'
      : ''}"
  >
    {text}
  </p>
  {#if clickable}
    <span class="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-accent-300">
      {hidden ? 'Show spoiler' : open ? 'Less' : 'More'}
      <Icon name="chevron-down" className="w-3.5 h-3.5 transition-transform {open ? 'rotate-180' : ''}" />
    </span>
  {/if}
</svelte:element>
