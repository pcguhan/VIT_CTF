import { useEffect } from 'react';
import { Button, Card } from '../components/ui';
import './NotFound.css';

export default function NotFound() {
  useEffect(() => {
    document.title = 'CyberArena | Page not found';
  }, []);

  return (
    <main className="ca-not-found">
      <Card as="div">
        <h1>Page not found</h1>
        <Button to="/labs/">Back to labs</Button>
      </Card>
    </main>
  );
}
