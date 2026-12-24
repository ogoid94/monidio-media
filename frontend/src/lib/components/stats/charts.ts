import {
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  Chart,
  DoughnutController,
  Legend,
  LinearScale,
  Tooltip,
  type ChartConfiguration
} from 'chart.js';

// Only what the Stats page draws, to keep the download small
Chart.register(
  ArcElement,
  BarController,
  BarElement,
  CategoryScale,
  DoughnutController,
  Legend,
  LinearScale,
  Tooltip
);

export { Chart };

const COLORS = {
  movie: 'rgba(52, 211, 153, 0.85)',
  tv: 'rgba(129, 140, 248, 0.85)',
  anime: 'rgba(56, 189, 248, 0.85)'
};
const SECTIONS = [
  { id: 'movie', label: 'Movies' },
  { id: 'tv', label: 'TV Shows' },
  { id: 'anime', label: 'Anime' }
] as const;

type Section = (typeof SECTIONS)[number]['id'];

/** Draws a chart in the colours of the current theme. */
export type ChartBuilder = (isLight: boolean) => ChartConfiguration;

const FONT = { size: 11 };
const palette = (isLight: boolean) => ({
  grid: isLight ? 'rgba(15, 23, 42, 0.08)' : 'rgba(255, 255, 255, 0.06)',
  tick: isLight ? '#475569' : '#94a3b8',
  text: isLight ? '#1e293b' : '#e2e8f0',
  border: isLight ? '#ffffff' : 'rgba(11, 14, 24, 0.9)'
});

/** Bars split into movies, TV and anime. */
export function sectionBars(
  labels: string[],
  value: (index: number, section: Section) => number,
  { unit = '', wholeSteps = false } = {}
): ChartBuilder {
  return (isLight) => {
    const color = palette(isLight);
    const ticks = { color: color.tick, font: FONT };
    return {
      type: 'bar',
      data: {
        labels,
        datasets: SECTIONS.map(({ id, label }) => ({
          label: label + unit,
          data: labels.map((_, i) => value(i, id)),
          backgroundColor: COLORS[id],
          borderRadius: 4
        }))
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { stacked: true, ticks, grid: { display: false } },
          y: {
            stacked: true,
            beginAtZero: true,
            ticks: wholeSteps ? { ...ticks, precision: 0 } : ticks,
            grid: { color: color.grid }
          }
        },
        plugins: { legend: { labels: { color: color.text, font: FONT } } }
      }
    };
  };
}

/** Hours per period, split into movies, TV and anime. */
export function watchTimeBars(
  periods: { movie_minutes: number; tv_minutes: number; anime_minutes: number }[],
  labels: string[]
): ChartBuilder {
  return sectionBars(labels, (i, id) => +(periods[i][`${id}_minutes`] / 60).toFixed(1), {
    unit: ' (h)'
  });
}

export function sectionDoughnut(hours: (section: Section) => number): ChartBuilder {
  return (isLight) => {
    const color = palette(isLight);
    return {
      type: 'doughnut',
      data: {
        labels: SECTIONS.map((s) => s.label),
        datasets: [
          {
            data: SECTIONS.map((s) => hours(s.id)),
            backgroundColor: SECTIONS.map((s) => COLORS[s.id]),
            borderColor: color.border,
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: color.text, font: FONT, padding: 14 } }
        }
      }
    };
  };
}

/** Horizontal bars, one per label. */
export function hoursByLabel(items: { label: string; hours: number }[]): ChartBuilder {
  return (isLight) => {
    const color = palette(isLight);
    return {
      type: 'bar',
      data: {
        labels: items.map((i) => i.label),
        datasets: [
          {
            label: 'Hours Watched',
            data: items.map((i) => i.hours),
            backgroundColor: COLORS.tv,
            borderRadius: 6
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            beginAtZero: true,
            ticks: { color: color.tick, font: FONT },
            grid: { color: color.grid }
          },
          y: { ticks: { color: color.text, font: FONT }, grid: { display: false } }
        },
        plugins: { legend: { display: false } }
      }
    };
  };
}
