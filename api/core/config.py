"""
Configuration management for LightShowPi Neo API.

Extends the existing configuration_manager to add API-specific
settings while maintaining backward compatibility.
"""

import ipaddress
import os
import re
import sys
import logging
from typing import Dict, Optional

# Add parent directory to path to import existing modules
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..', 'py'))

from configuration_manager import Configuration

log = logging.getLogger(__name__)

# [network] networking modes in which this Pi is a client of another Pi's show
CLIENT_MODES = ("client", "sacn_client")


def _short_host(name: Optional[str]) -> str:
    """
    A client name reduced to its short hostname for key matching: lower-cased,
    without scheme, path, port or trailing dot, cut at the first label
    (``http://PiClient-Neo.local:8000/`` -> ``piclient-neo``). IP addresses
    are kept whole; empty for blank or multi-word names.
    """
    host = (name or "").strip().lower()
    host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", host).split("/")[0]
    if host.startswith("["):
        return host
    if host.count(":") == 1:
        host = host.split(":")[0]
    host = host.rstrip(".")
    if not host or " " in host:
        return ""
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        return host.split(".")[0]


class APIConfig:
    """
    Extended configuration for API mode.

    Wraps the existing Configuration class and adds API-specific
    settings from the [api] section of config files.
    """

    def __init__(self, config_file: Optional[str] = None):
        """
        Initialize API configuration.

        Args:
            config_file: Optional path to config file (defaults to overrides.cfg)
        """
        self.cm = Configuration(param_config=config_file)

        # Load API settings
        self.enabled = self._get_bool('api', 'enabled', False)
        self.host = self._get_str('api', 'host', '0.0.0.0')
        self.port = self._get_int('api', 'port', 8000)
        self.cloud_url = self._get_str('api', 'cloud_url', '')
        self.cloud_key = self._get_str('api', 'cloud_key', '')
        # Show times for the public page when the show runs from cron (blank = unset)
        self.public_show_start = self._get_str('api', 'public_show_start', '').strip()
        self.public_show_stop = self._get_str('api', 'public_show_stop', '').strip()
        self.public_show_days = self._get_str('api', 'public_show_days', '').strip()
        # Play/skip counts for the current song on the public page
        self.public_song_stats = self._get_bool('api', 'public_song_stats', True)
        self.db_path = self._get_str('api', 'db_path', '')
        self.cors_origins = [o.strip().rstrip('/') for o in
                             self._get_str('api', 'cors_origins', '').split(',') if o.strip()]
        self.web_dist = self._get_str('api', 'web_dist', '')
        # Cloudflare Turnstile on the admin login via the tunnel (blank = off).
        # The secret is never logged.
        self.turnstile_site_key = self._get_str('api', 'turnstile_site_key', '').strip()
        self.turnstile_secret_key = self._get_str('api', 'turnstile_secret_key', '').strip()
        self.test_mode_timeout_minutes = self._get_float('api', 'test_mode_timeout_minutes', 10.0)
        if self.test_mode_timeout_minutes <= 0:
            self.test_mode_timeout_minutes = 10.0

        # Device status checks ([devices]); bounds are enforced by DeviceMonitor
        self.devices_enabled = self._get_bool('devices', 'enabled', True)
        self.devices_probe_interval = self._get_float('devices', 'probe_interval', 60.0)
        self.devices_probe_timeout = self._get_float('devices', 'probe_timeout', 2.0)
        self.devices_sync_on_start = self._get_bool('devices', 'sync_on_start', True)

        # Load client settings (for client Pis)
        self.client_id = self._get_str('client', 'client_id', '')
        # LSP_CLIENT_KEY (from /etc/lightshowpi/api.env, set by Ansible) wins
        # over the config file, so the key needn't sit in overrides.cfg
        self.client_key = (os.environ.get('LSP_CLIENT_KEY', '').strip()
                           or self._get_str('client', 'client_key', '').strip())
        self.server_host = self._get_str('client', 'server_host', '')
        self.server_port = self._get_int('client', 'server_port', 8001)
        # Client show watchdog (api/services/client_supervisor.py): off by default
        self.client_supervise = self._get_bool('client', 'supervise', False)
        self.client_status_file = (self._get_str('client', 'status_file', '').strip()
                                   or '/dev/shm/lightshowpi/client_status.json')
        self.client_status_enabled = self._get_bool('client', 'status_enabled', False)
        # The doctor asks the main show Pi's /api/health whether it is playing
        self.server_api_port = self._get_int('client', 'server_api_port', self.port)

        # Expose underlying configuration manager
        self.config = self.cm.config
        self.lightshow = self.cm.lightshow
        self.hardware = self.cm.hardware
        self.audio_processing = self.cm.audio_processing

        log.info(f"API configuration loaded (enabled={self.enabled}, port={self.port})")

    def server_health_url(self) -> str:
        """The main show Pi's ``/api/health`` URL for the doctor ('' if no host).

        ``[client] server_host``, else ``[network] server``; port
        ``[client] server_api_port`` (default: this Pi's ``[api] port``).
        """
        from api.services.doctor import server_health_url
        host = (self.server_host or self._get_str('network', 'server', '')).strip()
        return server_health_url(host, self.server_api_port) or ''

    def _get_bool(self, section: str, key: str, default: bool) -> bool:
        """Get boolean config value with fallback."""
        try:
            return self.cm.config.getboolean(section, key)
        except Exception:
            return default

    def _get_str(self, section: str, key: str, default: str) -> str:
        """Get string config value with fallback."""
        try:
            return self.cm.config.get(section, key)
        except Exception:
            return default

    def _get_int(self, section: str, key: str, default: int) -> int:
        """Get integer config value with fallback."""
        try:
            return self.cm.config.getint(section, key)
        except Exception:
            return default

    def _get_float(self, section: str, key: str, default: float) -> float:
        """Get float config value with fallback."""
        try:
            return self.cm.config.getfloat(section, key)
        except Exception:
            return default

    def is_server(self) -> bool:
        """
        Check if this Pi is a server or standalone (not a network client).

        Returns:
            bool: True if server mode
        """
        return not self.is_client()

    def is_client(self) -> bool:
        """
        Check if this Pi is configured as a client.

        Returns:
            bool: True if client mode
        """
        return self.networking_mode() in CLIENT_MODES

    def client_keys(self) -> Dict[str, str]:
        """
        Keys this server uses to call each client Pi's API (X-LSP-Client-Key).

        Read from the ``LSP_CLIENT_KEYS`` environment variable (never from a
        config file), formatted ``name=key,name2=key2``. A name is a device's
        name, address or short hostname in the devices registry, matched
        case-insensitively, so names are lower-cased here. Each entry splits on
        its first ``=``; entries without a name or key are skipped. Clients with
        no entry fall back to ``client_key`` (one shared key), see
        :meth:`client_key_for`.

        Returns:
            dict: lower-cased name -> key (empty when unset)
        """
        keys: Dict[str, str] = {}
        for entry in os.environ.get('LSP_CLIENT_KEYS', '').split(','):
            name, sep, key = entry.partition('=')
            name, key = name.strip().lower(), key.strip()
            if sep and name and key:
                keys[name] = key
        return keys

    def client_key_for(self, *names: Optional[str]) -> str:
        """
        The key for a client known by any of ``names`` (name, address, ...):
        the first match in :meth:`client_keys`, else the shared ``client_key``
        (empty when neither is set).
        """
        keys = self.client_keys()
        for name in names:
            if name and name.strip().lower() in keys:
                return keys[name.strip().lower()]
        # No exact match: compare short hostnames on both sides, so a key listed
        # as piclient-neo.local also matches a device named piclient-neo or at
        # http://piclient-neo.local:8000 (and the other way round)
        by_host: Dict[str, str] = {}
        for listed, key in keys.items():
            by_host.setdefault(_short_host(listed), key)
        for name in names:
            host = _short_host(name)
            if host and host in by_host:
                return by_host[host]
        return self.client_key

    def networking_mode(self) -> str:
        """
        The ``[network] networking`` mode, lower-cased (``off`` when unset).

        One of off, server, serverjson, client, sacn_server, sacn_client.
        """
        return str(getattr(self.cm.network, "networking", "off") or "off").strip().lower()

    def role(self) -> str:
        """
        This Pi's role in a networked show: ``client``, ``server`` or
        ``standalone`` (networking off).
        """
        mode = self.networking_mode()
        if mode in CLIENT_MODES:
            return "client"
        if mode == "off":
            return "standalone"
        return "server"

    def update_state(self, key: str, value: str):
        """
        Update state file.

        Args:
            key: State key
            value: State value
        """
        self.cm.update_state(key, value)

    def get_state(self, key: str, default: str = "") -> str:
        """
        Get state value.

        Args:
            key: State key
            default: Default value if key not found

        Returns:
            str: State value
        """
        return self.cm.get_state(key, default)

    def reload_state(self):
        """Reload state from disk."""
        self.cm.load_state()


def refresh_playlist_path(api_config) -> str:
    """
    The configured ``[lightshow] playlist_path``, re-read from the config files.

    The API loads the config once at startup; this makes a new playlist in
    overrides.cfg apply without an API restart. Stand-in configs (tests) that
    have no real Configuration just give their ``lightshow.playlist_path``.

    Returns:
        str: The playlist path, or "" when none is configured
    """
    cm = getattr(api_config, "cm", None)
    if isinstance(cm, Configuration):
        try:
            return cm.refresh_playlist_path() or ""
        except Exception as e:  # never break a request over a config re-read
            log.warning(f"Could not re-read playlist_path: {e}")
    return getattr(getattr(api_config, "lightshow", None), "playlist_path", "") or ""


def get_api_config() -> APIConfig:
    """
    Get API configuration instance.

    Returns:
        APIConfig: Configuration instance
    """
    return APIConfig()


if __name__ == "__main__":
    # Test configuration loading
    logging.basicConfig(level=logging.INFO)
    config = get_api_config()
    print(f"API Enabled: {config.enabled}")
    print(f"API Port: {config.port}")
    print(f"Is Server: {config.is_server()}")
    print(f"Is Client: {config.is_client()}")
