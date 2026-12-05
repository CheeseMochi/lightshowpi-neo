import { useEffect, useState } from 'react';
import Login from './Login';
import ClientDashboard from './ClientDashboard';
import ChangePassword from './ChangePassword';
import { auth, localClient, AUTH_EXPIRED_EVENT } from '../services/api';

/**
 * The whole web UI on a client Pi: log in (operator or admin), then the
 * client dashboard for this box. The server's admin pages don't exist on a
 * client, so admins see the same dashboard here.
 */
export default function ClientApp() {
  const [authenticated, setAuthenticated] = useState(() => auth.isAuthenticated());
  const [showPassword, setShowPassword] = useState(false);

  useEffect(() => {
    const onExpired = () => setAuthenticated(false);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  const logout = () => {
    auth.logout();
    setShowPassword(false);
    setAuthenticated(false);
  };

  return (
    <div className="app">
      {authenticated ? (
        <ClientDashboard
          api={localClient}
          onPassword={() => setShowPassword((v) => !v)}
          onLogout={logout}
        >
          {showPassword && <ChangePassword onDone={() => setShowPassword(false)} />}
        </ClientDashboard>
      ) : (
        <Login onLogin={() => setAuthenticated(true)} />
      )}
    </div>
  );
}
