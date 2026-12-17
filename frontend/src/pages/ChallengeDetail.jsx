import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, Download, TriangleAlert } from 'lucide-react';
import { useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import FlagSubmit from '../components/FlagSubmit';
import HintsCard from '../components/HintsCard';
import InstanceCard from '../components/InstanceCard';
import { Banner, Breadcrumbs, Button, Card, Chip, EmptyState } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useInstances } from '../context/InstancesContext';
import { useProgress } from '../context/ProgressContext';
import './ChallengeDetail.css';

const challengesCrumb = { label: 'Challenges', to: '/challenges/' };

function ChallengeHeader({ challenge, files, images }) {
  const { name, category, difficulty, points, description, author, connection_info: connection } = challenge;

  return (
    <Card as="header">
      <div className="challenge-chips">
        {category && <Chip>{category}</Chip>}
        {difficulty && <Chip>{difficulty.toUpperCase()}</Chip>}
        <span className="challenge-muted">{points} points</span>
      </div>
      <h1>{name}</h1>
      {description && <p className="challenge-description">{description}</p>}
      {author && <p className="challenge-muted">By {author}</p>}
      {connection && (
        <p>Connection: <code className="challenge-connection">{/^https?:\/\/\S+$/i.test(connection)
          ? <a href={connection} target="_blank" rel="noreferrer">{connection}</a>
          : connection}</code></p>
      )}
      {images.map(image => (
        <img
          className="challenge-image"
          key={image.id}
          src={image.url}
          alt={image.original_filename}
        />
      ))}
      {files.length > 0 && (
        <ul className="challenge-rows" aria-label="Challenge files">
          {files.map(file => (
            <li className="challenge-row" key={file.id}>
              <div>
                <strong>{file.original_filename}</strong>
                <div className="challenge-muted">{file.size_formatted}</div>
              </div>
              <Button
                variant="icon"
                size="sm"
                href={file.download_url}
                download
                aria-label={`Download ${file.original_filename}`}
              >
                <Download size={16} strokeWidth={1.5} aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function ChallengeStats({ challenge }) {
  const firstBlood = challenge.first_blood;

  return (
    <Card title="At a glance" className="challenge-stats-card" accent>
      <dl className="challenge-stats">
        <div>
          <dt>Points</dt>
          <dd className="challenge-stat-value">{challenge.points}</dd>
        </div>
        <div>
          <dt>Solves</dt>
          <dd className="challenge-stat-value">{challenge.solver_count ?? challenge.solves ?? 0}</dd>
        </div>
        <div className="challenge-first-blood">
          <dt>First blood</dt>
          <dd>
            {firstBlood ? <>{firstBlood.name}{firstBlood.reg_no && <> <small>{firstBlood.reg_no}</small></>}</>
              : <em>Unclaimed — be the first</em>}
          </dd>
        </div>
      </dl>
    </Card>
  );
}

function ChallengeDetailContent({ id }) {
  const { session, user } = useAuth();
  const { refreshInstances } = useInstances();
  const { solves, refreshProgress } = useProgress();
  const [detail, setDetail] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [solveResult, setSolveResult] = useState(null);
  const detailRequest = useRef(0);
  const challengeUrl = `/challenges/${id}`;
  const challengeName = detail?.challenge.name;

  const fetchDetail = useCallback(async (signal) => {
    const request = ++detailRequest.current;
    const data = await apiClient.get(`${challengeUrl}/api`, { signal });
    if (!signal?.aborted && request === detailRequest.current) setDetail(data);
  }, [challengeUrl]);

  useEffect(() => {
    const controller = new AbortController();
    fetchDetail(controller.signal).catch(error => {
      if (!controller.signal.aborted) setLoadError(error.message);
    });
    return () => controller.abort();
  }, [fetchDetail]);

  useEffect(() => {
    if (!challengeName) return;
    const previousTitle = document.title;
    document.title = `CyberArena | ${challengeName}`;
    return () => { document.title = previousTitle; };
  }, [challengeName]);

  async function submitFlag(flag) {
    // The shared client throws away JSON fields on rejected flags, including attempts_remaining.
    const response = await fetch(`${challengeUrl}/submit`, {
      method: 'POST',
      headers: { Accept: 'application/json', 'X-CSRF-Token': session.csrf_token },
      body: new URLSearchParams({ flag }),
    });
    const data = response.headers.get('Content-Type')?.includes('application/json')
      ? await response.json()
      : null;
    const result = {
      ...data,
      success: response.ok && data?.success === true,
      message: data?.message || data?.error || 'The request could not be completed.',
    };

    if (result.success) {
      if (!user.is_admin && !result.test) setSolveResult(result);
      await Promise.allSettled([fetchDetail(), refreshProgress(), refreshInstances()]);
    }

    return result;
  }

  async function unlockHint(hintId) {
    const { content } = await apiClient.post(`/hints/${hintId}/unlock`);
    setDetail(previous => ({
      ...previous,
      hints: previous.hints.map(hint => hint.id === hintId ? { ...hint, content, unlocked: true } : hint),
    }));
    await Promise.allSettled([fetchDetail(), refreshProgress()]);
  }

  const { challenge, files = [], images = [], hints = [] } = detail ?? {};
  const breadcrumbs = [challengesCrumb, { label: challengeName ?? 'Challenge' }];
  const isAdmin = user.is_admin;
  const solved = !isAdmin && Boolean(challenge?.solved || solveResult);
  const solve = solves.find(entry => entry.challenge_id === challenge?.id);
  const firstBlood = solve?.is_first_blood || solveResult?.first_blood;

  return (
    <main className="challenge-detail">
      <Breadcrumbs items={breadcrumbs} />
      {loadError ? (
        <Banner tone="danger" icon={TriangleAlert} title="Could not load challenge">{loadError}</Banner>
      ) : !challenge ? (
        <Card as="div">
          <EmptyState title="Loading challenge…" role="status" />
        </Card>
      ) : (
        <div className="challenge-detail-grid">
          <div className="challenge-detail-column">
            <ChallengeHeader challenge={challenge} files={files} images={images} />
            {challenge.docker_enabled && <InstanceCard challengeId={id} />}

            <div className="challenge-solve-result" aria-live="polite">
              {(solved || (isAdmin && challenge.solution_url)) && (
                <Card
                  className="challenge-solved"
                  title={<><Check size={16} strokeWidth={1.5} aria-hidden="true" /> {isAdmin ? 'Solution preview' : 'Solved'}</>}
                  actions={firstBlood ? <Chip>First blood</Chip> : undefined}
                >
                  {solved && <p>{solve?.points_earned ?? solveResult?.points ?? challenge.points} points earned</p>}
                  {solveResult && (
                    <Banner role="none">
                      {solveResult.message}{solveResult.first_blood && ' First blood!'}
                    </Banner>
                  )}
                  {challenge.solution_url && (
                    <div className="challenge-row">
                      <a href={challenge.solution_url} target="_blank" rel="noopener noreferrer">View solution PDF</a>
                      <Button size="sm" href={challenge.solution_url + '?download=1'} download>
                        <Download size={16} aria-hidden="true" /> Download PDF
                      </Button>
                    </div>
                  )}
                </Card>
              )}
            </div>
            {!solved && <FlagSubmit challenge={challenge} isAdmin={isAdmin} onSubmit={submitFlag} />}

            {challenge.solvers?.length > 0 && (
              <Card title={`Solvers (${challenge.solver_count ?? challenge.solvers.length})`}>
                <ul className="challenge-list">
                  {challenge.solvers.map(solver => (
                    <li key={solver.id}>{solver.name}{solver.reg_no && <> <small>{solver.reg_no}</small></>}</li>
                  ))}
                </ul>
              </Card>
            )}
          </div>
          <aside className="challenge-detail-column" aria-label="Challenge information">
            <ChallengeStats challenge={challenge} />
            {hints.length > 0 && <HintsCard hints={hints} isAdmin={isAdmin} onUnlock={unlockHint} />}
            <Card title="Stuck?" className="challenge-guide">
              <p>The guide walks through how challenges work and how to approach your first solve.</p>
              <a href="/guide">Open the guide</a>
            </Card>
          </aside>
        </div>
      )}
    </main>
  );
}

export default function ChallengeDetail() {
  const { id } = useParams();
  return <ChallengeDetailContent key={id} id={id} />;
}
