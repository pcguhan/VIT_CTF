import { useEffect, useRef } from 'react';
import { Button } from './Button';

export function MagneticButton({ paused = false, children, ...props }) {
  const field = useRef(null);
  const button = useRef(null);

  useEffect(() => {
    const area = field.current;
    const target = button.current;
    if (paused) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)');

    function reset() {
      target.style.removeProperty('--ca-magnet-x');
      target.style.removeProperty('--ca-magnet-y');
    }
    function move(event) {
      if (event.pointerType !== 'mouse' || reducedMotion.matches || !finePointer.matches) {
        reset();
        return;
      }
      // Measure the stationary field so the moving button cannot chase itself.
      const bounds = area.getBoundingClientRect();
      const x = Math.max(-10, Math.min(10, (event.clientX - bounds.left - bounds.width / 2) * .14));
      const y = Math.max(-7, Math.min(7, (event.clientY - bounds.top - bounds.height / 2) * .2));
      target.style.setProperty('--ca-magnet-x', `${x}px`);
      target.style.setProperty('--ca-magnet-y', `${y}px`);
    }

    area.addEventListener('pointermove', move);
    area.addEventListener('pointerleave', reset);
    area.addEventListener('pointercancel', reset);
    window.addEventListener('blur', reset);
    reducedMotion.addEventListener('change', reset);
    finePointer.addEventListener('change', reset);
    return () => {
      reset();
      area.removeEventListener('pointermove', move);
      area.removeEventListener('pointerleave', reset);
      area.removeEventListener('pointercancel', reset);
      window.removeEventListener('blur', reset);
      reducedMotion.removeEventListener('change', reset);
      finePointer.removeEventListener('change', reset);
    };
  }, [paused]);

  return (
    <span className="ca-magnetic-field" ref={field}>
      <Button {...props} ref={button}>{children}</Button>
    </span>
  );
}
