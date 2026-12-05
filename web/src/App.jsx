import { useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router';
import Home from './components/Home';
import AdminApp from './components/AdminApp';
import ClientApp from './components/ClientApp';
import { ADMIN_URL } from './config';
import { system } from './services/api';
import './App.css';

/** Give up on /api/health after this long and show the normal pages. */
const ROLE_TIMEOUT_MS = 3000;

/**
 * True when the admin UI lives on another host (the cloud build sets
 * VITE_ADMIN_URL=https://<admin-host>/admin). Then /admin here only redirects.
 */
function adminIsElsewhere() {
  try {
    return new URL(ADMIN_URL, window.location.href).origin !== window.location.origin;
  } catch {
    return false;
  }
}

function AdminRoute() {
  if (adminIsElsewhere()) {
    window.location.replace(ADMIN_URL);
    return <div className="app-loading">Redirecting...</div>;
  }
  return <AdminApp />;
}

/**
 * This Pi's role from /api/health: 'client', 'server', 'standalone', or
 * 'unknown' when health can't be read in time. The cloud build (public page
 * served from elsewhere) never asks: it is never a client Pi.
 */
function usePiRole() {
  const isCloud = Boolean(import.meta.env.VITE_PUBLIC_API_BASE);
  const [role, setRole] = useState(isCloud ? 'unknown' : null);

  useEffect(() => {
    if (isCloud) return undefined;
    let cancelled = false;
    // After the timeout show the normal pages, but a late answer still counts:
    // a slow client Pi then switches to its dashboard instead of stranding
    // the neighbor on pages it doesn't serve
    const timer = setTimeout(() => {
      if (!cancelled) setRole((current) => current ?? 'unknown');
    }, ROLE_TIMEOUT_MS);
    system.getHealth()
      .then((health) => { if (!cancelled) setRole(health?.role || 'unknown'); })
      .catch(() => { if (!cancelled) setRole((current) => current ?? 'unknown'); });
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [isCloud]);

  return role;
}

/**
 * Routes: / is the public show page (no login), /admin/* the admin UI.
 * On a client Pi every page is the client dashboard (behind login) instead.
 * The API's SPA fallback (api/core/frontend.py) serves index.html for all.
 */
export default function App() {
  const role = usePiRole();

  if (role === null) {
    return <div className="app-loading">Loading...</div>;
  }

  if (role === 'client') {
    return (
      <BrowserRouter>
        <Routes>
          <Route path="*" element={<ClientApp />} />
        </Routes>
      </BrowserRouter>
    );
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/public" element={<Home />} />
        <Route path="/admin/*" element={<AdminRoute />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
