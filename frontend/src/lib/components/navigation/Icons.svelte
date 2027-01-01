<script lang="ts">
  export let name: string;
  export let className: string = 'w-5 h-5';
</script>

{#if name === 'home'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" />
  </svg>
{:else if name === 'movies'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M7 4v16M17 4v16M3 8h4m10 0h4M3 12h18M3 16h4m10 0h4M4 20h16a1 1 0 001-1V5a1 1 0 00-1-1H4a1 1 0 00-1 1v14a1 1 0 001 1z" />
  </svg>
{:else if name === 'tv'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
  </svg>
{:else if name === 'anime'}
  <!-- Torii Gate Icon -->
  <svg class={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
    <path d="M2 5h20" />
    <path d="M4 5v15" />
    <path d="M20 5v15" />
    <path d="M1 9h22" />
    <path d="M8 5v4" />
    <path d="M16 5v4" />
    <path d="M6 19h12" />
  </svg>
{:else if name === 'book'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" />
  </svg>
{:else if name === 'dice'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <rect x="3.5" y="3.5" width="17" height="17" rx="3.5" />
    <g fill="currentColor" stroke="none">
      <circle cx="8.5" cy="8.5" r="1.4" />
      <circle cx="15.5" cy="8.5" r="1.4" />
      <circle cx="12" cy="12" r="1.4" />
      <circle cx="8.5" cy="15.5" r="1.4" />
      <circle cx="15.5" cy="15.5" r="1.4" />
    </g>
  </svg>
{:else if name === 'gamepad'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M6 11h4M8 9v4M15 12h.01M18 10h.01M17.32 5H6.68a4 4 0 00-3.978 3.59C2.604 9.416 2 14.456 2 16a3 3 0 003 3c1 0 1.5-.5 2-1l1.414-1.414A2 2 0 019.828 16h4.344a2 2 0 011.414.586L17 18c.5.5 1 1 2 1a3 3 0 003-3c0-1.545-.604-6.584-.685-7.258A4 4 0 0017.32 5z" />
  </svg>
{:else if name === 'tmdb'}
  <img
    src="https://upload.wikimedia.org/wikipedia/commons/8/89/Tmdb.new.logo.svg?utm_source=commons.wikimedia.org&utm_campaign=index&utm_content=original"
    alt="TMDB"
    class="object-contain object-left select-none {className}"
    loading="lazy"
  />
{:else if name === 'imdb'}
  <img
    src="https://upload.wikimedia.org/wikipedia/commons/6/69/IMDB_Logo_2016.svg?utm_source=commons.wikimedia.org&utm_campaign=index&utm_content=original"
    alt="IMDb"
    class="object-contain object-left select-none {className}"
    loading="lazy"
  />
{:else if name === 'anilist'}
  <img
    src="https://upload.wikimedia.org/wikipedia/commons/6/61/AniList_logo.svg?utm_source=commons.wikimedia.org&utm_campaign=index&utm_content=original"
    alt="AniList"
    class="object-contain select-none {className}"
    loading="lazy"
  />
{:else if name === 'mal'}
  <img
    src="https://upload.wikimedia.org/wikipedia/commons/9/9b/MyAnimeList_favicon.svg?utm_source=commons.wikimedia.org&utm_campaign=index&utm_content=original"
    alt="MyAnimeList"
    class="object-contain select-none {className}"
    loading="lazy"
  />
{:else if name === 'rottentomatoes'}
  <!-- Shapes of the brand logos from Simple Icons (CC0); popcorn and thumb are drawn for this app -->
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4.2 7h16v11h-16z" fill="#fff" />
    <path fill="#FA320A" d="M5.866 0L4.335 1.262l2.082 1.8c-2.629-.989-4.842 1.4-5.012 2.338 1.384-.323 2.24-.422 3.344-.335-7.042 4.634-4.978 13.148-1.434 16.094 5.784 4.612 13.77 3.202 17.91-1.316C27.26 13.363 22.993.65 10.86 2.766c.107-1.17.633-1.503 1.243-1.602-.89-1.493-3.67-.734-4.556 1.374C7.52 2.602 5.866 0 5.866 0zM4.422 7.217H6.9c2.673 0 2.898.012 3.55.202 1.06.307 1.868.973 2.313 1.904.05.106.092.206.13.305l7.623.008.027 2.912-2.745-.024v7.549l-2.982-.016v-7.522l-2.127.016a2.92 2.92 0 0 1-1.056 1.134c-.287.176-.3.19-.254.264.127.2 2.125 3.642 2.125 3.659l-3.39.019-2.013-3.376c-.034-.047-.122-.068-.344-.084l-.297-.02.037 3.48-3.075-.038zm3.016 2.288l.024.338c.014.186.024.729.024 1.206v.867l.582-.025c.32-.013.695-.049.833-.078.694-.146 1.048-.478 1.087-1.018.027-.378-.063-.636-.303-.87-.318-.309-.761-.416-1.733-.418Z" />
  </svg>
{:else if name === 'tomatoesaudience'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <g fill="#FFD23F" stroke="#E0A100" stroke-width=".7">
      <circle cx="6.6" cy="7.4" r="3.1" />
      <circle cx="17.4" cy="7.4" r="3.1" />
      <circle cx="9.6" cy="4.4" r="3.1" />
      <circle cx="14.6" cy="4.2" r="3.1" />
      <circle cx="12" cy="7.6" r="3.3" />
    </g>
    <path fill="#fff" d="M3.6 9.4h16.8l-2 13.3a1.4 1.4 0 0 1-1.4 1.2H7a1.4 1.4 0 0 1-1.4-1.2z" />
    <path fill="#FA320A" d="M3.6 9.4H7l1.3 14.5H7a1.4 1.4 0 0 1-1.4-1.2zM10.3 9.4h3.4l-.4 14.5h-2.6zM17 9.4h3.4l-2 13.3a1.4 1.4 0 0 1-1.4 1.2h-1.3z" />
  </svg>
{:else if name === 'metacritic'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="11.5" fill="#1a1a1a" />
    <path fill="#FFCC33" d="M11.99 0A12 12 0 1 0 24 12v-.014A12 12 0 0 0 11.99 0Zm-.055 2.564a9.399 9.399 0 0 1 9.407 9.389v.01a9.399 9.399 0 1 1-9.408-9.399Z" />
    <path fill="#fff" d="M10.325 19.762l2.046-2.046-3.94-3.94c-.165-.166-.345-.373-.442-.608-.221-.47-.318-1.203.221-1.742.664-.664 1.548-.387 2.406.47l3.788 3.788 2.046-2.046-3.954-3.954a2.48 2.48 0 0 1-.456-.622c-.263-.539-.25-1.216.235-1.7.677-.678 1.562-.429 2.544.553l3.677 3.677 2.046-2.046-3.982-3.982c-2.018-2.018-3.912-1.949-5.212-.65-.498.499-.802 1.024-.954 1.618a4.026 4.026 0 0 0-.055 1.686l-.027.028c-.996-.414-2.13-.166-3 .705-1.162 1.161-1.12 2.392-.982 3.11l-.042.043-1.009-.816-1.77 1.77a64.1 64.1 0 0 1 2.213 2.1z" />
  </svg>
{:else if name === 'letterboxd'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <rect width="24" height="24" rx="5" fill="#202830" />
    <g transform="translate(1.5 1.5) scale(.875)">
      <circle cx="12" cy="12" r="4.4" fill="#fff" />
      <path fill="#FF8000" d="M8.224 14.352a4.447 4.447 0 0 1-3.775 2.092C1.992 16.444 0 14.454 0 12s1.992-4.444 4.45-4.444c1.592 0 2.988.836 3.774 2.092-.427.682-.673 1.488-.673 2.352s.246 1.67.673 2.352z" />
      <path fill="#00E054" d="M15.101 12c0-.864.247-1.67.674-2.352-.786-1.256-2.183-2.092-3.775-2.092s-2.989.836-3.775 2.092c.427.682.674 1.488.674 2.352s-.247 1.67-.674 2.352c.786 1.256 2.183 2.092 3.775 2.092s2.989-.836 3.775-2.092A4.42 4.42 0 0 1 15.1 12z" />
      <path fill="#40BCF4" d="M19.551 7.556a4.447 4.447 0 0 0-3.775 2.092c.427.682.673 1.488.673 2.352s-.246 1.67-.673 2.352a4.447 4.447 0 0 0 3.775 2.092C22.008 16.444 24 14.454 24 12s-1.992-4.444-4.45-4.444z" />
    </g>
  </svg>
{:else if name === 'trakt'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <rect x=".5" y=".5" width="23" height="23" rx="5.5" fill="#fff" />
    <path fill="#9F42C6" d="m15.082 15.107-.73-.73 9.578-9.583a4.499 4.499 0 0 0-.115-.575L13.662 14.382l1.08 1.08-.73.73-1.81-1.81L23.422 3.144c-.075-.15-.155-.3-.25-.44L11.508 14.377l2.154 2.155-.73.73-7.193-7.199.73-.73 4.309 4.31L22.546 1.86A5.618 5.618 0 0 0 18.362 0H5.635A5.637 5.637 0 0 0 0 5.634V18.37A5.632 5.632 0 0 0 5.635 24h12.732C21.477 24 24 21.48 24 18.37V6.19l-8.913 8.918zm-4.314-2.155L6.814 8.988l.73-.73 3.954 3.96zm1.075-1.084-3.954-3.96.73-.73 3.959 3.96zm9.853 5.688a4.141 4.141 0 0 1-4.14 4.14H6.438a4.144 4.144 0 0 1-4.139-4.14V6.438A4.141 4.141 0 0 1 6.44 2.3h10.387v1.04H6.438c-1.71 0-3.099 1.39-3.099 3.1V17.55c0 1.71 1.39 3.105 3.1 3.105h11.117c1.71 0 3.1-1.395 3.1-3.105v-1.754h1.04v1.754z" />
  </svg>
{:else if name === 'rogerebert'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="12" fill="#B3202A" />
    <path fill="#fff" transform="translate(4.4 3.8) scale(.63)" d="M1 21h4V9H1v12zm22-11a2 2 0 0 0-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L14.17 1 7.59 7.59A2 2 0 0 0 7 9v10a2 2 0 0 0 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-2z" />
  </svg>
{:else if name === 'youtube'}
  <svg class={className} viewBox="0 0 24 24" aria-hidden="true">
    <path d="M9 8h7.5v8H9z" fill="#fff" />
    <path fill="#FF0000" d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z" />
  </svg>
{:else if name === 'shuffle'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M3 7h3.5a4 4 0 013.2 1.6l4.6 6.8a4 4 0 003.2 1.6H21m0 0l-3-3m3 3l-3 3M3 17h3.5a4 4 0 003.2-1.6l.7-1M13.6 9.6l.7-1A4 4 0 0117.5 7H21m0 0l-3-3m3 3l-3 3" />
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
{:else if name === 'pause'}
  <svg class={className} viewBox="0 0 24 24" fill="currentColor">
    <path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" />
  </svg>
{:else if name === 'chevron-left'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 19l-7-7 7-7" />
  </svg>
{:else if name === 'chevron-right'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 5l7 7-7 7" />
  </svg>
{:else if name === 'chevron-down'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M19 9l-7 7-7-7" />
  </svg>
{:else if name === 'check'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2.5">
    <path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7" />
  </svg>
{:else if name === 'lists'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 10h16M4 14h16M4 18h16" />
  </svg>
{:else if name === 'library'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" />
  </svg>
{:else if name === 'history'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" />
  </svg>
{:else if name === 'calendar'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
  </svg>
{:else if name === 'stats'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
  </svg>
{:else if name === 'admin'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
  </svg>
{:else if name === 'settings'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z" />
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
  </svg>
{:else if name === 'about'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
  </svg>
{:else if name === 'logout'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M17 16l4-4m0 0l-4-4m4 4H7m6 4v1a3 3 0 01-3 3H6a3 3 0 01-3-3V7a3 3 0 013-3h4a3 3 0 013 3v1" />
  </svg>
{:else if name === 'menu'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 12h16M4 18h16" />
  </svg>
{:else if name === 'x'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12" />
  </svg>
{:else if name === 'user'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z" />
  </svg>
{:else if name === 'search'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
  </svg>
{:else if name === 'alert-triangle'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
  </svg>
{:else if name === 'film'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 10l4.553-2.276A1 1 0 0121 8.618v6.764a1 1 0 01-1.447.894L15 14M5 18h8a2 2 0 002-2V8a2 2 0 00-2-2H5a2 2 0 00-2 2v8a2 2 0 002 2z" />
  </svg>
{:else if name === 'sparkles'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z" />
  </svg>
{:else if name === 'loader'}
  <svg class={className} fill="none" viewBox="0 0 24 24">
    <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3" />
    <path class="opacity-85" fill="currentColor" d="M4 12a8 8 0 018-8v3a5 5 0 00-5 5H4z" />
  </svg>
{:else if name === 'refresh'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M3 12a9 9 0 0115-6.7L21 8M21 3v5h-5M21 12a9 9 0 01-15 6.7L3 16M3 21v-5h5" />
  </svg>
{:else if name === 'grid'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" />
  </svg>
{:else if name === 'list'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 12h16M4 18h16" />
  </svg>
{:else if name === 'filter'}
  <svg class={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
    <path d="M4 7h16M7 12h10M10 17h4" />
  </svg>
{:else if name === 'plus'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4" />
  </svg>
{:else if name === 'grip'}
  <svg class={className} fill="currentColor" viewBox="0 0 24 24">
    <circle cx="9" cy="6" r="1.5" />
    <circle cx="15" cy="6" r="1.5" />
    <circle cx="9" cy="12" r="1.5" />
    <circle cx="15" cy="12" r="1.5" />
    <circle cx="9" cy="18" r="1.5" />
    <circle cx="15" cy="18" r="1.5" />
  </svg>
{:else if name === 'sun'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" />
  </svg>
{:else if name === 'moon'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
  </svg>
{:else if name === 'monitor'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
  </svg>
{:else if name === 'bookmark' || name === 'bookmark-filled'}
  <svg
    class={className}
    fill={name === 'bookmark' ? 'none' : 'currentColor'}
    viewBox="0 0 24 24"
    stroke="currentColor"
    stroke-width="2"
  >
    <path stroke-linecap="round" stroke-linejoin="round" d="M6.5 5.5a2 2 0 012-2h7a2 2 0 012 2v15L12 16.5l-5.5 4z" />
  </svg>
{:else if name === 'dots'}
  <svg class={className} fill="currentColor" viewBox="0 0 24 24">
    <circle cx="5" cy="12" r="1.9" /><circle cx="12" cy="12" r="1.9" /><circle cx="19" cy="12" r="1.9" />
  </svg>
{:else if name === 'star'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M11.049 2.927c.3-.921 1.603-.921 1.902 0l1.519 4.674a1 1 0 00.95.69h4.915c.969 0 1.371 1.24.588 1.81l-3.976 2.888a1 1 0 00-.363 1.118l1.518 4.674c.3.922-.755 1.688-1.538 1.118l-3.976-2.888a1 1 0 00-1.176 0l-3.976 2.888c-.783.57-1.838-.197-1.538-1.118l1.518-4.674a1 1 0 00-.363-1.118l-3.976-2.888c-.784-.57-.38-1.81.588-1.81h4.914a1 1 0 00.951-.69l1.519-4.674z" />
  </svg>
{:else if name === 'bell'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
  </svg>
{:else if name === 'upload'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 16V4m-5 5l5-5 5 5M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3" />
  </svg>
{:else if name === 'download'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M12 4v12m-5-5l5 5 5-5M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3" />
  </svg>
{:else if name === 'link'}
  <svg class={className} fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65">
    <path stroke-linecap="round" stroke-linejoin="round" d="M10 14a4 4 0 005.7 0l3.6-3.6a4 4 0 00-5.7-5.7L12 6.3M14 10a4 4 0 00-5.7 0l-3.6 3.6a4 4 0 005.7 5.7L12 17.7" />
  </svg>
{/if}
