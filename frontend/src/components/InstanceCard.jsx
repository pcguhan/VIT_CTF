import { useState } from 'react';
import { Check, Copy, Play } from 'lucide-react';
import { Banner, Button, Card, Chip } from './ui';
import StopButton from './StopButton';
import { useInstanceState } from '../hooks/useInstanceState';

const statusLabels = {
  stopped: 'Stopped',
  starting: 'Starting',
  error: 'Error',
};

function InstanceConnection({ connection }) {
  const [copyStatus, setCopyStatus] = useState('');
  const copied = copyStatus === 'copied';
  const isLink = /^https?:\/\/\S+$/i.test(connection);

  async function copy() {
    try {
      await navigator.clipboard.writeText(connection);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('error');
    }
  }

  return (
    <div>
      <div className="challenge-instance-connection">
        <code className="challenge-connection">
          {isLink ? <a href={connection} rel="noreferrer" target="_blank">{connection}</a> : connection}
        </code>
        <Button variant="icon" size="sm" aria-label="Copy connection details" onClick={copy}>
          {copied ? <Check size={16} strokeWidth={1.5} aria-hidden="true" /> : <Copy size={16} strokeWidth={1.5} aria-hidden="true" />}
        </Button>
        <span role="status" className="challenge-muted">{copied && 'Copied'}</span>
      </div>
      {copyStatus === 'error' && (
        <Banner tone="danger" className="challenge-instance-error">Could not copy the connection details.</Banner>
      )}
    </div>
  );
}

function formatCountdown(seconds) {
  const minutes = String(Math.floor(seconds / 60)).padStart(2, '0');
  return `${minutes}:${String(seconds % 60).padStart(2, '0')}`;
}

export default function InstanceCard({ challengeId }) {
  const { status, action, error, running, connection, secondsLeft, start, restart, stop, waiting, cancelWait } = useInstanceState(challengeId);
  const starting = status === 'starting';
  const busy = starting || Boolean(action);

  return (
    <Card>
      <header className="ca-card-header challenge-instance-header">
        <h2 className="ca-card-title">Challenge instance</h2>
        {!running && (
          <Chip className="challenge-instance-status" tone="neutral" role="status">
            {statusLabels[status]}
          </Chip>
        )}
        <p className="challenge-muted">Start your own copy of the challenge. It's private to you.</p>
      </header>
      <div className="challenge-instance-well">
        {running ? (
          <>
            <div>
              {connection && <InstanceConnection key={connection} connection={connection} />}
              {secondsLeft != null && (
                <p className="challenge-expiry challenge-muted" role="timer">
                  Expires in {formatCountdown(secondsLeft)}
                </p>
              )}
            </div>
            <div className="challenge-instance-actions">
              <Button variant="outline" onClick={restart} disabled={busy}>
                {action === 'restart' ? 'Restarting…' : 'Restart instance'}
              </Button>
              <StopButton variant="outline" onClick={stop} disabled={busy} stopping={action === 'stop'} />
            </div>
          </>
        ) : (
          <>
            <p className="challenge-muted" role="status">{waiting ? 'All instances are in use. Waiting for a free slot…' : 'Connection details appear once the instance is running'}</p>
            <Button variant="primary" onClick={start} disabled={busy}>
              <Play size={16} strokeWidth={1.5} aria-hidden="true" />
              {starting ? 'Starting…' : 'Start instance'}
            </Button>
            {waiting && <Button variant="outline" onClick={cancelWait}>Stop waiting</Button>}
          </>
        )}
      </div>
      {error && <Banner tone="danger" className="challenge-instance-error">{error}</Banner>}
    </Card>
  );
}
