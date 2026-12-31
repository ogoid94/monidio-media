import { writable } from 'svelte/store';

/** True while the featured title of Home reaches up behind the header. */
export const featuredOnTop = writable(false);
