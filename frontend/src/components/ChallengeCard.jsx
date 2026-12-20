import { Check } from 'lucide-react';
import { Button, Card, Chip, StatusDot } from './ui';
import StopButton from './StopButton';
import './ChallengeCard.css';

function ChallengeStatus({ challenge, running }) {
  if (challenge.solved) {
    return <StatusDot tone="primary"><Check size={16} strokeWidth={1.5} aria-hidden="true" /> Solved</StatusDot>;
  }

  if (running) return <StatusDot tone="primary">Running</StatusDot>;
  return <StatusDot>Not started</StatusDot>;
}

export default function ChallengeCard({ challenge, running, onStop, stopping }) {
  const difficulty = (challenge.difficulty || 'easy').toUpperCase();
  const instanceLabel = challenge.docker_enabled ? 'Live instance' : challenge.has_files ? 'Files' : null;

  return (
    <Card as="article" className="ca-challenge-card">
      <header className="ca-card-header">
        <h3 className="ca-card-title">{challenge.name}</h3>
      </header>
      <div className="ca-challenge-card-chips">
        <Chip>{challenge.category}</Chip>
        <Chip>{difficulty}</Chip>
      </div>

      <p className="ca-challenge-card-description">{challenge.description}</p>

      <p className="ca-challenge-card-meta">
        {challenge.points} pts{instanceLabel && ` · ${instanceLabel}`} · {challenge.solves ?? 0} solves
      </p>

      <footer className="ca-challenge-card-footer">
        <div className="ca-challenge-card-status">
          <ChallengeStatus challenge={challenge} running={running} />
          {running && (
            <StopButton
              size="sm"
              variant="outline"
              aria-label={stopping ? `Stopping instance for ${challenge.name}` : `Stop instance for ${challenge.name}`}
              onClick={() => onStop(challenge.id)}
              stopping={stopping}
            />
          )}
        </div>
        <Button to={`/labs/${challenge.id}`} variant="primary">
          Open challenge
        </Button>
      </footer>
    </Card>
  );
}
