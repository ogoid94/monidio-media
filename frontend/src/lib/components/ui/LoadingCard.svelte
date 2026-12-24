<script lang="ts">
  export let message = 'Loading...';
</script>

<div
  role="status"
  class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2"
>
  <div
    class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"
  ></div>
  <span>{message}</span>
</div>
