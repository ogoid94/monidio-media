import { cubicOut } from 'svelte/easing';
import type { TransitionConfig } from 'svelte/transition';

/** How far down a panel is at this moment, in px, also halfway through an animation. */
const offsetOf = (node: Element) => new DOMMatrixReadOnly(getComputedStyle(node).transform).m42;

/** Speed in px per ms with which a finger let go of a panel, for `slideDown`. */
const releaseSpeed = new WeakMap<Element, number>();

/** Transition of a panel at the bottom of the screen: in from below the edge. */
export function slideUp(node: Element, { duration }: { duration: number }): TransitionConfig {
  const height = node.getBoundingClientRect().height;
  return { duration, easing: cubicOut, css: (_t, u) => `transform: translateY(${u * height}px)` };
}

/** Transition of a panel at the bottom of the screen: from where it is now until it is off the
 * screen. It goes on at the speed of the finger that let go of it, so that there is no jolt. */
export function slideDown(node: Element, { duration }: { duration: number }): TransitionConfig {
  const from = offsetOf(node);
  const rest = Math.max(1, node.getBoundingClientRect().height - from);
  const speed = releaseSpeed.get(node); // below zero when the finger was going up a little
  // A fast finger shortens it; a start steeper than 2.5 would shoot past the end
  const time = speed && speed > 0 ? Math.max(120, Math.min(duration, (2.5 * rest) / speed)) : duration;
  const pace = speed === undefined ? 1.5 : Math.max(0.5, Math.min(2.5, (speed * time) / rest));
  return {
    duration: duration && time,
    // Starts at `pace` and is still moving (1) when it leaves the screen
    easing: (p) => pace * (p ** 3 - 2 * p ** 2 + p) + (3 * p ** 2 - 2 * p ** 3) + (p ** 3 - p ** 2),
    css: (_t, u) => `transform: translateY(${from + u * rest}px)`
  };
}

interface SwipeDownOptions {
  close: () => void;
  /** The dark layer behind the panel, which gets lighter as the panel goes down. */
  backdrop?: HTMLElement;
}

/** True when the finger is on a list inside the panel that is scrolled down itself. */
function inScrolledList(target: EventTarget | null, panel: HTMLElement): boolean {
  let element = target instanceof Element ? target : null;
  while (element && element !== panel) {
    if (element.scrollTop > 0) return true;
    element = element.parentElement;
  }
  return false;
}

/** Svelte action for a panel at the bottom of the screen: it follows the finger down and calls
 * `close` when it was pulled far or fast enough, otherwise it slides back. */
export function swipeDown(node: HTMLElement, options: SwipeDownOptions) {
  const FAR = 90;
  const FAST = 0.3; // px per ms
  const RECENT = 100; // ms that count for the speed
  const BACK = '0.25s cubic-bezier(0.22, 1, 0.36, 1)';
  let current = options;
  let startX = 0;
  let startY = 0;
  let grabbedAt = 0; // finger position that stands for an offset of zero
  let height = 1;
  let offset = 0;
  let trail: { y: number; time: number }[] = [];
  let state: 'idle' | 'undecided' | 'dragging' = 'idle';

  function start(event: TouchEvent) {
    if (state === 'dragging') {
      // A second finger: let go
      settle();
      return;
    }
    // A menu, or a list in it, that is scrolled down scrolls up first
    const free = node.scrollTop <= 0 && !inScrolledList(event.target, node);
    state = event.touches.length === 1 && free ? 'undecided' : 'idle';
    startX = event.touches[0].clientX;
    startY = event.touches[0].clientY;
    trail = [{ y: startY, time: event.timeStamp }];
  }

  function move(event: TouchEvent) {
    if (state === 'idle') return;
    const { clientX, clientY } = event.touches[0];
    trail = [
      ...trail.filter((p) => event.timeStamp - p.time < RECENT),
      { y: clientY, time: event.timeStamp }
    ];
    if (state === 'undecided') {
      const dx = clientX - startX;
      const dy = clientY - startY;
      if (Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
      state = dy > Math.abs(dx) ? 'dragging' : 'idle';
      if (state === 'idle') return;
      // Count from here, so that the panel does not jump by the distance it took to decide
      grabbedAt = clientY - offsetOf(node);
      height = node.offsetHeight || 1;
      node.style.transition = 'none';
      if (current.backdrop) current.backdrop.style.transition = 'none';
    }
    event.preventDefault();
    offset = Math.max(0, clientY - grabbedAt);
    node.style.transform = `translateY(${offset}px)`;
    if (current.backdrop) current.backdrop.style.opacity = `${Math.max(0, 1 - offset / height)}`;
  }

  /** Speed of the last movement, so that going back up before letting go counts. Zero after
   * holding still. */
  function speedAt(time: number): number {
    const last = trail[trail.length - 1];
    if (time - last.time > RECENT) return 0;
    return (last.y - trail[0].y) / Math.max(1, last.time - trail[0].time);
  }

  function end(event: TouchEvent) {
    if (state !== 'dragging') return;
    const speed = speedAt(event.timeStamp);
    // From where the finger came down: a quick flick may be over before the panel has moved
    const distance = trail[trail.length - 1].y - startY;
    const pulled = (distance > FAR && speed > -FAST) || (distance > 24 && speed > FAST);
    if (event.type === 'touchend' && pulled) {
      state = 'idle';
      releaseSpeed.set(node, speed);
      current.close();
      return;
    }
    settle();
  }

  function settle() {
    state = 'idle';
    node.style.transition = `transform ${BACK}`;
    node.style.transform = '';
    if (!current.backdrop) return;
    current.backdrop.style.transition = `opacity ${BACK}`;
    current.backdrop.style.opacity = '';
  }

  node.addEventListener('touchstart', start, { passive: true });
  node.addEventListener('touchmove', move, { passive: false });
  node.addEventListener('touchend', end);
  node.addEventListener('touchcancel', end);

  return {
    update(next: SwipeDownOptions) {
      current = next;
    },
    destroy() {
      node.removeEventListener('touchstart', start);
      node.removeEventListener('touchmove', move);
      node.removeEventListener('touchend', end);
      node.removeEventListener('touchcancel', end);
    }
  };
}
