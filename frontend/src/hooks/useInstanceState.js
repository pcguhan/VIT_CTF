import { useEffect, useRef, useState } from 'react';
import { useInstances } from '../context/InstancesContext';

export function useInstanceState(id) {
  const { instances, deploy, restart, stop, refreshInstances } = useInstances();
  const instance = instances[id];
  const [action, setAction] = useState(null);
  const [actionError, setActionError] = useState('');
  const [countdown, setCountdown] = useState(null);
  const controller = useRef(null);
  useEffect(() => () => controller.current?.abort(), []);
  const waiting = action === 'waiting';

  const running = instance?.status === 'running';
  const starting = instance?.status === 'starting' || action === 'start' || action === 'restart' || waiting;
  const error = actionError || instance?.error_message
    || (instance?.status === 'error' ? 'The challenge instance encountered an error.' : '');
  const expiresAt = running ? instance.expires_at_ms : null;
  const status = starting ? 'starting' : error ? 'error' : running ? 'running' : 'stopped';

  useEffect(() => {
    if (!expiresAt) return;
    const controller = new AbortController();

    function tick() {
      const seconds = Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000));
      setCountdown({ expiresAt, seconds });
      if (seconds === 0) {
        clearInterval(timer);
        refreshInstances(controller.signal).catch(() => {});
      }
    }

    const timer = setInterval(tick, 1000);
    const firstTick = setTimeout(tick, 0);
    return () => {
      clearTimeout(firstTick);
      clearInterval(timer);
      controller.abort();
    };
  }, [expiresAt, refreshInstances]);

  async function run(nextAction, operation) {
    if (action || starting) return;
    setAction(nextAction);
    setActionError('');
    const pending = new AbortController();
    controller.current = pending;
    try {
      for (;;) {
        try {
          await operation(id, { signal: pending.signal });
          break;
        } catch (error) {
          // Retrying restart could destroy a newly started instance: only retry Start.
          if (nextAction !== 'start' || !error.retryAfter) throw error;
          setAction('waiting');
          await new Promise((resolve, reject) => {
            const abort = () => { clearTimeout(timer); reject(new DOMException('Cancelled', 'AbortError')); };
            const timer = setTimeout(() => {
              pending.signal.removeEventListener('abort', abort);
              resolve();
            }, Math.max(1, Math.min(Number(error.retryAfter), 60)) * (1 + Math.random()) * 1000);
            pending.signal.addEventListener('abort', abort, { once: true });
            if (pending.signal.aborted) abort();
          });
        }
      }
    } catch (error) {
      if (error.name !== 'AbortError') setActionError(error.message);
    } finally {
      if (controller.current === pending) {
        controller.current = null;
        setAction(null);
      }
    }
  }

  return {
    status,
    action,
    waiting,
    cancelWait: () => controller.current?.abort(),
    error,
    running,
    connection: instance?.connection_info,
    secondsLeft: countdown && countdown.expiresAt === expiresAt ? countdown.seconds : null,
    start: () => run('start', deploy),
    restart: () => run('restart', restart),
    stop: () => run('stop', stop),
  };
}
