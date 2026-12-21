import { useEffect, useRef, useState } from 'react';
import ChallengeCard from '../components/ChallengeCard';
import StopButton from '../components/StopButton';
import FieldHeader from '../components/FieldHeader';
import { Banner, Button, Card, EmptyState, ProgressBar, SearchInput, Select } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useInstances } from '../context/InstancesContext';
import { useProgress } from '../context/ProgressContext';
import './Challenges.css';

const eventMessages = {
  not_started: 'The event has not started.',
  paused: 'The event is paused.',
  ended: 'The event has ended.',
};

function ProgressSummary({ solved, total, points, pointsAvailable, rank }) {
  const pct = total ? Math.round(solved / total * 100) : 0;

  return (
    <Card
      accent
      className="challenges-progress"
      title="Your progress"
      actions={<small>{pct}% complete</small>}
    >
      <ProgressBar value={pct} label="Labs completed" />
      <dl className="challenges-progress-stats">
        <div>
          <dt>Solved</dt>
          <dd><strong>{solved}</strong>/{total}</dd>
        </div>
        <div>
          <dt>Points</dt>
          <dd><strong>{points}</strong>/{pointsAvailable}</dd>
        </div>
        <div>
          <dt>Rank</dt>
          <dd><strong>{rank == null ? '—' : `#${rank}`}</strong></dd>
        </div>
      </dl>
    </Card>
  );
}

export default function Challenges() {
  const { user } = useAuth();
  const { instances, stop } = useInstances();
  const {
    challenges, points, rank, totalPointsAvailable, isAdmin, loading, error, status, start,
  } = useProgress();
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState(null);
  const [unsolvedOnly, setUnsolvedOnly] = useState(false);
  const [sort, setSort] = useState('default');
  const [bulkProcessing, setBulkProcessing] = useState(false);
  const [stoppingIds, setStoppingIds] = useState(() => new Set());
  const [actionError, setActionError] = useState('');
  const searchRef = useRef(null);

  useEffect(() => {
    document.title = 'CyberArena | Labs';
  }, []);

  const firstName = user?.first_name;
  const query = search.trim().toLowerCase();
  const filtersActive = search !== '' || category !== null || unsolvedOnly;
  const eventMessage = isAdmin ? null : eventMessages[status];
  const showResults = !loading && !eventMessage;
  const announceResults = showResults && !error;

  const categories = new Map();
  const groups = new Map();
  let solvedCount = 0;
  let catalogPoints = 0;
  let resultCount = 0;
  for (const challenge of challenges) {
    categories.set(challenge.category, (categories.get(challenge.category) ?? 0) + 1);
    catalogPoints += challenge.points;
    if (challenge.solved) solvedCount += 1;

    if (category !== null && challenge.category !== category) continue;
    if (unsolvedOnly && challenge.solved) continue;
    if (query && !challenge.name.toLowerCase().includes(query)
      && !challenge.description?.toLowerCase().includes(query)) continue;

    const groupName = 'Labs';
    if (!groups.has(groupName)) groups.set(groupName, { items: [], availablePoints: 0 });
    const group = groups.get(groupName);
    group.items.push(challenge);
    if (!challenge.solved) group.availablePoints += challenge.points;
    resultCount += 1;
  }

  function clearFilters() {
    setSearch('');
    setCategory(null);
    setUnsolvedOnly(false);
    searchRef.current?.focus();
  }

  async function handleStopInstance(id) {
    setActionError('');
    setStoppingIds(previous => new Set(previous).add(String(id)));
    try {
      await stop(id);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setStoppingIds(previous => {
        const next = new Set(previous);
        next.delete(String(id));
        return next;
      });
    }
  }

  async function handleBulkAction() {
    if (bulkProcessing) return;
    setBulkProcessing(true);
    setActionError('');
    try {
      const results = await Promise.allSettled(
        Object.keys(instances).filter(id => instances[id].status === 'running' && !stoppingIds.has(id)).map(id => stop(id)),
      );
      const failed = results.find(result => result.status === 'rejected');
      if (failed) throw failed.reason;
    } catch (err) {
      setActionError(err.message);
    } finally {
      setBulkProcessing(false);
    }
  }

  const clearFiltersButton = (
    <Button variant="ghost" size="sm" onClick={clearFilters}>Clear filters</Button>
  );

  const nextLab = !isAdmin && showResults && !error
    ? challenges.find(challenge => !challenge.solved && challenge.difficulty?.toLowerCase() === 'easy')
      ?? challenges.find(challenge => !challenge.solved)
    : null;
  const sorts = {
    points: (a, b) => a.points - b.points,
    popular: (a, b) => (b.solves ?? 0) - (a.solves ?? 0),
    name: (a, b) => a.name.localeCompare(b.name),
  };

  return (
    <main className="challenges-page">
      <div className="challenges-hero">
        <FieldHeader className="challenges-intro" index="01" label="Lab directory" title={`Welcome back${firstName ? `, ${firstName}` : ''}`}>
          <p>Choose a Web or Local lab and read its brief. The guide covers setup and your first solve.</p>
          <Button to="/guide" variant="outline">Read the beginner's guide</Button>
        </FieldHeader>

        {isAdmin ? (
          <Banner className="challenges-admin-notice">
            You're signed in as an admin. Flag submissions are test-only and don't score.
          </Banner>
        ) : (
          <ProgressSummary
            solved={solvedCount}
            total={challenges.length}
            points={points}
            pointsAvailable={totalPointsAvailable ?? catalogPoints}
            rank={rank}
          />
        )}
      </div>

      {error && <Banner tone="danger">{error}</Banner>}
      {actionError && <Banner tone="danger">{actionError}</Banner>}

      {nextLab && (
        <aside className="challenges-next" aria-labelledby="next-lab-title">
          <div>
            <p className="field-label">Your next investigation</p>
            <h2 id="next-lab-title">{nextLab.name}</h2>
            <p>{nextLab.category} / {nextLab.points} pts / Unsolved</p>
          </div>
          <Button to={`/labs/${nextLab.id}`} variant="outline">Explore this lab</Button>
        </aside>
      )}

      <Card as="div" className="challenges-filters">
        <SearchInput
          ref={searchRef}
          className="challenges-search"
          label="Search labs"
          placeholder="Search labs"
          value={search}
          onChange={event => setSearch(event.target.value)}
        />
        <div className="challenges-categories" role="group" aria-label="Lab category">
          {[[null, challenges.length], ...categories].map(([name, count]) => (
            <Button
              key={name ?? ''}
              className="challenges-category"
              variant={category === name ? 'primary' : 'outline'}
              aria-pressed={category === name}
              onClick={() => setCategory(name)}
            >
              <span>{name ?? 'All'} <span className="challenges-category-count">{count}</span></span>
            </Button>
          ))}
        </div>
        <label className="challenges-unsolved">
          <input
            type="checkbox"
            checked={unsolvedOnly}
            onChange={event => setUnsolvedOnly(event.target.checked)}
          />
          Unsolved only
        </label>
        <Select label="Sort by" hideLabel value={sort} onChange={event => setSort(event.target.value)}>
          <option value="default">Original order</option><option value="points">Points: low to high</option><option value="popular">Most solved</option><option value="name">Name: A to Z</option>
        </Select>
        {filtersActive && clearFiltersButton}
      </Card>

      <div
        className={filtersActive && announceResults ? 'challenges-result-count' : 'sr-only'}
        role="status"
        aria-live="polite"
      >
        {announceResults && `${resultCount} of ${challenges.length} labs`}
      </div>

      {loading && <Banner>Loading labs…</Banner>}
      {eventMessage && (
        <Banner>
          {eventMessage}
          {status === 'not_started' && start && <> Starts <time dateTime={start}>{new Date(start).toLocaleString()}</time></>}
        </Banner>
      )}
      {announceResults && resultCount === 0 && (
        <Card as="div">
          <EmptyState
            title={filtersActive ? 'No labs match your filters.' : 'No labs yet.'}
            actions={filtersActive ? clearFiltersButton : undefined}
          />
        </Card>
      )}
      {showResults && [...groups].map(([name, { items, availablePoints }], index) => (
        <section className="challenges-group" key={name}>
          <header className="challenges-group-header">
            <h2>{name}</h2>
            <p>{items.length} {items.length === 1 ? 'lab' : 'labs'} · {availablePoints} pts available</p>
          </header>
          <div className="challenges-grid">
            {(sorts[sort] ? [...items].sort(sorts[sort]) : items).map(challenge => (
              <ChallengeCard
                key={challenge.id}
                challenge={challenge}
                running={instances[challenge.id]?.status === 'running'}
                onStop={handleStopInstance}
                stopping={bulkProcessing || stoppingIds.has(String(challenge.id))}
              />
            ))}
            {index === groups.size - 1 && (
              <EmptyState className="challenges-placeholder" title="More labs on the way" dashed>
                New labs show up here as soon as they're published. You'll get a notification too.
              </EmptyState>
            )}
          </div>
        </section>
      ))}

      {!loading && Object.values(instances).some(instance => instance.status === 'running') && (
        <div className="challenges-instance-actions">
          <StopButton
            variant="outline"
            size="sm"
            onClick={handleBulkAction}
            stopping={bulkProcessing}
          >
            Stop all instances
          </StopButton>
        </div>
      )}
    </main>
  );
}
