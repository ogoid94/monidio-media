<script lang="ts">
  import { page } from '$app/stores';
  import ListsWorkspace from '$lib/components/tracking/ListsWorkspace.svelte';
</script>

<ListsWorkspace routeListId={$page.params.id ?? null} />
