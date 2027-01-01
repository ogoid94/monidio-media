import { get, readable } from 'svelte/store';
import { browser } from '$app/environment';
import { goto, pushState } from '$app/navigation';
import { page } from '$app/stores';

/** True in the phone layout (bottom bar, menus from the bottom), the same width as Tailwind's `md`. */
export const isPhone = readable(false, (set) => {
  if (!browser) return;
  const query = matchMedia('(max-width: 1023px)');
  const update = () => set(query.matches);
  update();
  query.addEventListener('change', update);
  return () => query.removeEventListener('change', update);
});

/** Lets the phone's back button close a menu instead of leaving the page: the open menu gets its
 * own step in the browser history. Returns a function to call when the menu closes another way.
 * To open a page from the menu use `leaveOverlay`. */
export function closeOnBack(close: () => void): () => void {
  const depth = openOverlays() + 1;
  let done = false;
  let ready = false;

  pushState('', { ...get(page).state, overlay: depth });
  const unsubscribe = page.subscribe(({ state }) => {
    // The first call comes at once and may still describe the time before the menu
    if (!ready || done || (state.overlay ?? 0) >= depth) return;
    done = true;
    close();
  });
  ready = true;

  return () => {
    unsubscribe();
    if (done) return;
    done = true;
    if (openOverlays() === depth) history.back();
  };
}

/** Goes to a page from an open menu: first takes back the menu's step in the history (which closes
 * the menu), so that the back button leads from the new page straight to this one. */
export async function leaveOverlay(url: string): Promise<void> {
  if (openOverlays() > 0) {
    const gone = new Promise((resolve) => addEventListener('popstate', resolve, { once: true }));
    history.back();
    await gone;
  }
  // The page you are on already would only add a second step in the history
  if (new URL(url, location.href).href !== location.href) await goto(url);
}

/** Svelte action: lets the links inside an open menu use `leaveOverlay`. */
export function overlayLinks(node: HTMLElement) {
  function onClick(e: MouseEvent) {
    const link = (e.target as Element).closest('a');
    if (!link || e.defaultPrevented || link.target === '_blank' || link.rel === 'external') return;
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    if (link.origin !== location.origin) return;
    e.preventDefault();
    void leaveOverlay(link.href);
  }
  node.addEventListener('click', onClick);
  return { destroy: () => node.removeEventListener('click', onClick) };
}

/** Read from the browser, because the page store is late while a menu is being drawn. */
function openOverlays(): number {
  return history.state?.['sveltekit:states']?.overlay ?? 0;
}

let locks = 0;
/** Keeps the page behind an open menu from scrolling. */
export function lockScroll(): () => void {
  locks += 1;
  document.body.style.overflow = 'hidden';
  return () => {
    locks -= 1;
    if (locks === 0) document.body.style.overflow = '';
  };
}

/** Svelte action: moves an element to the end of the page, out of cards that would cut it off. */
export function portal(node: HTMLElement) {
  document.body.appendChild(node);
  return { destroy: () => node.remove() };
}

interface NearEndOptions {
  /** Identifies the next part; each one is asked for once, so an error does not repeat. */
  key: unknown;
  busy: boolean;
  load: () => void;
}

/** Svelte action for the end of a list: loads the next part shortly before it scrolls into view. */
export function nearEnd(node: HTMLElement, options: NearEndOptions) {
  let current = options;
  let visible = false;
  let asked: unknown;

  function check() {
    if (!visible || current.busy || current.key == null || current.key === asked) return;
    asked = current.key;
    current.load();
  }

  const observer = new IntersectionObserver(
    (entries) => {
      visible = entries[entries.length - 1].isIntersecting;
      check();
    },
    { rootMargin: '0px 0px 900px 0px' }
  );
  observer.observe(node);

  return {
    update(next: NearEndOptions) {
      current = next;
      // Measure again: the new part may have pushed the end out of view
      observer.unobserve(node);
      observer.observe(node);
    },
    destroy: () => observer.disconnect()
  };
}
