<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** One score in a `.score-row`: the logo of the site and the number. The votes are in the tooltip. */
  export let name: string;
  /** Logo in Icons.svelte; without one the name is shown. */
  export let icon: string | null = null;
  export let iconClass = 'w-6 h-6';
  /** Tells two scores of the same site apart. */
  export let note: string | null = null;
  export let text: string;
  export let votes: number | null | undefined = null;
  export let url: string | null | undefined = null;
</script>

<svelte:element
  this={url ? 'a' : 'span'}
  href={url || undefined}
  target={url ? '_blank' : undefined}
  rel={url ? 'noopener noreferrer' : undefined}
  class="score"
  title={votes ? `${name}, ${votes.toLocaleString()} votes` : name}
>
  {#if icon}
    <Icon name={icon} className="{iconClass} shrink-0" />
    <span class="sr-only">{name}</span>
  {:else}
    <span class="text-slate-400 font-medium">{name}</span>
  {/if}
  {#if note}
    <span class="text-slate-400 text-[11px] font-medium" aria-hidden="true">{note}</span>
  {/if}
  <span>{text}</span>
</svelte:element>
