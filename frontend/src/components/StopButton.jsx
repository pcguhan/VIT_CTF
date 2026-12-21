import { useEffect, useLayoutEffect, useRef } from 'react';
import { Button } from './ui';
import { attachHoldToConfirm } from '../../../static/js/hold-to-confirm';

export default function StopButton({ stopping, disabled, onClick, className = '', children = 'Stop', ...props }) {
  const button = useRef(null);
  const confirm = useRef(onClick);
  useLayoutEffect(() => { confirm.current = onClick; }, [onClick]);
  useEffect(() => {
    if (disabled || stopping) return;
    return attachHoldToConfirm(button.current, () => confirm.current?.());
  }, [disabled, stopping]);

  return (
    <Button
      {...props}
      variant="hold"
      ref={button}
      className={`ca-stop-button ${className}`.trim()}
      disabled={disabled || stopping}
      aria-busy={stopping}
      aria-description="Hold for 1.2 seconds to confirm. Use the mouse, touch, Space or Enter. Release to cancel."
    >
      {stopping && <span className="ca-button-spinner" aria-hidden="true" />}
      <span className="ca-stop-label">
        <span className="ca-stop-action">{stopping ? 'Stopping...' : children}</span>
        {!stopping && <span className="ca-hold-hint" aria-hidden="true">Hold to confirm</span>}
      </span>
    </Button>
  );
}
