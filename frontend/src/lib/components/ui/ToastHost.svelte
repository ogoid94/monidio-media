<script lang="ts">
  import { toast } from '$lib/stores/toast';
</script>

{#if $toast.length > 0}
  <div
    class="fixed right-4 bottom-24 md:bottom-6 z-50 flex flex-col gap-2 w-[calc(100vw-2rem)] max-w-sm pointer-events-none"
    aria-live="polite"
    aria-atomic="false"
  >
    {#each $toast as item (item.id)}
      <div
        class="pointer-events-auto glass-card px-4 py-3 flex items-start justify-between gap-3 shadow-2xl border {item.type === 'success'
          ? 'border-emerald-400/40 bg-emerald-950/75 text-emerald-100'
          : item.type === 'error'
            ? 'border-rose-400/45 bg-rose-950/80 text-rose-100'
            : 'border-indigo-400/40 bg-slate-900/90 text-slate-100'}"
        role="status"
      >
        <div class="flex items-center gap-2.5 text-xs font-medium leading-snug min-w-0">
          <span
            class="h-2 w-2 rounded-full shrink-0 {item.type === 'success'
              ? 'bg-emerald-400'
              : item.type === 'error'
                ? 'bg-rose-400'
                : 'bg-indigo-400'}"
          ></span>
          <span class="break-words">{item.message}</span>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          {#if item.action}
            <button
              type="button"
              on:click={async () => {
                const act = item.action;
                toast.dismiss(item.id);
                await act?.onClick();
              }}
              class="px-2 py-1 rounded-[6px] text-[11px] font-semibold bg-white/10 hover:bg-white/20 text-white transition-colors"
            >
              {item.action.label}
            </button>
          {/if}
          <button
            type="button"
            on:click={() => toast.dismiss(item.id)}
            aria-label="Dismiss notification"
            class="text-slate-400 hover:text-white text-xs leading-none px-1"
          >
            ✕
          </button>
        </div>
      </div>
    {/each}
  </div>
{/if}
