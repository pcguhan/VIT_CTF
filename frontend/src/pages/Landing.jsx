import { useEffect, useState, useSyncExternalStore } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { ArrowRight, ArrowUpRight, Globe, Monitor } from 'lucide-react';
import { MagneticButton, ColorModeToggle } from '../components/ui';
import BrandLogo from '../components/BrandLogo';
import { useAuth } from '../context/AuthContext';
import { SignalField } from '../components/SignalField';
import { labFormats } from '../components/labFormats';
import './Landing.css';

const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
const subscribeMotion = callback => {
  motionPreference.addEventListener('change', callback);
  return () => motionPreference.removeEventListener('change', callback);
};
const readMotion = () => motionPreference.matches;
function LabAtlas({ selected, onSelect }) {
  return <>
    <div className="atlas-stations" role="group" aria-label="Explore lab environments">
      {labFormats.map(({ id, name }) => {
        const Icon = id === 'web' ? Globe : Monitor;
        return <button type="button" className={'atlas-station atlas-' + id} key={id}
          aria-pressed={selected === id} aria-controls="atlas-detail" onClick={() => onSelect(id)}>
          <span className="atlas-pin"><Icon size={19} aria-hidden="true" /></span>
          <span>{name}</span>
        </button>;
      })}
    </div>
  </>;
}

export default function Landing() {
  const { user, session } = useAuth();
  const event = session?.event;
  const eventName = event?.name || 'CyberArena';
  const [selected, setSelected] = useState('web');
  const destination = labFormats.find(format => format.id === selected);
  const motionPaused = useSyncExternalStore(subscribeMotion, readMotion);

  useEffect(() => { document.title = eventName + ' | Pentesting labs at VIT Chennai'; }, [eventName]);

  if (user && !user.is_admin) return <Navigate replace to="/guide" />;

  return (
    <main className="ca-landing" data-motion={motionPaused ? 'paused' : 'running'}>
      <SignalField selected={selected} paused={motionPaused} />
      <div className="atlas-scene">
        <LabAtlas selected={selected} onSelect={setSelected} />
        <header className="landing-masthead">
          <BrandLogo />
          <nav aria-label="Appearance">
            <ColorModeToggle compact />
          </nav>
        </header>

        <section className="landing-hero" aria-labelledby="landing-title">
          <div className="landing-intro">
            <p className="landing-event">VIT Chennai's</p>
            <h1 id="landing-title">Pentesting<br /><em>labs</em></h1>
            <div className="landing-actions">
              <MagneticButton paused={motionPaused} to={user ? '/labs/' : '/login'}>Enter the arena <ArrowRight size={18} aria-hidden="true" /></MagneticButton>
              <Link to="/guide">Read the guide <ArrowUpRight size={16} aria-hidden="true" /></Link>
            </div>
          </div>
        </section>
        <div className="atlas-dock">
          <div className="atlas-detail" id="atlas-detail" aria-live="polite">
            <div key={selected}>
              <h2>{destination.name}</h2>
              <p>{destination.detail}</p>
            </div>
            <Link to={destination.link}>{destination.action} <ArrowUpRight size={16} aria-hidden="true" /></Link>
          </div>
          <a className="atlas-vdp-link" href="/vdp">Vulnerability disclosure</a>
        </div>
      </div>
      <footer className="landing-footer">
        <div className="landing-credits"><p><strong>Built by</strong> PC Guhan, Anirudh Reddy, Akshith Mahesh and Kishore Kumar</p><p>Made with assistance from Claude Opus 5.5</p></div>
      </footer>
    </main>
  );
}
