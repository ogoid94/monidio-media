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
      ? 'bg-emerald-500'
      : status === 'dropped'
      ? 'bg-rose-500'
      : status === 'paused'
      ? 'bg-amber-500'
      : 'bg-indigo-500';
</script>

<div class="flex flex-col gap-1 w-full {compact ? 'text-[10px]' : 'text-xs'}">
  {#if showText}
    <div class="flex items-center justify-between text-neutral-400 font-medium">
      <span>Progress</span>
      <span class="font-mono text-neutral-200">
        {current}{#if total !== null && total > 0} / {total} <span class="text-neutral-500">({percent}%)</span>{/if}
      </span>
    </div>
  {/if}

  <div class="w-full bg-neutral-800/80 rounded-full overflow-hidden {heightClass}">
    <div
      class="{colorClass} {heightClass} rounded-full transition-all duration-300 ease-out"
      style="width: {total && total > 0 ? percent : current > 0 ? 100 : 0}%;"
    ></div>
  </div>
</div>
