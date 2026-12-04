import { useCallback, useEffect, useRef, useState } from 'react';
import {
  overallBanner, sortChecks, channelTiles, errorMessage, isUnreachable, actionToast,
  formatDuration, ago
} from '../utils/clientStatus';
import '../styles/ClientDashboard.css';

const POLL_MS = 5000;
const TEST_SECONDS = 10;
const TOAST_MS = 8000;
// After a reboot request: show "restarting" until a check succeeds after
// REBOOT_MIN_MS, or for REBOOT_MAX_MS at most
const REBOOT_MIN_MS = 20000;
const REBOOT_MAX_MS = 180000;

const TEST_PATTERNS = [
  { pattern: 'flash', label: 'Flash all', hint: 'All lights blink on and off together' },
  { pattern: 'step', label: 'One at a time', hint: 'Each light turns on in turn' }
];

/**
 * The client Pi dashboard, for the neighbor who hosts a client box (and for
 * Steve through the admin "Clients" screen).
 *
 * `api` is an adapter with status(), doctor(), restartShow(), stopShow(),
 * startShow(), reboot() and relayTest(body). Locally it calls /api/client/*;
 * on the server it is api.clients.* bound to one client's id.
 *
 * Optional props: `title` (heading), `onBack`, `onPassword` and `onLogout`
 * (header buttons), `children` (shown under the header, e.g. a password form).
 */
export default function ClientDashboard({
  api, title = 'Christmas lights box', onBack, onPassword, onLogout, children
}) {
  const [status, setStatus] = useState(null);
  const [doctor, setDoctor] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [unreachable, setUnreachable] = useState(false);
  const [rebootAt, setRebootAt] = useState(null);
  const rebootRef = useRef(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(null); // label of the running action
  const [toast, setToast] = useState(null);
  const [showOk, setShowOk] = useState(false);
  const [testPicker, setTestPicker] = useState(false);
  const [confirmReboot, setConfirmReboot] = useState(false);
  const mounted = useRef(true);
  const toastTimer = useRef(null);

  const refresh = useCallback(async () => {
    const [s, d] = await Promise.allSettled([api.status(), api.doctor()]);
    if (!mounted.current) return;
    if (s.status === 'fulfilled') setStatus(s.value);
    if (d.status === 'fulfilled') setDoctor(d.value);
    const failed = [s, d].find((r) => r.status === 'rejected');
    setUnreachable(Boolean(failed) && isUnreachable(failed.reason));
    setLoadError(failed ? errorMessage(failed.reason) : '');
    const since = rebootRef.current;
    if (since !== null && (Date.now() - since > REBOOT_MAX_MS
        || (d.status === 'fulfilled' && Date.now() - since > REBOOT_MIN_MS))) {
      rebootRef.current = null;
      setRebootAt(null);
    }
    setLoaded(true);
  }, [api]);

  // Poll every 5 s while the page is visible; stop on unmount
  useEffect(() => {
    mounted.current = true;
    let timer = null;
    const start = () => {
      if (timer === null) timer = setInterval(refresh, POLL_MS);
    };
    const stop = () => {
      if (timer !== null) clearInterval(timer);
      timer = null;
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        refresh();
        start();
      } else {
        stop();
      }
    };
    refresh();
    if (document.visibilityState !== 'hidden') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      mounted.current = false;
      stop();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [refresh]);

  useEffect(() => () => clearTimeout(toastTimer.current), []);

  // Good news fades away; failures stay until closed so they can be read out
  const showToast = (next) => {
    setToast(next);
    clearTimeout(toastTimer.current);
    if (next.tone === 'ok') {
      toastTimer.current = setTimeout(() => {
        if (mounted.current) setToast(null);
      }, TOAST_MS);
    }
  };

  /** Run an action, keep buttons disabled meanwhile, then toast and refresh. */
  const run = async (label, call, toToast) => {
    setBusy(label);
    setToast(null);
    try {
      const result = await call();
      if (mounted.current) showToast(toToast(result));
    } catch (err) {
      if (mounted.current) showToast({ tone: 'fail', text: errorMessage(err) });
    } finally {
      if (mounted.current) {
        setBusy(null);
        refresh();
      }
    }
  };

  const restart = () => run('Restarting the lights program…', () => api.restartShow(),
    (r) => actionToast(r, 'The lights program restarted.'));

  const stopShow = () => run('Stopping the lights program…', () => api.stopShow(),
    (r) => actionToast(r, 'The lights program is stopped.'));

  const startShow = () => run('Starting the lights program…', () => api.startShow(),
    (r) => actionToast(r, 'The lights program is running.'));

  const relayTest = (pattern) => {
    setTestPicker(false);
    run(`Testing the lights (about ${TEST_SECONDS} seconds)…`,
      () => api.relayTest({ pattern, seconds: TEST_SECONDS }),
      (r) => {
        if (r && r.ok) {
          const back = r.start && r.start.ok === false
            ? ' But the lights program did not start again — press "Restart lights program".'
            : ' The show is back on.';
          return { tone: r.start && r.start.ok === false ? 'warn' : 'ok', text: `Test finished.${back}` };
        }
        return { tone: 'fail', text: `The test didn't finish: ${r?.error || 'no reason given'}` };
      });
  };

  const reboot = () => {
    setConfirmReboot(false);
    run('Asking the box to restart…', async () => {
      const result = await api.reboot();
      rebootRef.current = Date.now();
      setRebootAt(rebootRef.current);
      return result;
    }, () => ({ tone: 'ok', text: 'The box is restarting. Give it about 2 minutes.' }));
  };

  const banner = overallBanner(doctor?.overall, {
    rebooting: rebootAt !== null, busy, unreachable
  });
  const { attention, ok } = sortChecks(doctor?.checks);
  const statusFile = status?.status || null;
  const tiles = channelTiles(statusFile);
  const supervisor = status?.supervisor || null;
  const showStopped = supervisor?.state === 'stopped';
  const disabled = busy !== null;

  return (
    <div className="client-dash">
      <header className="client-header">
        <h1>{title}</h1>
        <div className="client-header-actions">
          {onBack && <button className="cd-btn cd-btn-quiet" onClick={onBack}>Back</button>}
          {onPassword && <button className="cd-btn cd-btn-quiet" onClick={onPassword}>Password</button>}
          {onLogout && <button className="cd-btn cd-btn-quiet" onClick={onLogout}>Log out</button>}
        </div>
      </header>

      {children}

      {loadError && !unreachable && rebootAt === null && (
        <div className="client-offline" role="alert">{loadError}</div>
      )}

      <section className={`client-banner tone-${banner.tone}`} aria-live="polite">
        <span className="banner-dot" aria-hidden="true" />
        <div>
          <h2>{banner.title}</h2>
          <p>{banner.subtitle}</p>
        </div>
      </section>

      {busy && (
        <div className="client-busy" role="status">
          <span className="spinner" aria-hidden="true" /> {busy}
        </div>
      )}
      {toast && (
        <div className={`client-toast tone-${toast.tone}`} role="status">
          <span>{toast.text}</span>
          <button className="toast-close" onClick={() => setToast(null)} aria-label="Close">×</button>
        </div>
      )}

      <section className="client-card">
        <h3>What to do</h3>
        <div className="client-actions">
          {showStopped ? (
            <button className="cd-btn cd-btn-primary" disabled={disabled} onClick={startShow}>
              Start lights program
            </button>
          ) : (
            <button className="cd-btn cd-btn-primary" disabled={disabled} onClick={restart}>
              Restart lights program
            </button>
          )}
          <button className="cd-btn" disabled={disabled} onClick={() => setTestPicker((v) => !v)}>
            Test the lights
          </button>
          <button className="cd-btn cd-btn-danger" disabled={disabled} onClick={() => setConfirmReboot(true)}>
            Restart the box
          </button>
        </div>
        {testPicker && !disabled && (
          <div className="test-picker">
            <p>The show pauses for about {TEST_SECONDS} seconds while the lights test, then comes back.</p>
            <div className="client-actions">
              {TEST_PATTERNS.map((t) => (
                <button key={t.pattern} className="cd-btn" onClick={() => relayTest(t.pattern)} title={t.hint}>
                  {t.label}
                  <small>{t.hint}</small>
                </button>
              ))}
              <button className="cd-btn cd-btn-quiet" onClick={() => setTestPicker(false)}>Cancel</button>
            </div>
          </div>
        )}
      </section>

      <section className="client-card">
        <h3>Checks</h3>
        {!doctor && <p className="muted">{loaded ? 'No check results yet.' : 'Checking…'}</p>}
        <ul className="check-list">
          {attention.map((c) => (
            <li key={c.id} className={`check check-${c.status}`}>
              <span className="check-dot" aria-label={c.status === 'fail' ? 'Problem' : 'Warning'} />
              <div>
                <strong>{c.title}</strong>
                <p>{c.summary}</p>
                {c.hint && <p className="check-hint">{c.hint}</p>}
              </div>
            </li>
          ))}
        </ul>
        {ok.length > 0 && (
          <>
            <button className="check-ok-toggle" onClick={() => setShowOk((v) => !v)} aria-expanded={showOk}>
              <span className="check-dot dot-ok" aria-hidden="true" />
              {ok.length} check{ok.length === 1 ? '' : 's'} OK {showOk ? '▲' : '▼'}
            </button>
            {showOk && (
              <ul className="check-list">
                {ok.map((c) => (
                  <li key={c.id} className="check check-ok">
                    <span className="check-dot" aria-label="OK" />
                    <div>
                      <strong>{c.title}</strong>
                      <p>{c.summary}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </section>

      <section className="client-card">
        <h3>Lights</h3>
        {tiles.length === 0 ? (
          <p className="muted">
            {statusFile === null && loaded
              ? "The lights program isn't reporting right now."
              : 'Waiting for the lights program…'}
          </p>
        ) : (
          <div className="light-tiles">
            {tiles.map((t) => (
              <div
                key={t.index}
                className={`light-tile ${t.on === true ? 'is-on' : t.on === false ? 'is-off' : 'is-unknown'} ${t.mismatch ? 'has-mismatch' : ''}`}
              >
                <span className="light-name">{t.label}</span>
                <span className="light-state">{t.on === true ? 'On' : t.on === false ? 'Off' : '—'}</span>
                {t.override && <span className="light-note">{t.override}</span>}
                {t.mismatch && (
                  <span className="light-warn" title="The switch inside the box isn't doing what the show asked">
                    ⚠ Switch is stuck {t.readback ? 'on' : 'off'}
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
        {statusFile?.blacked_out && (
          <p className="muted">No show signal for a while, so the lights are switched off until it comes back.</p>
        )}
      </section>

      <details className="client-card client-details">
        <summary>Details for Steve</summary>
        <dl>
          <dt>Supervisor</dt>
          <dd>
            {supervisor?.state || '—'}
            {supervisor?.supervise ? ' (watchdog on)' : ' (watchdog off)'}
            {supervisor?.gave_up ? ' — gave up restarting' : ''}
          </dd>
          <dt>PIDs</dt>
          <dd>{supervisor?.pids?.length ? supervisor.pids.join(', ') : 'none'}</dd>
          <dt>systemd unit</dt>
          <dd>
            {supervisor?.unit_installed
              ? `${supervisor.unit_state || (supervisor.unit_active ? 'active' : 'inactive')}${supervisor.main_pid ? ` (main PID ${supervisor.main_pid})` : ''}`
              : 'not installed'}
          </dd>
          <dt>Packets</dt>
          <dd>
            {statusFile
              ? `${statusFile.packets_total ?? '—'} total, last ${statusFile.last_packet_age_s == null ? 'never' : `${Number(statusFile.last_packet_age_s).toFixed(1)} s ago`}`
              : 'no status file'}
          </dd>
          {statusFile?.relay_mismatch != null && (
            <>
              <dt>Relay mismatches</dt>
              <dd>{statusFile.relay_mismatch}</dd>
            </>
          )}
          <dt>Host</dt>
          <dd>
            {status?.host?.hostname || '—'}
            {status?.host?.uptime_s != null ? `, up ${formatDuration(status.host.uptime_s)}` : ''}
          </dd>
          {doctor?.generated_at && (
            <>
              <dt>Doctor ran</dt>
              <dd>{ago(doctor.generated_at)}</dd>
            </>
          )}
        </dl>
        <div className="client-actions details-actions">
          <button className="cd-btn cd-btn-quiet" disabled={disabled} onClick={startShow}>Start program</button>
          <button className="cd-btn cd-btn-quiet" disabled={disabled} onClick={stopShow}>Stop program</button>
        </div>
        <h4>Recent actions</h4>
        {supervisor?.actions?.length ? (
          <ul className="action-list">
            {[...supervisor.actions].reverse().slice(0, 10).map((a, i) => (
              <li key={`${a.time}-${i}`}>
                <span className={a.ok ? 'ok-text' : 'fail-text'}>{a.ok ? '✓' : '✗'}</span>{' '}
                {a.action} · {ago(a.time)}
                {a.reason ? ` · ${a.reason}` : ''}
                {a.detail ? ` · ${a.detail}` : ''}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">None yet.</p>
        )}
      </details>

      {confirmReboot && (
        <div className="client-modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="reboot-title">
          <div className="client-modal">
            <h3 id="reboot-title">Restart the box?</h3>
            <p>
              The box turns off and on again. It takes about 2 minutes, and the lights
              stay off until it&apos;s back. Use this if restarting the lights program didn&apos;t help.
            </p>
            <div className="client-actions">
              <button className="cd-btn cd-btn-danger" onClick={reboot}>Yes, restart the box</button>
              <button className="cd-btn cd-btn-quiet" onClick={() => setConfirmReboot(false)}>Cancel</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
