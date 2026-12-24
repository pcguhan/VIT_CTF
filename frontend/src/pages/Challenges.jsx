import { useEffect, useRef, useState } from 'react';
import ChallengeCard from '../components/ChallengeCard';
import StopButton from '../components/StopButton';
import FieldHeader from '../components/FieldHeader';
import LabMetroMap from '../components/LabMetroMap';
import LabMapConnections from '../components/LabMapConnections';
import { buildLabTree } from '../lib/labTree';
import { Banner, Button, Card, EmptyState, ProgressBar, SearchInput } from '../components/ui';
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
  const [environment, setEnvironment] = useState(null);
  const [selectedType, setSelectedType] = useState(null);
  const [unsolvedOnly, setUnsolvedOnly] = useState(false);
  const [bulkProcessing, setBulkProcessing] = useState(false);
  const [stoppingIds, setStoppingIds] = useState(() => new Set());
  const [actionError, setActionError] = useState('');
  const searchRef = useRef(null);
  const resultsRef = useRef(null);
  const networkRef = useRef(null);

  useEffect(() => {
    document.title = 'CyberArena | Labs';
  }, []);

  useEffect(() => {
    if (environment !== 'local' && !selectedType) return;
    const frame = requestAnimationFrame(() => resultsRef.current?.scrollIntoView({
      block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    }));
    return () => cancelAnimationFrame(frame);
  }, [environment, selectedType]);

  const firstName = user?.first_name;
  const query = search.trim().toLowerCase();
  const eventMessage = isAdmin ? null : eventMessages[status];
  const showResults = !loading && !eventMessage;
  const announceResults = showResults && !error;

  const tree = buildLabTree(challenges);
  const activeType = tree.types.find(type => type.key === selectedType);
  const showLeaves = environment === 'local' || Boolean(activeType) || Boolean(query);
  const filtersActive = Boolean(query) || (showLeaves && unsolvedOnly);
  const webItems = tree.types.flatMap(type => type.items);
  const scopedItems = environment === 'local' ? tree.local
    : environment === 'web' ? activeType?.items ?? webItems : [...webItems, ...tree.local];
  const matchingIds = new Set(challenges.filter(challenge =>
    !query
      || challenge.name.toLowerCase().includes(query)
      || challenge.description?.toLowerCase().includes(query)
      || challenge.author?.toLowerCase().includes(query),
  ).map(challenge => challenge.id));
  const items = scopedItems.filter(challenge => matchingIds.has(challenge.id)
    && (!showLeaves || !unsolvedOnly || !challenge.solved));
  const solvedCount = challenges.filter(challenge => challenge.solved).length;
  const catalogPoints = challenges.reduce((sum, challenge) => sum + challenge.points, 0);
  const availablePoints = items.reduce((sum, challenge) => sum + (challenge.solved ? 0 : challenge.points), 0);
  const resultCount = items.length;
  const resultTitle = environment === 'local' ? (tree.labels?.local || 'Local labs')
    : activeType?.name ?? 'Matching labs';

  function chooseEnvironment(value) {
    setEnvironment(previous => previous === value ? null : value);
    setSelectedType(null);
  }

  function resetMap() {
    setEnvironment(null);
    setSelectedType(null);
  }

  function clearFilters() {
    setSearch('');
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


  return (
    <main className="challenges-page">
      <div className="challenges-hero">
        <FieldHeader className="challenges-intro" index="01" label="Lab directory" title={`Welcome back${firstName ? `, ${firstName}` : ''}`}>
          <p>Follow the {tree.labels?.web || 'Web labs'} line by topic, or explore the {tree.labels?.local || 'Local labs'}. Choose a route and open a lab when you are ready.</p>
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

      <Card as="div" className="challenges-filters">
        <SearchInput
          ref={searchRef}
          className="challenges-search"
          label="Search labs"
          placeholder="Search labs"
          value={search}
          onChange={event => setSearch(event.target.value)}
        />
        <label className="challenges-unsolved">
          <input
            type="checkbox"
            checked={unsolvedOnly}
            onChange={event => setUnsolvedOnly(event.target.checked)}
          />
          Unsolved only
        </label>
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
      {announceResults && <div className="lab-map-network" ref={networkRef}>
        <LabMetroMap tree={tree} matchingIds={matchingIds} environment={environment}
          selectedType={selectedType} onEnvironmentChange={chooseEnvironment}
          onTypeChange={setSelectedType} />

        <section className="challenges-group lab-map-results" id="lab-map-results" ref={resultsRef}
          aria-labelledby="lab-map-results-title" hidden={!showLeaves}>
          <header className="challenges-group-header">
            <div>
              <h2 id="lab-map-results-title">{resultTitle}</h2>
              <p>{items.length} {items.length === 1 ? 'lab' : 'labs'} · {availablePoints} pts available</p>
            </div>
            {environment && <Button variant="ghost" size="sm" onClick={activeType ? () => setSelectedType(null) : resetMap}>
              {activeType ? 'Back to types' : 'Back to environments'}
            </Button>}
          </header>
          {!showLeaves ? null : resultCount === 0 ? <EmptyState
            title={filtersActive ? 'No labs match your filters.' : environment === 'local' ? `No ${tree.labels?.local || 'Local labs'} yet.` : 'No labs yet.'}
            actions={filtersActive ? clearFiltersButton : undefined}>
            {!filtersActive && 'Published labs will appear on this line when they are available.'}
          </EmptyState> : <div className="challenges-grid">
            {items.map(challenge => (
              <ChallengeCard key={challenge.id} challenge={challenge}
                running={instances[challenge.id]?.status === 'running'}
                onStop={handleStopInstance} stopping={bulkProcessing || stoppingIds.has(String(challenge.id))} />
            ))}
          </div>}
        </section>
        <LabMapConnections containerRef={networkRef} environment={environment}
          selectedType={selectedType} expanded={showLeaves} topicsKey={tree.types.map(type => type.key).join('|')} />
      </div>}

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
