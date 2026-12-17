import { useEffect, useMemo, useState } from 'react';
import { clients as clientsApi, clientProxyAdapter } from '../services/api';
import ClientDashboard from './ClientDashboard';
import { ago, errorMessage } from '../utils/clientStatus';
import '../styles/Devices.css'; // status-dot styles
import '../styles/ClientDashboard.css';

const REFRESH_MS = 15000;

function dotFor(client) {
  if (!client.enabled) return { cls: 'dot-off', label: 'disabled' };
  if (client.reachable === true) return { cls: 'dot-ok', label: 'reachable' };
  if (client.reachable === false) return { cls: 'dot-bad', label: client.last_error || 'unreachable' };
  return { cls: 'dot-unknown', label: 'not checked yet' };
}

/**
 * Admin "Clients" screen (server Pi): the client Pis from Devices; picking
 * one shows its ClientDashboard through the server's /api/clients proxy.
 */
export default function Clients({ onBack }) {
  const [list, setList] = useState([]);
  const [error, setError] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [selectedId, setSelectedId] = useState(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const data = await clientsApi.list();
        if (!cancelled) {
          setList(Array.isArray(data) ? data : []);
          setError('');
        }
      } catch (err) {
        if (!cancelled) setError(errorMessage(err));
      } finally {
        if (!cancelled) setLoaded(true);
      }
    };
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const adapter = useMemo(
    () => (selectedId === null ? null : clientProxyAdapter(selectedId)),
    [selectedId]
  );
  const selected = list.find((c) => c.id === selectedId);

  if (adapter) {
    return (
      <ClientDashboard
        key={selectedId}
        api={adapter}
        title={selected?.name || 'Client Pi'}
        onBack={() => setSelectedId(null)}
      />
    );
  }

  return (
    <div className="client-dash">
      <header className="client-header">
        <h1>Client Pis</h1>
        <div className="client-header-actions">
          <button className="cd-btn cd-btn-quiet" onClick={onBack}>Back</button>
        </div>
      </header>

      {error && <div className="client-offline" role="alert">{error}</div>}

      <section className="client-card">
        {loaded && list.length === 0 && !error && (
          <p className="muted">
            No client Pis yet. Add one in Devices with role sacn_client (or client).
          </p>
        )}
        <div className="client-list">
          {list.map((c) => {
            const dot = dotFor(c);
            return (
              <button key={c.id} className="client-list-item" onClick={() => setSelectedId(c.id)}>
                <span className={`status-dot ${dot.cls}`} title={dot.label} />
                <span>
                  <strong>{c.name}</strong>
                  <br />
                  <span className="client-list-meta">
                    {c.hostname ? `${c.hostname} (${c.address})` : (c.address || 'no address')} · last heard {ago(c.last_seen)}
                  </span>
                  {!c.has_key && (
                    <>
                      <br />
                      <span className="client-list-warn">
                        No client key set: add it to LSP_CLIENT_KEYS before you can control this Pi
                      </span>
                    </>
                  )}
                  {c.reachable === false && c.enabled && c.last_error && (
                    <>
                      <br />
                      <span className="client-list-warn">{c.last_error}</span>
                    </>
                  )}
                </span>
              </button>
            );
          })}
        </div>
      </section>
    </div>
  );
}
