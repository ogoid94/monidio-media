<script lang="ts">
  export let current: number = 0;
  export let total: number | null = null;
  export let status: string = 'watching';
  export let showText: boolean = true;
  export let compact: boolean = false;
  export let heightClass: string = 'h-1.5';

  $: percent = total && total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0;

  $: colorClass =
    status === 'completed' || percent === 100
      ? 'bg-emerald-400'
      : status === 'dropped'
        ? 'bg-slate-400'
        : 'bg-accent-400';
</script>

<div class="flex flex-col gap-1 w-full {compact ? 'text-[10px]' : 'text-xs'}">
  {#if showText}
    <div class="flex items-center justify-between text-slate-400 font-medium">
      <span class={compact ? 'sr-only' : ''}>Progress</span>
      <span class=" text-slate-200 whitespace-nowrap">
        {total !== null && total > 0 ? `${current} / ${total}` : current}{#if total !== null && total > 0}&nbsp;<span class="text-slate-500">({percent}%)</span>{/if}
      </span>
    </div>
  {/if}

  <div class="w-full bg-white/[0.08] border border-white/[0.05] rounded-full overflow-hidden {heightClass}">
    <div
      class="{colorClass} h-full rounded-full transition-all duration-300 ease-out"
      style="width: {total && total > 0 ? percent : current > 0 ? 100 : 0}%;"
    ></div>
  </div>
</div>
