/**
 * API service for LightShowPi Neo
 *
 * Handles all communication with the FastAPI backend
 */

const API_BASE = '/api';

/**
 * Base of the public (no login) endpoints. The Pi serves them at /api/public;
 * the cloud build sets VITE_PUBLIC_API_BASE so the same Home page reads the
 * Cloudflare Worker's copy instead.
 */
export const PUBLIC_API_BASE = (import.meta.env.VITE_PUBLIC_API_BASE || '/api/public').replace(/\/$/, '');

class ApiError extends Error {
  constructor(message, status, details) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.details = details;
  }
}

/**
 * Get auth token from localStorage
 */
function getAuthToken() {
  return localStorage.getItem('authToken');
}

/**
 * Set auth token in localStorage
 */
function setAuthToken(token) {
  localStorage.setItem('authToken', token);
}

/**
 * Clear auth token from localStorage
 */
function clearAuthToken() {
  localStorage.removeItem('authToken');
}

/**
 * Fired when the server rejects our token (expired, or the API's JWT key
 * changed). App.jsx listens and returns to the login screen.
 */
export const AUTH_EXPIRED_EVENT = 'lsp:auth-expired';

/**
 * Make authenticated API request
 */
async function apiRequest(endpoint, options = {}) {
  const token = getAuthToken();

  // A FormData body (file upload) needs the browser's multipart Content-Type
  const isForm = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers = {
    ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    ...options.headers
  };

  if (token && !options.skipAuth) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const { base = API_BASE, skipAuth, ...fetchOptions } = options;
  const config = {
    ...fetchOptions,
    headers
  };

  try {
    const response = await fetch(`${base}${endpoint}`, config);

    // Handle non-2xx responses
    if (response.status === 401 && !options.skipAuth) {
      clearAuthToken();
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }

    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: 'Unknown error' }));
      throw new ApiError(
        error.detail || `HTTP ${response.status}`,
        response.status,
        error
      );
    }

    // Handle 204 No Content
    if (response.status === 204) {
      return null;
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    throw new ApiError('Network error', 0, { message: error.message });
  }
}

// =============================================================================
// Authentication API
// =============================================================================

export const auth = {
  async login(username, password, turnstileToken = null) {
    const body = { username, password };
    if (turnstileToken) {
      body.turnstile_token = turnstileToken;
    }
    const data = await apiRequest('/auth/login', {
      method: 'POST',
      body: JSON.stringify(body),
      skipAuth: true
    });

    if (data.access_token) {
      setAuthToken(data.access_token);
    }

    return data;
  },

  /** Login page settings: { turnstile_site_key, required } (no login needed). */
  async getConfig() {
    return apiRequest('/auth/config', { skipAuth: true, cache: 'no-store' });
  },

  /** The logged-in user: { username, role } (role is 'admin' or 'operator'). */
  async me() {
    return apiRequest('/auth/me', { cache: 'no-store' });
  },

  logout() {
    clearAuthToken();
  },

  async changePassword(currentPassword, newPassword) {
    return apiRequest('/auth/password', {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword
      })
    });
  },

  isAuthenticated() {
    return !!getAuthToken();
  }
};

// =============================================================================
// Lightshow Control API
// =============================================================================

export const lightshow = {
  async getStatus() {
    return apiRequest('/lightshow/status');
  },

  async start(resumeSchedule = true, mode = null, playlist = null) {
    return apiRequest('/lightshow/start', {
      method: 'POST',
      body: JSON.stringify({
        resume_schedule: resumeSchedule,
        mode: mode,
        playlist: playlist
      })
    });
  },

  async stop(mode = 'pause') {
    return apiRequest('/lightshow/stop', {
      method: 'POST',
      body: JSON.stringify({ mode })
    });
  },

  async skip() {
    return apiRequest('/lightshow/skip', {
      method: 'POST'
    });
  }
};

// =============================================================================
// Schedule API
// =============================================================================

export const schedules = {
  async list(enabledOnly = false) {
    const params = enabledOnly ? '?enabled_only=true' : '';
    return apiRequest(`/schedules${params}`);
  },

  async get(id) {
    return apiRequest(`/schedules/${id}`);
  },

  async create(schedule) {
    return apiRequest('/schedules', {
      method: 'POST',
      body: JSON.stringify(schedule)
    });
  },

  async update(id, schedule) {
    return apiRequest(`/schedules/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(schedule)
    });
  },

  async delete(id) {
    return apiRequest(`/schedules/${id}`, {
      method: 'DELETE'
    });
  },

  async getUpcoming(limit = 10) {
    return apiRequest(`/schedules/upcoming/events?limit=${limit}`);
  }
};

// =============================================================================
// Button Manager API
// =============================================================================

export const buttons = {
  async getStatus() {
    return apiRequest('/buttons/status');
  },

  async getHealth() {
    return apiRequest('/buttons/health');
  },

  async skip() {
    return apiRequest('/buttons/skip', {
      method: 'POST'
    });
  },

  async repeatToggle() {
    return apiRequest('/buttons/repeat/toggle', {
      method: 'POST'
    });
  },

  async audioToggle() {
    return apiRequest('/buttons/audio/toggle', {
      method: 'POST'
    });
  }
};

// =============================================================================
// Config editor API (admin)
// =============================================================================

const cfgPath = (name) => `/config/files/${encodeURIComponent(name)}`;

export const configFiles = {
  async list() {
    return apiRequest('/config/files');
  },

  async get(name) {
    return apiRequest(cfgPath(name));
  },

  async save(name, content, baseSha256) {
    return apiRequest(cfgPath(name), {
      method: 'PUT',
      body: JSON.stringify({ content, base_sha256: baseSha256 })
    });
  },

  async validate(name, content, baseSha256) {
    return apiRequest(`${cfgPath(name)}/validate`, {
      method: 'POST',
      body: JSON.stringify({ content, base_sha256: baseSha256 })
    });
  },

  async backups(name) {
    return apiRequest(`${cfgPath(name)}/backups`);
  },

  async getBackup(name, backupId) {
    return apiRequest(`${cfgPath(name)}/backups/${encodeURIComponent(backupId)}`);
  },

  async restore(name, backupId) {
    return apiRequest(`${cfgPath(name)}/backups/${encodeURIComponent(backupId)}/restore`, {
      method: 'POST'
    });
  },

  async effective() {
    return apiRequest('/config/effective');
  }
};

// =============================================================================
// Devices API (admin)
// =============================================================================

export const devices = {
  async status() {
    return apiRequest('/devices/status');
  },

  async create(device) {
    return apiRequest('/devices', {
      method: 'POST',
      body: JSON.stringify(device)
    });
  },

  async update(id, changes) {
    return apiRequest(`/devices/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(changes)
    });
  },

  async delete(id) {
    return apiRequest(`/devices/${id}`, { method: 'DELETE' });
  },

  async sync() {
    return apiRequest('/devices/sync', { method: 'POST' });
  },

  async probe() {
    return apiRequest('/devices/probe', { method: 'POST' });
  }
};

// =============================================================================
// Client Pis API (admin, server only): proxied to each client's /api/client
// =============================================================================

const clientPath = (id, path) => `/clients/${encodeURIComponent(id)}/${path}`;

export const clients = {
  async list() {
    return apiRequest('/clients', { cache: 'no-store' });
  },

  async status(id) {
    return apiRequest(clientPath(id, 'status'), { cache: 'no-store' });
  },

  async doctor(id) {
    return apiRequest(clientPath(id, 'doctor'), { cache: 'no-store' });
  },

  async restartShow(id) {
    return apiRequest(clientPath(id, 'show/restart'), { method: 'POST' });
  },

  async stopShow(id) {
    return apiRequest(clientPath(id, 'show/stop'), { method: 'POST' });
  },

  async startShow(id) {
    return apiRequest(clientPath(id, 'show/start'), { method: 'POST' });
  },

  async reboot(id) {
    return apiRequest(clientPath(id, 'reboot'), {
      method: 'POST',
      body: JSON.stringify({ confirm: true })
    });
  },

  async relayTest(id, body) {
    return apiRequest(clientPath(id, 'relay-test'), {
      method: 'POST',
      body: JSON.stringify(body || {})
    });
  }
};

/** The ClientDashboard adapter for one client, through the server's proxy. */
export function clientProxyAdapter(id) {
  return {
    status: () => clients.status(id),
    doctor: () => clients.doctor(id),
    restartShow: () => clients.restartShow(id),
    stopShow: () => clients.stopShow(id),
    startShow: () => clients.startShow(id),
    reboot: () => clients.reboot(id),
    relayTest: (body) => clients.relayTest(id, body)
  };
}

// =============================================================================
// This client Pi's own API (operator or admin, client Pis only): /api/client
// =============================================================================

const post = (path, body) => apiRequest(path, {
  method: 'POST',
  ...(body === undefined ? {} : { body: JSON.stringify(body) })
});

/** The ClientDashboard adapter for the Pi serving this page. */
export const localClient = {
  status: () => apiRequest('/client/status', { cache: 'no-store' }),
  doctor: () => apiRequest('/client/doctor', { cache: 'no-store' }),
  restartShow: () => post('/client/show/restart'),
  stopShow: () => post('/client/show/stop'),
  startShow: () => post('/client/show/start'),
  reboot: () => post('/client/reboot', { confirm: true }),
  relayTest: (body) => post('/client/relay-test', body || {})
};

// =============================================================================
// Test mode API (relay test buttons)
// =============================================================================

export const testMode = {
  async status() {
    return apiRequest('/test/status');
  },

  async enter() {
    return apiRequest('/test/enter', { method: 'POST' });
  },

  async exit() {
    return apiRequest('/test/exit', { method: 'POST' });
  },

  async channel(channel, state) {
    return apiRequest('/test/channel', {
      method: 'POST',
      body: JSON.stringify({ channel, state })
    });
  }
};

// =============================================================================
// Event log & analytics API
// =============================================================================

/**
 * Build a query string, dropping empty values. Arrays become repeated keys.
 */
function query(params = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === null || value === undefined || value === '') return;
    if (Array.isArray(value)) {
      value.forEach((v) => search.append(key, v));
    } else {
      search.append(key, value);
    }
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

export const events = {
  /** Page through the event log, newest first. since/until: ISO strings. */
  async list({ types, since, until, limit = 50, offset = 0 } = {}) {
    return apiRequest(`/events${query({ type: types, since, until, limit, offset })}`);
  }
};

export const analytics = {
  async songs({ since, until, byVariant = false } = {}) {
    return apiRequest(`/analytics/songs${query({ since, until, by_variant: byVariant || null })}`);
  },

  async hours({ since, until } = {}) {
    return apiRequest(`/analytics/hours${query({ since, until })}`);
  },

  async summary({ since, until } = {}) {
    return apiRequest(`/analytics/summary${query({ since, until })}`);
  }
};

// =============================================================================
// System API
// =============================================================================

export const system = {
  async getHealth() {
    return apiRequest('/health', { skipAuth: true });
  }
};

// =============================================================================
// Songs API (playlist order, enable/disable, per-song settings)
// =============================================================================

export const songs = {
  async list() {
    return apiRequest('/songs');
  },

  async reorder(order) {
    return apiRequest('/songs/order', {
      method: 'PUT',
      body: JSON.stringify({ order })
    });
  },

  async update(index, changes) {
    return apiRequest(`/songs/${index}`, {
      method: 'PATCH',
      body: JSON.stringify(changes)
    });
  },

  async updateDisabled(index, changes) {
    return apiRequest(`/songs/disabled/${index}`, {
      method: 'PATCH',
      body: JSON.stringify(changes)
    });
  },

  async getSettings(index) {
    return apiRequest(`/songs/${index}/settings`);
  },

  async saveSettings(index, settings) {
    return apiRequest(`/songs/${index}/settings`, {
      method: 'PUT',
      body: JSON.stringify(settings)
    });
  },

  /** Play now; with a variant name, use that variant CSV for this play only. */
  async play(index, variant = null) {
    return apiRequest(`/songs/${index}/play`, {
      method: 'POST',
      ...(variant ? { body: JSON.stringify({ variant }) } : {})
    });
  },

  /** {index, gpio_len, folder, variants: [{name, size, rows, columns, mtime, problem}]} */
  async listVariants(index) {
    return apiRequest(`/songs/${index}/variants`);
  },

  /** Upload a variant CSV; a 409 means it exists (retry with replace = true). */
  async uploadVariant(index, name, file, replace = false) {
    const body = new FormData();
    body.append('file', file);
    const query = replace ? '?replace=true' : '';
    return apiRequest(`/songs/${index}/variants/${encodeURIComponent(name)}${query}`, {
      method: 'PUT',
      body
    });
  },

  async deleteVariant(index, name) {
    return apiRequest(`/songs/${index}/variants/${encodeURIComponent(name)}`, {
      method: 'DELETE'
    });
  }
};

// =============================================================================
// Public API (no login): what the Home page shows to visitors
// =============================================================================

function publicRequest(endpoint) {
  return apiRequest(endpoint, { skipAuth: true, base: PUBLIC_API_BASE, cache: 'no-store' });
}

export const publicApi = {
  /** {state: playing|ambient|off, title, elapsed_s, duration_s} */
  async nowPlaying() {
    return publicRequest('/now-playing');
  },

  /** {note, tonight: {days, start, stop} | null, shows: [...]} */
  async schedule() {
    return publicRequest('/schedule');
  },

  /** {songs: [title], current: index | null} */
  async playlist() {
    return publicRequest('/playlist');
  }
};

export { ApiError };
