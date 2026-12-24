<script lang="ts">
  import { page } from '$app/stores';
  import TitleDetailPage from '$lib/components/tracking/TitleDetailPage.svelte';
</script>

<TitleDetailPage kind="book" externalId={$page.params.id ?? ''} />
