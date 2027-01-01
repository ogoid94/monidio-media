/** Svelte action for a row that scrolls sideways: its right end fades out while there is more to
 * see, also when a button happens to end exactly at the edge (`.fade-end` in app.css). */
export function edgeFade(node: HTMLElement) {
  const update = () =>
    node.classList.toggle('fade-end', node.scrollWidth - node.clientWidth - node.scrollLeft > 4);

  const sizes = new ResizeObserver(update);
  sizes.observe(node);
  const content = new MutationObserver(update);
  content.observe(node, { childList: true, subtree: true, characterData: true });
  node.addEventListener('scroll', update, { passive: true });
  update();

  return {
    destroy() {
      sizes.disconnect();
      content.disconnect();
      node.removeEventListener('scroll', update);
    }
  };
}
