<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** What to look up; "reddit" is added to the search. */
  export let query: string;
  export let small = false;
  /** Replaces the normal size. */
  export let className = '!w-9';
</script>

<a
  href="https://www.google.com/search?q={encodeURIComponent(`${query} reddit`)}"
  target="_blank"
  rel="noopener noreferrer"
  title="Search Reddit discussions"
  aria-label="Search Reddit discussions"
  class="glass-control !px-0 hover:!border-orange-400/50 {small ? '!h-8 !w-8' : className}"
>
  <Icon name="reddit" className="{small ? 'w-3.5 h-3.5' : 'w-4 h-4'} text-[#FF4500]" />
</a>
