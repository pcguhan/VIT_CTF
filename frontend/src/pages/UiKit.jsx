import { useState } from 'react';
import StopButton from '../components/StopButton';
import { Check, Lock, RefreshCw } from 'lucide-react';
import {
  Avatar, Banner, BrandMark, Breadcrumbs, Button, Card, Chip, ColorModeToggle, ConfirmDialog,
  EmptyState, Logo, ProgressBar, SearchInput, Select, StatusDot,
} from '../components/ui';

const categories = ['Crypto', 'Web', 'Pwn', 'Forensics', 'Reverse', 'Misc', 'OSINT', 'Other'];

export default function UiKit() {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogResult, setDialogResult] = useState('');

  function closeDialog(result) {
    setDialogOpen(false);
    setDialogResult(result);
  }

  return (
    <main className="ca-ui-kit">
      <div className="ca-ui-kit-content">
        <header className="ca-ui-kit-heading">
          <h1>UI kit</h1>
          <div className="ca-ui-kit-row">
            <ColorModeToggle />
            <ColorModeToggle compact />
          </div>
        </header>

        <Breadcrumbs items={[{ label: 'CyberArena', to: '/' }, { label: 'UI kit' }]} />

        <div className="ca-ui-kit-grid">
          <Card title="Brand">
            <div className="ca-ui-kit-row">
              <Logo height={44} />
              <BrandMark height={32} />
            </div>
          </Card>

          <Card title="Buttons" accent>
            <div className="ca-ui-kit-row">
              <Button>Submit flag</Button>
              <Button variant="outline" to="/guide">Read the guide</Button>
              <Button variant="ghost" size="sm">View details</Button>
              <StopButton size="sm" />
              <Button variant="icon" aria-label="Refresh"><RefreshCw size={16} aria-hidden="true" /></Button>
              <Button disabled>Unavailable</Button>
            </div>
          </Card>

          <Card title="Your progress" accent actions={<small className="ca-ui-kit-muted">40% complete</small>}>
            <div className="ca-ui-kit-stack">
              <ProgressBar value={2} max={5} label="Challenges solved" />
              <div className="ca-ui-kit-row">
                <Avatar name="Avery Reddy" />
                <strong>Avery Reddy</strong>
                <Chip tone="primary">You</Chip>
                <StatusDot tone="primary">Running</StatusDot>
                <StatusDot>Stopped</StatusDot>
              </div>
            </div>
          </Card>

          <Card title="Chips and categories">
            <div className="ca-ui-kit-stack">
              <div className="ca-ui-kit-row">
                {categories.map((category) => (
                  <Chip key={category}>{category}</Chip>
                ))}
              </div>
              <div className="ca-ui-kit-row">
                <Chip>Easy</Chip>
                <Chip tone="primary" icon={Check}>Solved</Chip>
                <Chip icon={Lock}>Locked</Chip>
                <span className="ca-ui-kit-muted">50 pts</span>
              </div>
            </div>
          </Card>

          <Card title="Filters and confirmation">
            <div className="ca-ui-kit-stack">
              <SearchInput label="Search labs" placeholder="Search labs" />
              <Select label="Show" defaultValue="top">
                <option value="top">Top 100</option>
                <option value="near">Near my rank</option>
              </Select>
              <div className="ca-ui-kit-row">
                <Button variant="outline" onClick={() => setDialogOpen(true)}>Unlock hint</Button>
                <span className="ca-ui-kit-muted" role="status">{dialogResult}</span>
              </div>
            </div>
            <ConfirmDialog
              open={dialogOpen}
              title="Unlock this hint?"
              confirmLabel="Unlock"
              onConfirm={() => closeDialog('Hint unlocked.')}
              onCancel={() => closeDialog('Hint remains locked.')}
            >
              Unlocking this hint costs 10 points.
            </ConfirmDialog>
          </Card>

          <Card title="Banners" className="ca-ui-kit-stack">
            <Banner title="Leaderboard frozen">Rankings will update after the event.</Banner>
            <Banner icon={Check}>Flag accepted.</Banner>
            <Banner
              tone="danger"
              title="Instance failed to start"
              actions={<Button size="sm" variant="outline">Retry</Button>}
            >
              Try starting the instance again.
            </Banner>
          </Card>
        </div>

        <EmptyState title="More labs on the way" dashed>
          New labs show up here as soon as they’re published.
        </EmptyState>
      </div>
    </main>
  );
}
