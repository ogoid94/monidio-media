<script lang="ts">
  /** One job, backup or data run, with its log or error folded to one line. */
  export let status: string;
  export let details = '';
  export let log: string | null | undefined = null;

  let expanded = false;

  const STYLES: Record<string, string> = {
    done: 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35',
    failed: 'bg-rose-500/15 text-rose-300 border-rose-400/35'
  };
  $: badge = STYLES[status] ?? 'bg-amber-500/15 text-amber-300 border-amber-400/35';
  $: logColor = status === 'failed' ? 'text-rose-300' : 'text-slate-400';
</script>

<div class="glass-inset p-3 text-xs space-y-2">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
    <div class="flex items-center gap-2 flex-wrap">
      <span class="font-bold uppercase px-1.5 py-0.5 squircle-sm text-[10px] border {badge}">
        {status}
      </span>
      <slot />
    </div>
    <div class="flex flex-wrap items-center gap-2 text-[11px] text-slate-400 font-mono sm:whitespace-nowrap">
      <span>{details}</span>
      {#if log}
        <button
          type="button"
          aria-expanded={expanded}
          on:click={() => (expanded = !expanded)}
          class="glass-control !h-7 !px-2 !text-[10px]"
        >
          {expanded ? 'Hide' : 'Show'} {status === 'failed' ? 'error' : 'log'}
        </button>
      {/if}
    </div>
  </div>
  {#if log && expanded}
    <pre
      class="p-2.5 rounded bg-black/40 border border-white/10 text-[11px] font-mono whitespace-pre-wrap break-words max-h-56 overflow-y-auto {logColor}">{log}</pre>
  {:else if log}
    <p class="text-[11px] font-mono truncate {logColor}">{log}</p>
  {/if}
</div>
