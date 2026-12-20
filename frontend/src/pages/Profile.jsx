import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { Banner, Card, Chip } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useProgress } from '../context/ProgressContext';
import './Profile.css';

function ProfileTime({ value, showTime = false }) {
  if (!value) return '—';

  // The API returns timestamps in UTC, usually without a timezone suffix.
  const timestamp = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + 'Z';
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return '—';

  return <time dateTime={date.toISOString()}>{showTime ? date.toLocaleString() : date.toLocaleDateString('en-GB')}</time>;
}

export default function Profile() {
  const { user } = useAuth();
  const { points, solves, firstBloods, loading, error } = useProgress();
  const details = [
    ['Joined', <ProfileTime value={user.created_at} />],
    ['Score', loading ? '…' : points],
    ['Solves', loading ? '…' : solves.length],
    ['First bloods', loading ? '…' : firstBloods.length],
  ];

  useEffect(() => {
    document.title = 'CyberArena | Profile';
  }, []);

  return (
    <main className="ca-profile operator-profile">
      <header className="ca-profile-heading">
        <h1>{user.public_name}</h1>
        {user.reg_no && <small>{user.reg_no}</small>}
      </header>

      <Card title="Operator profile">
        <dl className="operator-metrics" aria-busy={loading}>
          {details.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
          ))}
        </dl>
      </Card>

      <Card title="Solve history" className="ca-profile-history">
        {error && <Banner tone="danger">{error}</Banner>}
        {loading && <Banner>Loading solve history…</Banner>}
        {!loading && !error && solves.length === 0 && (
          <p className="operator-empty">No labs solved yet.</p>
        )}
        {solves.length > 0 && (
          <table>
            <caption className="sr-only">Solve history</caption>
            <thead>
              <tr>
                <th scope="col">Challenge</th>
                <th scope="col">Category</th>
                <th scope="col">Points at solve</th>
                <th scope="col">Solved</th>
              </tr>
            </thead>
            <tbody>
              {solves.map((solve) => (
                <tr key={solve.challenge_id}>
                  <th scope="row">
                    <div className="ca-profile-challenge">
                      <Link className="ca-link" to={'/labs/' + solve.challenge_id}>{solve.challenge_name}</Link>
                      {solve.is_first_blood && <Chip>First blood</Chip>}
                    </div>
                  </th>
                  <td><Chip>{solve.category || 'Other'}</Chip></td>
                  <td>{solve.points_earned}</td>
                  <td><ProfileTime value={solve.solved_at} showTime /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </main>
  );
}
