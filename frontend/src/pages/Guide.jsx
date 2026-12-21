import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Check, Copy, Play } from 'lucide-react';
import { Banner, Button, Card, Chip, ColorModeToggle, Logo, StatusDot } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import FieldHeader from '../components/FieldHeader';
import './Guide.css';

const sections = [
  { id: 'overview', title: 'The lab format', description: 'Briefs, files, and lab targets' },
  { id: 'categories', title: 'Lab categories', description: 'How to open Web and Local labs' },
  { id: 'system-requirements', title: 'System requirements', description: 'What to install before starting a Local lab' },
  { id: 'how-to-play', title: 'How to play', description: 'From account access to a successful submission' },
  { id: 'first-solve', title: 'Your first solve', description: 'A walkthrough for a Docker lab' },
  { id: 'scoring', title: 'Scores & standings', description: 'Lab values, hint costs, and rankings' },
  { id: 'rules', title: 'Rules of engagement', description: 'Work within the scope of each lab' },
  { id: 'contact', title: 'Need a hand?', description: 'Reporting a problem during the event' },
];

const exampleFlag = 'flag{welcome_to_the_arena}';

function useGuideNavigation(pageRef, headerReady, signedIn) {
  const { hash, key } = useLocation();
  const [activeSection, setActiveSection] = useState(sections[0].id);

  useEffect(() => {
    const page = pageRef.current;
    const cards = [...page.querySelectorAll('.guide-section')];
    const anchor = cards.find((card) => `#${card.id}` === hash);
    const shellHeader = signedIn ? document.querySelector('.ca-header') : null;
    let anchorScrollTop;
    let sectionObserver;
    let activationLine;
    let disposed = false;

    function updateActiveSection() {
      if (disposed || !page.isConnected) return;
      // A fragment near the end can land below the activation line when scrolling is capped.
      if (anchor && window.scrollY === anchorScrollTop) {
        setActiveSection(anchor.id);
        return;
      }
      anchorScrollTop = undefined;
      const atEnd = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1;
      const current = atEnd ? cards.at(-1) : cards.findLast((card) => card.getBoundingClientRect().top <= activationLine);
      setActiveSection((current ?? cards[0]).id);
    }

    function observeSections() {
      // A queued resize callback can outlive the guide during route changes.
      if (disposed || !page.isConnected) return;
      const shellPosition = shellHeader && getComputedStyle(shellHeader).position;
      const shellHeight = shellPosition === 'sticky' || shellPosition === 'fixed'
        ? shellHeader.getBoundingClientRect().height
        : 0;
      page.style.setProperty('--guide-shell-offset', `${shellHeight}px`);
      const margin = parseFloat(getComputedStyle(cards[0]).scrollMarginBlockStart);
      if (!Number.isFinite(margin)) return;
      const viewportHeight = Math.max(2, window.innerHeight);
      activationLine = Math.max(1, Math.min(Math.ceil(margin) + 1, viewportHeight - 1));
      const insetBottom = viewportHeight - activationLine;

      // Watch where each card crosses the reading position below the sticky navigation.
      sectionObserver?.disconnect();
      sectionObserver = new IntersectionObserver(updateActiveSection, {
        rootMargin: `-${activationLine - 1}px 0px -${insetBottom}px 0px`,
      });
      cards.forEach((card) => sectionObserver.observe(card));
    }

    observeSections();
    window.addEventListener('resize', observeSections);
    const headerObserver = new ResizeObserver(observeSections);
    if (shellHeader) headerObserver.observe(shellHeader);
    headerObserver.observe(page);
    const endObserver = new IntersectionObserver(updateActiveSection, { threshold: 1 });
    endObserver.observe(page.querySelector('.guide-end'));

    const frame = requestAnimationFrame(() => {
      if (disposed || !page.isConnected || !anchor) return;
      anchor.scrollIntoView({ block: 'start' });
      anchorScrollTop = window.scrollY;
      setActiveSection(anchor.id);
    });

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', observeSections);
      headerObserver.disconnect();
      sectionObserver?.disconnect();
      endObserver.disconnect();
    };
  }, [pageRef, hash, key, headerReady, signedIn]);

  return activeSection;
}

function GuideContents({ activeSection }) {
  const listRef = useRef(null);

  useEffect(() => {
    const list = listRef.current;
    if (list.scrollWidth <= list.clientWidth) return;
    const link = list.querySelector('[aria-current="location"]');
    const listBounds = list.getBoundingClientRect();
    const linkBounds = link.getBoundingClientRect();
    if (linkBounds.left < listBounds.left || linkBounds.right > listBounds.right) {
      list.scrollLeft += linkBounds.left - listBounds.left - (list.clientWidth - linkBounds.width) / 2;
    }
  }, [activeSection]);

  return (
    <Card as="nav" className="guide-toc" aria-label="On this page">
      <p className="guide-toc-title" aria-hidden="true">On this page</p>
      <ul ref={listRef}>
        {sections.map(({ id, title }, index) => (
          <li key={id}>
            <Link to={`#${id}`} aria-current={id === activeSection ? 'location' : undefined}>
              <span className="guide-toc-number" aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>
              <span>{title}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function GuideSection({ index, children }) {
  const { id, title, description } = sections[index];
  return (
    <Card id={id} className="guide-section" aria-labelledby={`${id}-title`}>
      <header className="guide-section-heading">
        <span className="guide-section-number" aria-hidden="true">{String(index + 1).padStart(2, '0')}</span>
        <div>
          <h2 id={`${id}-title`}>{title}</h2>
          <p>{description}</p>
        </div>
      </header>
      <div className="guide-section-body">{children}</div>
    </Card>
  );
}

function GuideLink({ to, children }) {
  return <Link to={to} className="guide-inline-link">{children}</Link>;
}

function PreviewStep({ title, description, children }) {
  return (
    <li>
      <h3>{title}</h3>
      <p>{description}</p>
      <details className="guide-step-example">
        <summary>View example<span className="sr-only">: {title}</span></summary>
        <Card as="div" className="guide-preview">{children}</Card>
      </details>
    </li>
  );
}

function FirstSolve() {
  return (
    <>
      <p>Follow this example with Welcome Web, a fictional 50-point Docker lab.</p>
      <ol className="guide-walkthrough">
        <PreviewStep title="Open the lab" description="In Labs, choose Welcome Web and read its brief.">
          <div className="guide-preview-row">
            <Chip>Web</Chip>
            <span>50 pts</span>
          </div>
          <strong>Welcome Web</strong>
          <div className="guide-preview-row">
            <span className="guide-preview-meta">Live instance</span>
            <Button disabled>Open lab</Button>
          </div>
        </PreviewStep>
        <PreviewStep title="Start your instance" description="In Lab instance, select Start instance to launch your private copy.">
          <div className="guide-preview-row">
            <strong>Lab instance</strong>
            <StatusDot>Stopped</StatusDot>
          </div>
          <div className="guide-preview-well">
            <small>Connection details appear once the instance is running.</small>
            <Button disabled><Play size={16} strokeWidth={1.5} aria-hidden="true" /> Start instance</Button>
          </div>
        </PreviewStep>
        <PreviewStep title="Open the connection" description="When the instance is Running, open the connection link shown on the lab page.">
          <div className="guide-preview-row">
            <strong>Lab instance</strong>
            <StatusDot tone="primary">Running</StatusDot>
          </div>
          <div className="guide-preview-well">
            <code className="guide-connection">https://instance.example</code>
            <Button variant="icon" aria-label="Copy connection" disabled><Copy size={16} strokeWidth={1.5} aria-hidden="true" /></Button>
          </div>
        </PreviewStep>
        <PreviewStep title="Find the flag" description="The practice brief asks you to read the flag displayed in the instance’s welcome panel. Copy the full flag, including its braces.">
          <strong>Welcome Web</strong>
          <div className="guide-preview-well">
            <code>{exampleFlag}</code>
          </div>
        </PreviewStep>
        <PreviewStep title="Paste and submit" description="Return to the lab page, paste the flag into the Flag field, and select Submit flag.">
          <strong>Submit your flag</strong>
          <div className="guide-preview-row guide-flag-row">
            <label>
              Flag
              <input value={exampleFlag} disabled />
            </label>
            <Button disabled>Submit flag</Button>
          </div>
        </PreviewStep>
        <PreviewStep title="See your points" description="A successful submission marks the lab as solved and shows the points you earned.">
          <Banner tone="success" icon={Check} title="Solved" role="note">Flag accepted. You earned 50 points.</Banner>
        </PreviewStep>
      </ol>
    </>
  );
}

function GuideCallToAction({ user }) {
  return (
    <Card accent className="guide-cta" aria-labelledby="guide-cta-title">
      <h2 id="guide-cta-title">Ready to connect?</h2>
      <p>Start with the brief. Take notes. Check the response to each submission.</p>
      <div className="guide-cta-actions">
        <Button to={user ? '/labs/' : '/login'}>
          {user ? 'Open labs' : 'Sign in to the labs'}
        </Button>
        {(!user || user.is_admin) && <Button variant="outline" to="/">Back to home</Button>}
      </div>
    </Card>
  );
}

export default function Guide() {
  const { session, user, error } = useAuth();
  const event = session?.event;
  const headerReady = Boolean(session || error);
  const signedIn = Boolean(user);
  const pageRef = useRef(null);
  const activeSection = useGuideNavigation(pageRef, headerReady, signedIn);
  const eventName = event?.name || 'CyberArena';
  const firstBloodBonus = event?.first_blood_bonus ?? 0;

  useEffect(() => {
    const previousTitle = document.title;
    document.title = `Rules & guide - ${eventName}`;
    return () => { document.title = previousTitle; };
  }, [eventName]);

  return (
    <div className="guide-page" ref={pageRef}>
      {headerReady && !signedIn && (
        <header className="guide-topbar">
          <div className="guide-container guide-topbar-inner">
            <Link to="/" className="guide-wordmark" aria-label="CyberArena home">
              <Logo height={28} />
            </Link>
            <div className="guide-topbar-actions">
              <ColorModeToggle compact />
              <Button to="/login">Sign in</Button>
            </div>
          </div>
        </header>
      )}
      <main className="guide-container guide-main">
        <FieldHeader className="guide-intro" index="00" label="Field guide" title="VIT Chennai pentesting guide"
          actions={signedIn && <Button to="/labs/">Browse labs</Button>}>
          <p>Set up your lab environment, check the scope of a lab and learn how to record a solve.</p>
        </FieldHeader>
        <div className="guide-layout">
          <GuideContents activeSection={activeSection} />
          <div className="guide-sections">
            <GuideSection index={0}>
              <p>Each lab gives you a problem to investigate. Your goal is to find a flag and submit it on the lab page.</p>
              <p>Some labs include downloadable files. Others provide a website, network service, or an isolated container. Read the lab brief for connection details and any limits.</p>
              {!signedIn && <GuideLink to="/labs/">Explore the labs</GuideLink>}
            </GuideSection>
            <GuideSection index={1}>
              <dl className="guide-categories">
                <div><dt>Web</dt><dd>Select <strong>Start instance</strong> on the lab page. When your Docker instance is running, open its connection link. For a static Web lab, use the link or files in the brief.</dd></div>
                <div><dt>Local</dt><dd>Download the ISO from the lab files and boot it in VMware. If the file is an OVA, import it into VMware. If the brief also calls for a Docker instance, start it from the lab page.</dd></div>
              </dl>
            </GuideSection>
            <GuideSection index={2}>
              <p>For Web labs, use a browser with an internet connection. The arena hosts the Docker instance.</p>
              <p>Local labs require VMware. Install <a href="https://support.broadcom.com/group/ecx/productdownloads?freeDownloads=true&amp;subfamily=VMware+Workstation+Pro">VMware Workstation Pro</a> for Windows or Linux, or <a href="https://support.broadcom.com/group/ecx/productdownloads?freeDownloads=true&amp;subfamily=VMware+Fusion">VMware Fusion</a> for a compatible Mac. Sign in to Broadcom to download the installer.</p>
              <p>Check the brief for the required CPU architecture, memory and disk space before downloading the image.</p>
            </GuideSection>
            <GuideSection index={3}>
              <ol className="guide-checklist" role="list">
                <li><strong>Set up your account.</strong><p>Sign in with your VIT Google Workspace account.</p></li>
                <li><strong>Read the brief.</strong><p>Choose a lab, download its files or open its connection, and investigate locally.</p></li>
                <li><strong>Submit the flag.</strong><p>Paste the flag into the lab submission form. The result confirms whether it was accepted and shows any points earned.</p></li>
              </ol>
              <GuideLink to="#rules">Read the event rules</GuideLink>
            </GuideSection>
            <GuideSection index={4}><FirstSolve /></GuideSection>
            <GuideSection index={5}>
              <p>Lab values appear on each lab. Static labs keep their value. Dynamic labs can decrease in value as more participants solve them.</p>
              <p>For dynamic labs, your total reflects the current value of previous solves. Unlocking a paid hint deducts its displayed cost. Check the cost before confirming.</p>
              {firstBloodBonus > 0 && <p>The first participant to solve a lab earns <strong>{firstBloodBonus} bonus {firstBloodBonus === 1 ? 'point' : 'points'}</strong> for first blood.</p>}
              <p>The leaderboard ranks participants and excludes administrators.</p>
              {user && (event?.scoreboard_visible || user.is_admin) && <GuideLink to="/scoreboard/">Open the leaderboard</GuideLink>}
            </GuideSection>
            <GuideSection index={6}>
              <ul className="guide-rules">
                <li><strong>Stay in scope.</strong> Attack only the targets explicitly provided by a lab. Do not attack the event infrastructure.</li>
                <li><strong>Submit your own flags.</strong> Play individually and submit flags you find.</li>
                <li><strong>Respect submission limits.</strong> Do not automate spam submissions. Lab limits and rate limits apply.</li>
                <li><strong>Follow organiser decisions.</strong> Rule violations can lead to penalties or disqualification. The organisers&apos; decisions are final.</li>
              </ul>
            </GuideSection>
            <GuideSection index={7}>
              <p>Contact the organisers through the event&apos;s official communication channel. Include the lab name, what happened, and the time of the issue so they can investigate.</p>
              <p>Event announcements appear in the notification menu when you are signed in.</p>
            </GuideSection>
            <GuideCallToAction user={user} />
          </div>
        </div>
      </main>
      <div className="guide-end" aria-hidden="true" />
    </div>
  );
}
