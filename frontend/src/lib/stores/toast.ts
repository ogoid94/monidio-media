import { writable } from 'svelte/store';

export type ToastType = 'success' | 'error' | 'info';

export interface ToastItem {
  id: number;
  type: ToastType;
  message: string;
}

function createToastStore() {
  const { subscribe, update } = writable<ToastItem[]>([]);
  let nextId = 1;

  function push(type: ToastType, message: string, durationMs = 3500) {
    const id = nextId++;
    update((items) => [...items.slice(-3), { id, type, message }]);
    if (durationMs > 0) {
      setTimeout(() => {
        dismiss(id);
      }, durationMs);
    }
    return id;
  }

  function dismiss(id: number) {
    update((items) => items.filter((item) => item.id !== id));
  }

  return {
    subscribe,
    success: (message: string, durationMs?: number) => push('success', message, durationMs),
    error: (message: string, durationMs?: number) => push('error', message, durationMs ?? 5000),
    info: (message: string, durationMs?: number) => push('info', message, durationMs),
    dismiss
  };
}

export const toast = createToastStore();
