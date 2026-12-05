/**
 * Pure helpers for the client Pi dashboard (ClientDashboard.jsx): the
 * overall banner, the doctor check ordering, the per-channel light tiles and
 * plain-English messages. Kept free of React so they stay easy to check.
 */

const BANNERS = {
  ok: {
    tone: 'ok',
    title: 'Everything looks good',
    subtitle: 'The lights are getting the show and doing what they should.'
  },
  warn: {
    tone: 'warn',
    title: 'Something needs a look',
    subtitle: 'The lights may still work, but one thing below is not quite right.'
  },
  fail: {
    tone: 'fail',
    title: 'The lights need help',
    subtitle: 'Something below is stopping the lights. Try the suggestion next to it.'
  }
};

const UNKNOWN_BANNER = {
  tone: 'unknown',
  title: 'Checking the box…',
  subtitle: 'This takes a few seconds.'
};

const UNREACHABLE_BANNER = {
  tone: 'fail',
  title: "Can't reach the box",
  subtitle: "Check it's plugged in and on Wi-Fi. This page keeps trying."
};

const REBOOTING_BANNER = {
  tone: 'busy',
  title: 'The box is restarting',
  subtitle: 'This takes about 2 minutes. The lights are off until it is back.'
};

/**
 * doctor.overall ("ok" | "warn" | "fail") -> {tone, title, subtitle}.
 *
 * `state` overrides the doctor result, in this order:
 * - `rebooting`: a reboot was asked for and the box isn't back yet
 * - `busy`: an action is running (its label); the show may be stopped on purpose
 * - `unreachable`: the last check couldn't reach the box (504 / network error)
 */
export function overallBanner(overall, state = {}) {
  if (state.rebooting) return REBOOTING_BANNER;
  if (state.busy) return { tone: 'busy', title: 'Working on it…', subtitle: state.busy };
  if (state.unreachable) return UNREACHABLE_BANNER;
  return BANNERS[overall] || UNKNOWN_BANNER;
}

/** True when an error means the box (or this page's own API) didn't answer. */
export function isUnreachable(err) {
  return err?.status === 504 || err?.status === 0;
}

const CHECK_ORDER = { fail: 0, warn: 1 };

/**
 * Split doctor checks into the ones needing attention (fail first, then
 * warn, original order kept within each) and the ones that are fine.
 * Skipped checks are dropped: they don't apply to this box.
 */
export function sortChecks(checks) {
  const list = Array.isArray(checks) ? checks : [];
  const attention = list
    .map((check, index) => ({ check, index }))
    .filter(({ check }) => check.status in CHECK_ORDER)
    .sort((a, b) => (CHECK_ORDER[a.check.status] - CHECK_ORDER[b.check.status]) || (a.index - b.index))
    .map(({ check }) => check);
  const ok = list.filter((check) => check.status === 'ok');
  return { attention, ok };
}

/**
 * One tile per channel from the client status file (the `status` field of
 * GET /api/client/status). Returns [] when there is no status file.
 *
 * Each tile: {index, label, on (true/false/null = unknown), readback
 * (true/false/null), mismatch (readback disagrees with expected), override}.
 */
export function channelTiles(statusFile) {
  if (!statusFile) return [];
  const expected = Array.isArray(statusFile.expected) ? statusFile.expected : [];
  const levels = Array.isArray(statusFile.channel_levels) ? statusFile.channel_levels : [];
  const readback = Array.isArray(statusFile.relay_readback) ? statusFile.relay_readback : null;
  const overrides = statusFile.overrides || {};
  const count = Math.max(expected.length, levels.length);
  const tiles = [];
  for (let i = 0; i < count; i += 1) {
    let on = expected[i];
    if (on === undefined || on === null) {
      const level = levels[i];
      on = typeof level === 'number' ? level > 0.5 : null;
    }
    const got = readback && readback[i] !== null && readback[i] !== undefined
      ? Boolean(readback[i]) : null;
    const number = i + 1;
    let override = null;
    if ((overrides.always_on || []).includes(number)) override = 'Always on';
    else if ((overrides.always_off || []).includes(number)) override = 'Always off';
    tiles.push({
      index: i,
      label: `Light ${number}`,
      on,
      readback: got,
      mismatch: got !== null && on !== null && got !== on,
      override
    });
  }
  return tiles;
}

/**
 * A friendly message for a failed request. Proxy 504 means the client box
 * didn't answer; status 0 is a network error reaching this page's own API.
 */
export function errorMessage(err) {
  const status = err?.status;
  if (isUnreachable(err)) {
    return "Can't reach the box right now — check it's plugged in and on Wi-Fi.";
  }
  const message = err?.message || '';
  if (status === 502 && /key/i.test(message)) {
    return "The box didn't accept the main Pi's key. Ask Steve to check the client keys.";
  }
  if (status === 409 && /no key/i.test(message)) {
    return 'No key is set up for this box yet. Ask Steve to add one.';
  }
  if (status === 409 && /already running/i.test(message)) {
    return 'A light test is already running. Try again in a minute.';
  }
  if (status === 403) return "This account isn't allowed to do that.";
  return message || 'Something went wrong.';
}

/**
 * Toast for a show action result ({ok, detail, reason}). HTTP 200 does not
 * mean it worked: `ok` says whether it did.
 */
export function actionToast(result, successText) {
  if (result && result.ok) return { tone: 'ok', text: successText };
  const why = result?.detail || result?.reason || 'no reason given';
  return { tone: 'fail', text: `That didn't work: ${why}` };
}

/** "3d 4h", "2h 5m", "7m" from seconds; '' when unknown. */
export function formatDuration(seconds) {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return '';
  const s = Math.max(0, Number(seconds));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${Math.round(s)}s`;
}

/** "5s ago" / "3m ago" / a date from an ISO time or epoch seconds; 'never' when missing. */
export function ago(when) {
  if (when === null || when === undefined || when === '') return 'never';
  const t = typeof when === 'number' ? when * 1000 : new Date(when).getTime();
  if (Number.isNaN(t)) return String(when);
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return `${Math.round(s)}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return new Date(t).toLocaleString();
}
