<script lang="ts">
  import { toast } from '$lib/stores/toast';
</script>

{#if $toast.length > 0}
  <div
    class="fixed right-4 safe-bottom-toast md:!bottom-6 z-50 flex flex-col gap-2 w-[calc(100vw-2rem)] max-w-sm pointer-events-none"
    aria-live="polite"
    aria-atomic="false"
  >
    {#each $toast as item (item.id)}
      <div
        class="pointer-events-auto rounded-[12px] pl-4 pr-2 py-1.5 flex items-center justify-between gap-3 shadow-xl border backdrop-blur-md {item.type === 'success'
          ? 'bg-emerald-50/95 border-emerald-200 text-emerald-950 dark:border-emerald-400/40 dark:bg-emerald-950/85 dark:text-emerald-100'
          : item.type === 'error'
            ? 'bg-rose-50/95 border-rose-200 text-rose-950 dark:border-rose-400/45 dark:bg-rose-950/85 dark:text-rose-100'
            : 'bg-white/95 border-slate-200 text-slate-900 dark:border-indigo-400/40 dark:bg-slate-900/95 dark:text-slate-100'}"
        role="status"
      >
        <div class="flex items-center gap-2.5 text-xs font-medium leading-snug min-w-0 py-1.5">
          <span
            class="h-2 w-2 rounded-full shrink-0 {item.type === 'success'
              ? 'bg-emerald-500 dark:bg-emerald-400'
              : item.type === 'error'
                ? 'bg-rose-500 dark:bg-rose-400'
                : 'bg-indigo-500 dark:bg-indigo-400'}"
          ></span>
          <span class="break-words">{item.message}</span>
        </div>
        <div class="flex items-center gap-1 shrink-0">
          {#if item.action}
            <button
              type="button"
              on:click={async () => {
                const act = item.action;
                toast.dismiss(item.id);
                await act?.onClick();
              }}
              class="h-9 px-3 rounded-[8px] text-xs font-semibold bg-slate-900/10 hover:bg-slate-900/15 text-slate-900 dark:bg-white/10 dark:hover:bg-white/20 dark:text-white transition-colors"
            >
              {item.action.label}
            </button>
          {/if}
          <button
            type="button"
            on:click={() => toast.dismiss(item.id)}
            aria-label="Dismiss notification"
            class="text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white text-xs leading-none w-9 h-9"
          >
            ✕
          </button>
        </div>
      </div>
    {/each}
  </div>
{/if}
