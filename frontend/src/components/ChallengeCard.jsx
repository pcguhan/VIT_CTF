import { useLayoutEffect, useRef } from 'react';
import { Check } from 'lucide-react';
import { Button, Card, Chip } from './ui';
import StopButton from './StopButton';
import './ChallengeCard.css';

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
  const difficultyTone = String(challenge.difficulty || 'easy').toLowerCase() === 'easy' ? 'easy' : 'neutral';
  const author = (challenge.author || '').trim();

  return (
    <Card as="article" className="ca-challenge-card" data-solved={Boolean(challenge.solved)}>
      <header className="ca-card-header">
        <h3 className="ca-card-title">{challenge.name}</h3>
      </header>
      <div className="ca-challenge-card-chips">
        <Chip>{challenge.category}</Chip>
        <Chip tone={difficultyTone}>{difficulty}</Chip>
      </div>

      <p className="ca-challenge-card-description">{challenge.description}</p>
      {author && <p className="ca-challenge-card-author">By {author}</p>}

      <div className="ca-challenge-card-meta">
        <span className="ca-challenge-card-meta-main">
          <span className="ca-challenge-card-solve-state">
            {challenge.solved ? <Check size={13} aria-hidden="true" /> : <span className="ca-challenge-card-unsolved-mark" aria-hidden="true" />}
            {challenge.solved ? 'Solved' : 'Unsolved'}
          </span>
          <span>{challenge.points} pts</span>
        </span>
        <span className="ca-challenge-card-solves">{challenge.solves ?? 0} {(challenge.solves ?? 0) === 1 ? 'solve' : 'solves'}</span>
      </div>

      <footer className="ca-challenge-card-footer" ref={footer}>
        <div className="ca-challenge-card-status">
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
