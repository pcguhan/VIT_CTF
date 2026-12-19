import { useEffect } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { ArrowRight, ArrowUpRight, BookOpen, Globe2, HardDrive } from 'lucide-react';
import { Button, ColorModeToggle, Logo } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import Summit from './Summit';
import './Landing.css';

const formats = [
  { name: 'Web', icon: Globe2, href: '/guide#categories',
    summary: 'Launch a private instance and open the challenge in your browser.' },
  { name: 'Local', icon: HardDrive, href: '/guide#system-requirements',
    summary: 'Download the challenge image and run it on your machine with VMware.' },
];

export default function Landing() {
  const { user, session } = useAuth();
  const event = session?.event;
  const eventName = event?.name || 'CyberArena';
  useEffect(() => {
    document.title = eventName + ' | Pentesting labs at VIT Chennai';
  }, [eventName]);

  if (user && !user.is_admin) return <Navigate replace to="/guide" />;

  return (
    <main className="ca-landing">
      <header className="landing-masthead">
        <Logo height="clamp(23px, 3vw, 29px)" />
        <nav aria-label="Event navigation">
          <a href="#formats">Challenge formats</a>
          <Link to="/guide#rules">Rules</Link>
          <ColorModeToggle compact />
        </nav>
      </header>

      <section className="landing-hero" aria-labelledby="landing-title">
        <div className="landing-intro">
          <p className="landing-event">VIT Chennai{event?.subtitle && ' / ' + event.subtitle}</p>
          <h1 id="landing-title">Pentesting<br /><em>labs.</em></h1>
          <p className="landing-summary">
            {event?.description || 'Practice penetration testing in Web and Local labs at VIT Chennai.'}
          </p>
          <div className="landing-actions">
            <Button to={user ? '/challenges/' : '/login'}>Enter the arena <ArrowRight size={18} aria-hidden="true" /></Button>
            <Link to="/guide"><BookOpen size={17} aria-hidden="true" /> Read the guide</Link>
          </div>
        </div>
        <Summit />
      </section>

      <section id="formats" className="landing-formats" aria-labelledby="formats-heading">
        <h2 id="formats-heading">Challenge formats</h2>
        <div className="landing-format-list">
          {formats.map(({ name, icon: Icon, href, summary }) => (
            <Link className="landing-format" to={href} key={name}>
              <Icon size={27} aria-hidden="true" />
              <div><h3>{name}</h3><p>{summary}</p></div>
              <ArrowUpRight className="landing-format-arrow" size={20} aria-hidden="true" />
            </Link>
          ))}
        </div>
      </section>

      <footer className="landing-credits" aria-label="Credits">
        <p><strong>Built by</strong> PC Guhan, Anirudh Reddy, Akshith Mahesh and Kishore Kumar</p>
        <p>Made with assistance from Claude Opus 5.5</p>
      </footer>
    </main>
  );
}
