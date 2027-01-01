import { isPhone } from './overlay';

/** Svelte action: on computers, shows an element in the header (Header.svelte) instead of in the
 * page. Phones keep it at its own place. */
export function toHeader(node: HTMLElement) {
  const place = document.createComment('shown in the header');
  node.before(place);

  const stop = isPhone.subscribe((phone) => {
    const slot = phone ? null : document.getElementById('header-slot');
    if (slot) slot.appendChild(node);
    else place.after(node);
  });

  return {
    destroy() {
      stop();
      place.remove();
      node.remove();
    }
  };
}
