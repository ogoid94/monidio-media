<script lang="ts">
  import { page } from '$app/stores';
  import TitleDetailPage from '$lib/components/tracking/TitleDetailPage.svelte';
</script>

<TitleDetailPage kind="boardgame" externalId={$page.params.id ?? ''} />
