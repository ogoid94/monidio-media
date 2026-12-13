/**
 * Mouse-tracking 3D tilt with a radial specular glare (docs/UI_REVAMP_SPEC.md §3).
 * Disabled when the user prefers reduced motion.
 */
export interface TiltOptions {
  maxTilt?: number;
  scale?: number;
  perspective?: number;
}

const REST_TRANSITION = 'transform 0.5s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.5s ease';

export function tilt(node: HTMLElement, options: TiltOptions = {}) {
  let maxTilt = options.maxTilt ?? 9;
  let scale = options.scale ?? 1.025;
  let perspective = options.perspective ?? 900;

  const motionQuery =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)')
      : null;

  const touchQuery =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(hover: none), (pointer: coarse)')
      : null;

  node.style.transformStyle = 'preserve-3d';
  node.style.transition = REST_TRANSITION;
  node.style.willChange = 'transform';

  let glareEl = node.querySelector<HTMLElement>('[data-tilt-glare]');
  const ownsGlare = !glareEl;
  if (!glareEl) {
    glareEl = document.createElement('div');
    glareEl.setAttribute('data-tilt-glare', '');
    glareEl.setAttribute('aria-hidden', 'true');
    Object.assign(glareEl.style, {
      position: 'absolute',
      inset: '0',
      pointerEvents: 'none',
      borderRadius: 'inherit',
      opacity: '0',
      transition: 'opacity 0.35s ease',
      zIndex: '20'
    });
    node.appendChild(glareEl);
  }

  function reset() {
    node.style.transition = REST_TRANSITION;
    node.style.transform = `perspective(${perspective}px) rotateX(0deg) rotateY(0deg) scale3d(1, 1, 1)`;
    if (glareEl) glareEl.style.opacity = '0';
  }

  function handleMouseMove(e: MouseEvent) {
    if (motionQuery?.matches || touchQuery?.matches) return;
    const rect = node.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    const centerX = rect.width / 2;
    const centerY = rect.height / 2;

    const rotateX = ((y - centerY) / centerY) * -maxTilt;
    const rotateY = ((x - centerX) / centerX) * maxTilt;

    node.style.transition = 'transform 0.08s ease-out';
    node.style.transform = `perspective(${perspective}px) rotateX(${rotateX.toFixed(2)}deg) rotateY(${rotateY.toFixed(2)}deg) scale3d(${scale}, ${scale}, ${scale})`;

    if (glareEl) {
      const pctX = (x / rect.width) * 100;
      const pctY = (y / rect.height) * 100;
      glareEl.style.opacity = '1';
      glareEl.style.background = `radial-gradient(circle at ${pctX}% ${pctY}%, rgba(255, 255, 255, 0.24) 0%, rgba(255, 255, 255, 0.04) 45%, transparent 70%)`;
    }
  }

  node.addEventListener('mousemove', handleMouseMove);
  node.addEventListener('mouseleave', reset);

  return {
    update(next: TiltOptions = {}) {
      maxTilt = next.maxTilt ?? 9;
      scale = next.scale ?? 1.025;
      perspective = next.perspective ?? 900;
    },
    destroy() {
      node.removeEventListener('mousemove', handleMouseMove);
      node.removeEventListener('mouseleave', reset);
      if (ownsGlare) glareEl?.remove();
    }
  };
}
