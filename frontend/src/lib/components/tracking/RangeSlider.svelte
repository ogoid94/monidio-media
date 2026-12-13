<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let min: number = 1970;
  export let max: number = 2027;
  export let step: number = 1;
  export let valueMin: number = min;
  export let valueMax: number = max;
  export let label: string = '';
  export let unit: string = '';
  export let formatValue: ((val: number) => string) | null = null;

  const dispatch = createEventDispatcher<{
    change: { min: number; max: number };
  }>();

  let activeThumb: 'min' | 'max' | null = null;

  $: leftPercent = Math.min(100, Math.max(0, ((valueMin - min) / (max - min)) * 100));
  $: rightPercent = Math.min(100, Math.max(0, ((max - valueMax) / (max - min)) * 100));

  $: minThumbZ = activeThumb === 'min' || valueMin > min + (max - min) * 0.9 ? 'z-30' : 'z-20';
  $: maxThumbZ = activeThumb === 'max' || valueMax < min + (max - min) * 0.1 ? 'z-30' : 'z-20';

  function handleMinInput(e: Event) {
    const input = e.target as HTMLInputElement;
    const val = Number(input.value);
    if (val > valueMax) {
      valueMin = valueMax;
      input.value = String(valueMax);
    } else {
      valueMin = val;
    }
    dispatch('change', { min: valueMin, max: valueMax });
  }

  function handleMaxInput(e: Event) {
    const input = e.target as HTMLInputElement;
    const val = Number(input.value);
    if (val < valueMin) {
      valueMax = valueMin;
      input.value = String(valueMin);
    } else {
      valueMax = val;
    }
    dispatch('change', { min: valueMin, max: valueMax });
  }

  function formatDisplay(val: number): string {
    if (formatValue) return formatValue(val);
    return unit ? `${val} ${unit}` : `${val}`;
  }
</script>

<div class="flex flex-col gap-1.5 w-full select-none text-xs">
  <div class="flex items-center justify-between text-slate-400">
    {#if label}
      <span class="font-medium text-slate-300">{label}</span>
    {/if}
    <span class="font-mono text-indigo-300 font-semibold">
      {formatDisplay(valueMin)} – {formatDisplay(valueMax)}
    </span>
  </div>

  <div class="relative w-full h-7 sm:h-6 flex items-center touch-none">
    <!-- Inactive background track -->
    <div class="absolute w-full h-1.5 rounded-full bg-white/[0.08] border border-white/[0.05] pointer-events-none"></div>

    <!-- Active highlighted track between thumbs -->
    <div
      class="absolute h-1.5 bg-gradient-to-r from-indigo-500 to-purple-500 rounded-full pointer-events-none shadow-[0_0_10px_rgba(99,102,241,0.35)]"
      style="left: {leftPercent}%; right: {rightPercent}%;"
    ></div>

    <!-- Left thumb input -->
    <input
      type="range"
      {min}
      {max}
      {step}
      bind:value={valueMin}
      aria-label="{label || 'Range'} minimum"
      on:pointerdown={() => (activeThumb = 'min')}
      on:input={handleMinInput}
      class="absolute w-full h-1.5 bg-transparent appearance-none pointer-events-none cursor-pointer {minThumbZ}
        [&::-webkit-slider-thumb]:pointer-events-auto
        [&::-webkit-slider-thumb]:appearance-none
        [&::-webkit-slider-thumb]:w-5
        [&::-webkit-slider-thumb]:h-5
        sm:[&::-webkit-slider-thumb]:w-4
        sm:[&::-webkit-slider-thumb]:h-4
        [&::-webkit-slider-thumb]:rounded-full
        [&::-webkit-slider-thumb]:bg-white
        [&::-webkit-slider-thumb]:border-2
        [&::-webkit-slider-thumb]:border-indigo-500
        [&::-webkit-slider-thumb]:shadow-md
        [&::-webkit-slider-thumb]:transition-transform
        [&::-webkit-slider-thumb]:hover:scale-110
        [&::-moz-range-thumb]:pointer-events-auto
        [&::-moz-range-thumb]:w-5
        [&::-moz-range-thumb]:h-5
        sm:[&::-moz-range-thumb]:w-4
        sm:[&::-moz-range-thumb]:h-4
        [&::-moz-range-thumb]:rounded-full
        [&::-moz-range-thumb]:bg-white
        [&::-moz-range-thumb]:border-2
        [&::-moz-range-thumb]:border-indigo-500
        [&::-moz-range-thumb]:shadow-md"
    />

    <!-- Right thumb input -->
    <input
      type="range"
      {min}
      {max}
      {step}
      bind:value={valueMax}
      aria-label="{label || 'Range'} maximum"
      on:pointerdown={() => (activeThumb = 'max')}
      on:input={handleMaxInput}
      class="absolute w-full h-1.5 bg-transparent appearance-none pointer-events-none cursor-pointer {maxThumbZ}
        [&::-webkit-slider-thumb]:pointer-events-auto
        [&::-webkit-slider-thumb]:appearance-none
        [&::-webkit-slider-thumb]:w-5
        [&::-webkit-slider-thumb]:h-5
        sm:[&::-webkit-slider-thumb]:w-4
        sm:[&::-webkit-slider-thumb]:h-4
        [&::-webkit-slider-thumb]:rounded-full
        [&::-webkit-slider-thumb]:bg-white
        [&::-webkit-slider-thumb]:border-2
        [&::-webkit-slider-thumb]:border-indigo-500
        [&::-webkit-slider-thumb]:shadow-md
        [&::-webkit-slider-thumb]:transition-transform
        [&::-webkit-slider-thumb]:hover:scale-110
        [&::-moz-range-thumb]:pointer-events-auto
        [&::-moz-range-thumb]:w-5
        [&::-moz-range-thumb]:h-5
        sm:[&::-moz-range-thumb]:w-4
        sm:[&::-moz-range-thumb]:h-4
        [&::-moz-range-thumb]:rounded-full
        [&::-moz-range-thumb]:bg-white
        [&::-moz-range-thumb]:border-2
        [&::-moz-range-thumb]:border-indigo-500
        [&::-moz-range-thumb]:shadow-md"
    />
  </div>
</div>
