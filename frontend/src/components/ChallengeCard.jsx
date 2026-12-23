import { useLayoutEffect, useRef } from 'react';
import { Check } from 'lucide-react';
import { Button, Card, Chip, StatusDot } from './ui';
import StopButton from './StopButton';
import './ChallengeCard.css';

function ChallengeStatus({ challenge }) {
  if (challenge.solved) {
    return <StatusDot tone="primary"><Check size={16} strokeWidth={1.5} aria-hidden="true" /> Solved</StatusDot>;
  }

  return null;
}

export default function ChallengeCard({ challenge, running, onStop, stopping }) {
  const footer = useRef(null);
  const openLab = useRef(null);
  useLayoutEffect(() => {
    const source = openLab.current;
    const actions = footer.current;
    const matchWidth = () => actions.style.setProperty('--ca-open-lab-width', `${source.getBoundingClientRect().width}px`);
    matchWidth();
    const observer = new ResizeObserver(matchWidth);
    observer.observe(source);
    return () => observer.disconnect();
  }, []);
  const difficulty = (challenge.difficulty || 'easy').toUpperCase();
  const author = (challenge.author || '').trim();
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
      {author && <p className="ca-challenge-card-author">By {author}</p>}

      <p className="ca-challenge-card-meta">
        {challenge.points} pts{instanceLabel && ` · ${instanceLabel}`} · {challenge.solves ?? 0} solves
      </p>

      <footer className="ca-challenge-card-footer" ref={footer}>
        <div className="ca-challenge-card-status">
          <ChallengeStatus challenge={challenge} />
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
        <Button ref={openLab} to={`/labs/${challenge.id}`} variant="primary">
          Open lab
        </Button>
      </footer>
    </Card>
  );
}
