/** Svelte action for a panel at the bottom of the screen: it follows the finger down and calls
 * `close` when it was pulled far or fast enough, otherwise it slides back. */
export function swipeDown(node: HTMLElement, close: () => void) {
  const FAR = 90;
  const FAST = 0.3; // px per ms
  let startX = 0;
  let startY = 0;
  let startTime = 0;
  let offset = 0;
  let state: 'idle' | 'undecided' | 'dragging' = 'idle';

  function start(event: TouchEvent) {
    // A menu that is scrolled down scrolls up first
    state = event.touches.length === 1 && node.scrollTop <= 0 ? 'undecided' : 'idle';
    startX = event.touches[0].clientX;
    startY = event.touches[0].clientY;
    startTime = event.timeStamp;
    offset = 0;
  }

  function move(event: TouchEvent) {
    if (state === 'idle') return;
    const dx = event.touches[0].clientX - startX;
    const dy = event.touches[0].clientY - startY;
    if (state === 'undecided') {
      if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
      state = dy > Math.abs(dx) ? 'dragging' : 'idle';
      if (state === 'idle') return;
      node.style.transition = 'none';
    }
    event.preventDefault();
    offset = Math.max(0, dy);
    node.style.transform = `translateY(${offset}px)`;
  }

  function end(event: TouchEvent) {
    if (state !== 'dragging') return;
    state = 'idle';
    const speed = offset / Math.max(1, event.timeStamp - startTime);
    if (event.type === 'touchend' && (offset > FAR || (offset > 24 && speed > FAST))) {
      close();
      return;
    }
    node.style.transition = 'transform 0.2s ease-out';
    node.style.transform = '';
  }

  node.addEventListener('touchstart', start, { passive: true });
  node.addEventListener('touchmove', move, { passive: false });
  node.addEventListener('touchend', end);
  node.addEventListener('touchcancel', end);

  return {
    destroy() {
      node.removeEventListener('touchstart', start);
      node.removeEventListener('touchmove', move);
      node.removeEventListener('touchend', end);
      node.removeEventListener('touchcancel', end);
    }
  };
}
