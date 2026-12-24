<script lang="ts">
  import { onDestroy } from 'svelte';
  import { resolvedTheme } from '$lib/stores/theme';
  import { Chart, type ChartBuilder } from './charts';

  export let build: ChartBuilder;
  /** What the chart shows, for screen readers. */
  export let label: string;

  let canvas: HTMLCanvasElement;
  let chart: Chart | null = null;

  function draw(builder: ChartBuilder, isLight: boolean) {
    chart?.destroy();
    chart = new Chart(canvas, builder(isLight));
  }

  $: if (canvas) draw(build, $resolvedTheme === 'light');

  onDestroy(() => chart?.destroy());
</script>

<canvas bind:this={canvas}>{label}</canvas>
