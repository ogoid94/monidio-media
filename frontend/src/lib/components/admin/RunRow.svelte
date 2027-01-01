<script lang="ts">
  /** One job, backup or data run in a line; its log, error and numbers open below it. */
  export let status: string;
  export let name: string;
  export let text = '';
  export let details = '';
  export let log: string | null | undefined = null;
  export let counts: Record<string, unknown> | null | undefined = null;

  let expanded = false;

  const DOTS: Record<string, string> = { done: 'bg-emerald-400', failed: 'bg-rose-400' };
  $: numbers = Object.entries(counts ?? {});
  $: canOpen = Boolean(log) || numbers.length > 0;
</script>

<div class="line-row !block">
  <div class="flex items-center gap-3">
    <span
      class="w-2 h-2 rounded-full shrink-0 {DOTS[status] ?? 'bg-amber-400 animate-pulse'}"
      role="img"
      aria-label={status}
    ></span>
    <div class="min-w-0 flex-1 md:flex md:gap-4">
      <p class="font-semibold text-white break-words md:w-52 md:shrink-0">{name}</p>
      <p class="text-slate-400 min-w-0 truncate {status === 'failed' ? '!text-rose-300' : ''}">{text}</p>
      <p class="text-slate-400 md:hidden">{details}</p>
    </div>
    <p class="hidden md:block text-slate-400 whitespace-nowrap">{details}</p>
    <div class="w-16 shrink-0 flex justify-end">
      {#if canOpen}
        <button
          type="button"
          aria-expanded={expanded}
          aria-label="{expanded ? 'Hide' : 'Show'} details of {name}"
          on:click={() => (expanded = !expanded)}
          class="glass-control !h-8 !px-3"
        >
          {expanded ? 'Hide' : 'Show'}
        </button>
      {/if}
    </div>
  </div>
  {#if expanded}
    <div class="mt-3 ml-5 space-y-2 text-xs">
      {#if log}
        <pre
          class="font-mono whitespace-pre-wrap break-words max-h-56 overflow-y-auto {status === 'failed'
            ? 'text-rose-300'
            : 'text-slate-300'}">{log}</pre>
      {/if}
      {#if numbers.length}
        <p class="font-mono text-slate-400 break-words">
          {numbers.map(([key, value]) => `${key}: ${value}`).join(' · ')}
        </p>
      {/if}
    </div>
  {/if}
</div>
