import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import { apiClient } from '../api/client';
import { live } from '../api/live';
import { Avatar, Banner, Button, Card, Chip, Select } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import FieldHeader from '../components/FieldHeader';
import './Leaderboard.css';

const refreshEvents = ['scoreboard_update', 'scoreboard_freeze', 'scoreboard_visibility', 'connect'];
const updatedTime = new Intl.DateTimeFormat('en-US', {
  hour: 'numeric',
  minute: '2-digit',
  second: '2-digit',
  hour12: true,
});

function YourStanding({ row }) {
  const name = row.public_name;
  return (
    <section className="leaderboard-standing">
      <div className="leaderboard-standing-person">
        <span className="leaderboard-standing-rank">#{row.rank}</span>
        <Avatar name={name} avatarUrl={row.avatar_url} />
        <div>
          <h2>Your standing</h2>
          <strong>{name}</strong>
          {row.reg_no && <small>{row.reg_no}</small>}
        </div>
      </div>
      <dl className="leaderboard-standing-stats">
        <div><dt>Score</dt><dd>{row.score}</dd></div>
        <div><dt>Solves</dt><dd>{row.solves}</dd></div>
        <div><dt>First bloods</dt><dd>{row.first_bloods}</dd></div>
      </dl>
    </section>
  );
}

function StandingsTable({ rows, userId }) {
  return (
    <div className="leaderboard-table-scroll" tabIndex={0} role="region" aria-label="Standings table">
      <table className="leaderboard-table">
        <caption className="sr-only">Individual standings</caption>
        <thead>
          <tr>
            <th scope="col">Rank</th>
            <th scope="col">Participant</th>
            <th scope="col" className="leaderboard-score">Score</th>
            <th scope="col" className="leaderboard-number">Solves</th>
            <th scope="col" className="leaderboard-number">First bloods</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(row => {
            const name = row.public_name;
            const isCurrentUser = row.id === userId;

            return (
              <tr key={row.id} className={isCurrentUser ? 'leaderboard-own-row' : undefined}>
                <td>{Number(row.rank) === 1 ? <strong>{row.rank}</strong> : row.rank}</td>
                <th scope="row">
                  <div className="leaderboard-participant">
                    <Avatar name={name} avatarUrl={row.avatar_url} />
                    <div>
                      <div className="leaderboard-participant-name">
                        <span>{name}</span>
                        {isCurrentUser && <Chip tone="primary">You</Chip>}
                      </div>
                      {row.reg_no && <small>{row.reg_no}</small>}
                    </div>
                  </div>
                </th>
                <td className="leaderboard-score">{row.score}</td>
                <td className="leaderboard-number">{row.solves}</td>
                <td className="leaderboard-number">{row.first_bloods}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function LeadingParticipants({ rows }) {
  const leadingScore = rows[0]?.score ?? 0;
  return (
    <section className="leaderboard-leaders" aria-label="Leading participants">
      {rows.slice(0, 3).map(row => (
        <article key={row.id}>
          <span className="field-label">Rank {row.rank}</span>
          <strong>{row.public_name}</strong>
          <div>
            <span>{row.score} pts</span>
            <small>{row.solves} {row.solves === 1 ? 'solve' : 'solves'}</small>
          </div>
          <div className="leaderboard-score-track" aria-hidden="true">
            <span style={{ inlineSize: `${Math.max(0, Math.min(100, leadingScore > 0 ? row.score / leadingScore * 100 : 0))}%` }} />
          </div>
        </article>
      ))}
    </section>
  );
}

export default function Leaderboard() {
  const { user } = useAuth();
  const [standings, setStandings] = useState(null);
  const [error, setError] = useState('');
  const [view, setView] = useState('top');
  const [updated, setUpdated] = useState(null);
  const [loading, setLoading] = useState(true);
  const activeRequest = useRef(null);

  const load = useCallback(() => {
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    const { signal } = controller;

    return apiClient.get('/scoreboard/api/view', { signal })
      .then(data => {
        if (signal.aborted) return;
        setStandings(data);
        setError('');
        setUpdated(new Date());
      })
      .catch(err => {
        if (!signal.aborted && err.name !== 'AbortError') setError(err.message);
      })
      .finally(() => {
        if (!signal.aborted) {
          activeRequest.current = null;
          setLoading(false);
        }
      });
  }, []);

  const refresh = useCallback(() => {
    setLoading(true);
    void load();
  }, [load]);

  useEffect(() => {
    document.title = 'CyberArena | Leaderboard';
    refreshEvents.forEach(event => live.on(event, refresh));
    void load();
    const timer = setInterval(refresh, 30000);
    return () => {
      clearInterval(timer);
      refreshEvents.forEach(event => live.off(event, refresh));
      activeRequest.current?.abort();
    };
  }, [load, refresh]);

  const canShowStandings = standings?.visible && (standings.started || user.is_admin);
  const rows = canShowStandings ? (view === 'nearby' ? standings.nearby : standings.rows) ?? [] : [];
  const me = standings?.me === undefined
    ? standings?.rows?.find(row => row.id === user.id) ?? standings?.nearby?.find(row => row.id === user.id)
    : standings.me;

  return (
    <main className="leaderboard-page">
      <FieldHeader index="03" label="The standings" title="Leaderboard" actions={<div className="leaderboard-controls">
          <Select label="Show" value={view} onChange={event => setView(event.target.value)}>
            <option value="top">Top 100</option>
            <option value="nearby">Near my rank</option>
          </Select>
          <Button variant="outline" onClick={refresh}>
            <RefreshCw size={16} strokeWidth={1.5} className={loading ? 'leaderboard-refreshing' : undefined} aria-hidden="true" />
            Refresh
          </Button>
        </div>}><p>Every solve moves the field. See where your investigations take you.</p></FieldHeader>

      {canShowStandings && standings.rows?.length > 0 && <LeadingParticipants rows={standings.rows} />}

      {canShowStandings && !user.is_admin && me && <YourStanding row={me} />}

      <Card
        className="leaderboard-card"
        title="Individual standings"
        actions={updated && (
          <small className="leaderboard-updated">
            Updated <time dateTime={updated.toISOString()}>{updatedTime.format(updated).toLowerCase()}</time>
          </small>
        )}
      >
        <div className="leaderboard-notices">
          {error && <Banner tone="danger">{error}</Banner>}
          {!standings && loading && <p role="status">Loading standings…</p>}
          {standings && !standings.visible && <Banner>Standings are currently hidden.</Banner>}
          {standings && !standings.started && <Banner>The event has not started.</Banner>}
          {standings?.frozen_at && (
            <Banner tone="info">
              Standings frozen since {new Date(standings.frozen_at).toLocaleString()}
              {user.is_admin && ' · Admins see live scores'}
            </Banner>
          )}
          {canShowStandings && rows.length === 0 && <p role="status">No scores in this view.</p>}
        </div>
        {rows.length > 0 && <StandingsTable rows={rows} userId={user.id} />}
        {rows.length > 0 && rows.every(row => row.score === 0) && (
          <footer className="leaderboard-zero-scores">
            <strong>Everyone starts at zero</strong>
            <p>Solve a lab to climb the board. <Link to="/labs/">Browse labs</Link></p>
          </footer>
        )}
      </Card>
    </main>
  );
}
