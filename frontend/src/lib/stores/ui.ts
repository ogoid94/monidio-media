import { writable } from 'svelte/store';
import { browser } from '$app/environment';

const initialCollapsed = browser ? localStorage.getItem('sidebar_collapsed') === 'true' : false;

export const sidebarCollapsed = writable<boolean>(initialCollapsed);

if (browser) {
  sidebarCollapsed.subscribe((val) => {
    localStorage.setItem('sidebar_collapsed', String(val));
  });
}

export function toggleSidebar(): void {
  sidebarCollapsed.update((v) => !v);
}
