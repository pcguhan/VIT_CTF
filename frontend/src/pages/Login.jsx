import { useEffect } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { Banner, Button, Card, ColorModeToggle, GoogleLogo } from '../components/ui';
import BrandLogo from '../components/BrandLogo';
import { useAuth } from '../context/AuthContext';
import './Login.css';

export default function Login() {
  const { session, user, error } = useAuth();
  const [params] = useSearchParams();
  const next = params.get('next');

  useEffect(() => {
    document.title = 'CyberArena | Sign in';
  }, []);

  if (user) return <Navigate replace to={user.is_admin ? '/labs/' : '/guide'} />;

  return (
    <main className="ca-login">
      <div className="ca-login-mode"><ColorModeToggle compact /></div>
      <Card accent className="ca-login-card" aria-labelledby="sign-in-title">
        <BrandLogo className="ca-login-logo" />
        <h1 id="sign-in-title">Sign in</h1>
        <p>Use your VIT Google Workspace account ending in <strong>@vitstudent.ac.in</strong> or <strong>@vit.ac.in</strong>.</p>

        {session?.messages?.map(([category, message], index) => (
          <Banner key={index} tone={category === 'error' ? 'danger' : 'neutral'}>{message}</Banner>
        ))}
        {error && <Banner tone="danger">{error}</Banner>}
        {!session && !error && <Banner>Checking sign-in availability…</Banner>}
        {session?.google_enabled && (
          <Button className="ca-google-button" href={'/auth/google' + (next ? '?next=' + encodeURIComponent(next) : '')}>
            <GoogleLogo />
            Continue with Google
          </Button>
        )}
        {session && !session.google_enabled && (
          <Banner>Google sign-in is unavailable. Contact an event administrator.</Banner>
        )}

        <Link className="ca-link ca-login-home" to="/">Back to home</Link>
      </Card>
    </main>
  );
}
