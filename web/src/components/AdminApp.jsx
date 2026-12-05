import { useState, useEffect } from 'react';
import { Routes, Route } from 'react-router';
import Login from './Login';
import Dashboard from './Dashboard';
import { auth, AUTH_EXPIRED_EVENT } from '../services/api';

/**
 * The admin shell, mounted at /admin/*.
 *
 * It owns the login state: signed out shows Login, signed in shows the admin
 * routes. Add admin pages as <Route>s below (paths are relative to /admin).
 */
export default function AdminApp() {
  const [authenticated, setAuthenticated] = useState(false);
  const [loading, setLoading] = useState(true);
  // 'admin' | 'operator' | null (unknown: treated as admin; the API still
  // enforces roles) | undefined (still asking /api/auth/me)
  const [role, setRole] = useState(undefined);

  useEffect(() => {
    // Check if user is already authenticated
    setAuthenticated(auth.isAuthenticated());
    setLoading(false);

    // Any 401 from the API (expired or revoked token) returns to the login screen
    const onExpired = () => setAuthenticated(false);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  // Operators can only manage a client box: don't show them the admin dashboard
  useEffect(() => {
    if (!authenticated) return undefined;
    let cancelled = false;
    setRole(undefined);
    auth.me()
      .then((me) => { if (!cancelled) setRole(me?.role || null); })
      .catch(() => { if (!cancelled) setRole(null); });
    return () => { cancelled = true; };
  }, [authenticated]);

  const handleLogin = () => {
    setRole(undefined);
    setAuthenticated(true);
  };

  const handleLogout = () => {
    auth.logout();
    setAuthenticated(false);
  };

  if (loading || (authenticated && role === undefined)) {
    return <div className="app-loading">Loading...</div>;
  }

  return (
    <div className="app">
      {authenticated && role === 'operator' ? (
        <div className="operator-only">
          <h2>This account can only manage a client box</h2>
          <p>
            Open the client box&apos;s own page instead (for example
            http://piclient.local:8000) and log in there.
          </p>
          <button className="btn btn-secondary" onClick={handleLogout}>Log out</button>
        </div>
      ) : authenticated ? (
        <Routes>
          <Route path="*" element={<Dashboard onLogout={handleLogout} />} />
        </Routes>
      ) : (
        <Login onLogin={handleLogin} />
      )}
    </div>
  );
}
