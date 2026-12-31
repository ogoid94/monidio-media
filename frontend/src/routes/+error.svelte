<script lang="ts">
  import { page } from '$app/stores';
</script>

<svelte:head>
  <title>{$page.status === 404 ? 'Page not found' : 'Error'} - Monidio Media</title>
</svelte:head>

<section class="py-12 space-y-4">
  <h1 class="page-title">{$page.status === 404 ? 'Page not found' : 'Something went wrong'}</h1>
  <p class="text-sm text-slate-300">
    {$page.status === 404
      ? "This address doesn't lead anywhere in the app."
      : ($page.error?.message ?? 'The page could not be shown.')}
  </p>
  <a href="/" class="btn-primary-action">Go to Home</a>
</section>
