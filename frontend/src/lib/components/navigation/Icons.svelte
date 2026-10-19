<script lang="ts">
  export let name: string;
  export let className: string = 'w-5 h-5';
</script>

{#if name === 'home'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
  </svg>
{:else if name === 'movies'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M7 4v16M17 4v16M3 8h4m10 0h4M3 12h18M3 16h4m10 0h4M4 20h16a1 1 0 001-1V5a1 1 0 00-1-1H4a1 1 0 00-1 1v14a1 1 0 001 1z" />
  </svg>
{:else if name === 'tv'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
  </svg>
{:else if name === 'anime'}
  <!-- Torii Gate Icon -->
  <svg class={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
    <path d="M2 5h20" />
    <path d="M4 5v15" />
    <path d="M20 5v15" />
    <path d="M1 9h22" />
    <path d="M8 5v4" />
    <path d="M16 5v4" />
    <path d="M6 19h12" />
  </svg>
{:else if name === 'tmdb'}
  <!-- Official TMDB Badge -->
  <svg class={className} viewBox="0 0 38 16" fill="none" preserveAspectRatio="xMidYMid meet">
    <rect width="38" height="16" rx="3.5" fill="#0D253F" />
    <rect x="0.6" y="0.6" width="36.8" height="14.8" rx="2.9" stroke="#01B4E4" stroke-opacity="0.8" stroke-width="1.2" />
    <text x="19" y="11.5" text-anchor="middle" fill="#01B4E4" font-size="9.5" font-weight="900" font-family="system-ui, -apple-system, sans-serif" letter-spacing="0.4">TMDB</text>
  </svg>
{:else if name === 'imdb'}
  <!-- Official IMDb Yellow Badge -->
  <svg class={className} viewBox="0 0 36 16" fill="none" preserveAspectRatio="xMidYMid meet">
    <rect width="36" height="16" rx="3.5" fill="#F5C518" />
    <text x="18" y="11.5" text-anchor="middle" fill="#000000" font-size="10.5" font-weight="900" font-family="Impact, Arial Black, sans-serif" letter-spacing="0.2">IMDb</text>
  </svg>
{:else if name === 'anilist'}
  <!-- Official AniList AL Badge -->
  <svg class={className} viewBox="0 0 36 16" fill="none" preserveAspectRatio="xMidYMid meet">
    <rect width="36" height="16" rx="3.5" fill="#151F2E" />
    <rect x="0.6" y="0.6" width="34.8" height="14.8" rx="2.9" stroke="#02A9FF" stroke-opacity="0.7" stroke-width="1.2" />
    <path d="M11.5 12.5L14.7 3.5H17.2L20.5 12.5H18.2L17.5 10.2H14.3L13.6 12.5H11.5ZM14.9 8.4H17L15.9 5.2L14.9 8.4Z" fill="#02A9FF" />
    <path d="M21.5 3.5H23.8V10.5H27V12.5H21.5V3.5Z" fill="#FFFFFF" />
  </svg>
{:else if name === 'mal'}
  <!-- MyAnimeList Badge -->
  <svg class={className} viewBox="0 0 36 16" fill="none" preserveAspectRatio="xMidYMid meet">
    <rect width="36" height="16" rx="3.5" fill="#2E51A2" />
    <text x="18" y="11.5" text-anchor="middle" fill="#FFFFFF" font-size="9.5" font-weight="900" font-family="system-ui, -apple-system, sans-serif" letter-spacing="0.4">MAL</text>
  </svg>
{:else if name === 'reddit'}
  <!-- Reddit Icon -->
  <svg class={className} viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0zm5.01 4.744c.688 0 1.25.561 1.25 1.249a1.25 1.25 0 0 1-2.498.056l-2.597-.547-.8 3.747c1.824.07 3.48.632 4.674 1.488.308-.309.73-.491 1.207-.491.968 0 1.754.786 1.754 1.754 0 .716-.435 1.333-1.01 1.614a3.111 3.111 0 0 1 .042.52c0 2.694-3.13 4.87-7.004 4.87-3.874 0-7.004-2.176-7.004-4.87 0-.183.015-.366.043-.534A1.748 1.748 0 0 1 4.028 12c0-.968.786-1.754 1.754-1.754.463 0 .898.196 1.207.49 1.207-.883 2.878-1.43 4.744-1.487l.885-4.182a.342.342 0 0 1 .14-.197.35.35 0 0 1 .238-.042l2.906.617a1.214 1.214 0 0 1 1.108-.701zM9.25 12C8.561 12 8 12.562 8 13.25c0 .687.561 1.248 1.25 1.248.687 0 1.248-.561 1.248-1.249 0-.688-.561-1.249-1.249-1.249zm5.5 0c-.687 0-1.248.561-1.248 1.25 0 .687.561 1.248 1.249 1.248.688 0 1.249-.561 1.249-1.249 0-.687-.562-1.249-1.25-1.249zm-5.466 3.99a.327.327 0 0 0-.231.094.33.33 0 0 0 0 .463c.842.842 2.484.913 2.961.913.477 0 2.105-.056 2.961-.913a.361.361 0 0 0 .029-.463.33.33 0 0 0-.464 0c-.547.533-1.684.73-2.512.73-.828 0-1.979-.196-2.512-.73a.326.326 0 0 0-.232-.095z"/>
  </svg>
{:else if name === 'play'}
  <svg class={className} viewBox="0 0 24 24" fill="currentColor">
    <path d="M8 5v14l11-7z" />
  </svg>
{:else if name === 'chevron-left'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 19l-7-7 7-7" />
  </svg>
{:else if name === 'chevron-right'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 5l7 7-7 7" />
  </svg>
{:else if name === 'chevron-down'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7" />
  </svg>
{:else if name === 'check'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5">
    <path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7" />
  </svg>
{:else if name === 'lists'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 10h16M4 14h16M4 18h16" />
  </svg>
{:else if name === 'history'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
  </svg>
{:else if name === 'calendar'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
  </svg>
{:else if name === 'stats'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
  </svg>
{:else if name === 'admin'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
  </svg>
{:else if name === 'settings'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
  </svg>
{:else if name === 'about'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
  </svg>
{:else if name === 'logout'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1" />
  </svg>
{:else if name === 'menu'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 12h16M4 18h16" />
  </svg>
{:else if name === 'x'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12" />
  </svg>
{:else if name === 'user'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
  </svg>
{:else if name === 'search'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2">
    <path stroke-linecap="round" stroke-linejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
  </svg>
{/if}
