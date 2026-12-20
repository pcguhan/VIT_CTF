import { lazy, Suspense, useEffect, useLayoutEffect, useRef } from 'react';
import { BrowserRouter, Routes, Route, Navigate, Outlet, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { InstancesProvider } from './context/InstancesContext';
import { ProgressProvider } from './context/ProgressContext';
import Landing from './pages/Landing';
import Login from './pages/Login';
import Challenges from './pages/Challenges';
import ChallengeDetail from './pages/ChallengeDetail';
import Guide from './pages/Guide';
import NavBar from './components/NavBar';
import Leaderboard from './pages/Leaderboard';
import Profile from './pages/Profile';
import ProfileSettings from './pages/ProfileSettings';
import NotFound from './pages/NotFound';
import { useColorMode } from './lib/colorMode';

const UiKit = import.meta.env.DEV ? lazy(() => import('./pages/UiKit')) : null;

function ProtectedRoute({ children }) {
  const { session, user, error } = useAuth();
  const { pathname, search } = useLocation();
  if (error) return <main className="arena-page"><p role="alert">{error}</p></main>;
  if (!session) return <main className="arena-page"><p role="status">Loading session…</p></main>;
  if (!user) return <Navigate replace to={'/login?next=' + encodeURIComponent(pathname + search)} />;
  return children;
}

function EventAppearance() {
  const { session } = useAuth();
  const event = session?.event;
  const palette = event?.theme === 'neon' ? 'neon' : 'navy';
  const font = event?.font || 'inter';
  useEffect(() => {
    document.documentElement.dataset.palette = palette;
    document.documentElement.dataset.font = font;
  }, [palette, font]);
  return null;
}

function RouteContent() {
  const ref = useRef(null);

  useLayoutEffect(() => {
    const content = ref.current;

    function updateSkipTarget() {
      const main = content.querySelector('main');
      if (main) {
        const wasFocused = document.activeElement === content;
        content.removeAttribute('id');
        content.removeAttribute('role');
        content.removeAttribute('tabindex');
        main.id = 'main-content';
        main.tabIndex = -1;
        if (wasFocused) main.focus({ preventScroll: true });
      } else {
        content.id = 'main-content';
        content.setAttribute('role', 'main');
        content.tabIndex = -1;
      }
    }

    // Route pages own their landmarks and can replace them after loading.
    updateSkipTarget();
    const observer = new MutationObserver(updateSkipTarget);
    observer.observe(content, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  return <div className="ca-route-content" ref={ref}><Outlet /></div>;
}

function ArenaLayout() {
  const { pathname } = useLocation();

  return (
    <AuthProvider>
      <ProgressProvider>
        <InstancesProvider>
          <EventAppearance />
          <a className="ca-skip-link" href="#main-content">Skip to content</a>
          <NavBar />
          <RouteContent key={pathname} />
        </InstancesProvider>
      </ProgressProvider>
    </AuthProvider>
  );
}

export default function App() {
  useColorMode();

  return (
    <BrowserRouter>
      <Routes>
        <Route element={<ArenaLayout />}>
          {UiKit && <Route path="/ui-kit" element={<Suspense><UiKit /></Suspense>} />}
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/guide" element={<Guide />} />
          <Route path="/labs" element={<ProtectedRoute><Challenges /></ProtectedRoute>} />
          <Route path="/labs/:id" element={<ProtectedRoute><ChallengeDetail /></ProtectedRoute>} />
          <Route path="/scoreboard" element={<ProtectedRoute><Leaderboard /></ProtectedRoute>} />
          <Route path="/leaderboard" element={<Navigate replace to="/scoreboard/" />} />
          <Route path="/profile" element={<ProtectedRoute><Profile /></ProtectedRoute>} />
          <Route path="/profile/settings" element={<ProtectedRoute><ProfileSettings /></ProtectedRoute>} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
