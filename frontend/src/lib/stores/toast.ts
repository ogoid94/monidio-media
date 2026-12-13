import { writable } from 'svelte/store';

export type ToastType = 'success' | 'error' | 'info';

export interface ToastAction {
  label: string;
  onClick: () => void | Promise<void>;
}

export interface ToastOptions {
  durationMs?: number;
  action?: ToastAction;
}

export interface ToastItem {
  id: number;
  type: ToastType;
  message: string;
  action?: ToastAction;
}

function createToastStore() {
  const { subscribe, update } = writable<ToastItem[]>([]);
  let nextId = 1;

  function push(type: ToastType, message: string, opts?: number | ToastOptions) {
    const durationMs = typeof opts === 'number' ? opts : (opts?.durationMs ?? 3500);
    const action = typeof opts === 'object' ? opts?.action : undefined;
    const id = nextId++;
    update((items) => [...items.slice(-3), { id, type, message, action }]);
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
    success: (message: string, opts?: number | ToastOptions) => push('success', message, opts),
    error: (message: string, opts?: number | ToastOptions) =>
      push('error', message, typeof opts === 'number' ? opts : { durationMs: 5000, ...opts }),
    info: (message: string, opts?: number | ToastOptions) => push('info', message, opts),
    dismiss
  };
}

export const toast = createToastStore();
