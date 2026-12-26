<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Opens the trailer. TMDB and IGDB only link to YouTube. */
  export let url: string;
</script>

<a
  href={url}
  target="_blank"
  rel="noopener noreferrer"
  title="Watch the trailer on YouTube"
  class="glass-control group hover:!border-[#FF0000]/60"
>
  <Icon
    name="youtube"
    className="w-6 h-6 shrink-0 transition-transform duration-200 group-hover:scale-110"
  />
  <span>Watch Trailer</span>
</a>
