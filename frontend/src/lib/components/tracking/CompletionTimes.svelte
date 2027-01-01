<script lang="ts">
  import { api } from '$lib/api';
  import { formatMinutes } from '$lib/utils/dates';

  /** How long a video game takes on average, according to IGDB users. Empty without data. */
  export let externalId: string;

  let times: { label: string; minutes: number }[] = [];
  let count = 0;

  $: void load(externalId);

  async function load(id: string) {
    times = [];
    const { data } = await api
      .GET('/api/v1/games/{external_id}/time-to-beat', { params: { path: { external_id: id } } })
      .catch(() => ({ data: undefined }));
    if (!data || id !== externalId) return;
    count = data.count ?? 0;
    times = [
      { label: 'Main Story', minutes: data.hastily ?? 0 },
      { label: 'Main + Extras', minutes: data.normally ?? 0 },
      { label: 'Completionist', minutes: data.completely ?? 0 }
    ].filter((t) => t.minutes > 0);
  }
</script>

{#if times.length > 0}
  <div class="glass-card flat-section p-6">
    <h2 class="bento-label mb-3.5">Time to Beat</h2>
    <dl class="grid grid-cols-3 gap-x-6 gap-y-3 text-xs">
      {#each times as time (time.label)}
        <div>
          <dt class="text-slate-400">{time.label}</dt>
          <dd class="font-semibold text-slate-200 mt-0.5">{formatMinutes(time.minutes)}</dd>
        </div>
      {/each}
    </dl>
    {#if count > 0}
      <p class="text-[11px] text-slate-500 mt-3">
        Average of {count.toLocaleString()} {count === 1 ? 'IGDB user' : 'IGDB users'}
      </p>
    {/if}
  </div>
{/if}
