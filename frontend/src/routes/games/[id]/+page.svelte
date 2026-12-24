<script lang="ts">
  import { page } from '$app/stores';
  import TitleDetailPage from '$lib/components/tracking/TitleDetailPage.svelte';
</script>

<TitleDetailPage kind="game" externalId={$page.params.id ?? ''} />
