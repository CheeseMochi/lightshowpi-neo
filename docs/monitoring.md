# Monitoring with Prometheus and Grafana

Ansible can put a small metrics exporter on every Pi and run Prometheus and Grafana on one of them. You get a dashboard with a row per Pi (up or down, uptime, temperature, power problems, Wi-Fi, disk, show services, client light data) and alerts on your phone through [ntfy](https://ntfy.sh).

It's optional and LAN-only: nothing is exposed to the internet.

## What's installed where

| Host | What | Port |
|---|---|---|
| Every Pi (`show`, `server`, `client`, `bench` groups) | `prometheus-node-exporter` (Debian package), plus the `rpi-throttled` timer | 9100 |
| The `metrics` group (e.g. pibench-server) | Prometheus (Debian package, 30 days of history) | 9090 |
| The `metrics` group | Grafana (from apt.grafana.com) with the "LightShowPi fleet" dashboard and alert rules | 3000 |

node_exporter is light (a few MB of RAM, about one scrape every 15 s), so it is fine on a Pi 3 or Zero 2 W that is also running the show. Prometheus and Grafana belong on a Pi with spare capacity, such as a Pi 5 bench Pi.

On every Pi:

- node_exporter runs with its default collectors (CPU, memory, disks, network, temperature, time sync, ...) plus `wifi` (signal strength) and `systemd` (state of the `lightshowpi*`, `cloudflared*` and `ssh*` units only).
- `/run/lightshowpi/node-exporter` is the textfile directory. Any `*.prom` file in it is exported. It is on `/run`, which is RAM, so metrics never write to the SD card; `/etc/tmpfiles.d/lightshowpi-node-exporter.conf` recreates it at every boot. It is group-writable by the show user's group, so the client status writer can drop `lightshow_client.prom` there. Set `[client] metrics_textfile_dir = /run/lightshowpi/node-exporter` on a client. That file is rewritten at most every `[client] metrics_interval` seconds (15 by default).
- `rpi-throttled.timer` runs `vcgencmd get_throttled` every 30 s and writes `rpi_throttled.prom`. On a machine without `vcgencmd` it writes nothing.

### The show doesn't depend on monitoring

Prometheus pulls from each Pi; no Pi pushes to it or waits on it. If pibench-server is down, the show, the client API, the doctor page and the dashboards all carry on. You lose the history and the phone alerts, and nothing alerts you that alerting is down.

To leave a Pi out of monitoring, set `node_exporter_enabled: false` on that host in `inventory.yml` and run `make monitoring HOST=<pi>`. That stops and disables node_exporter and the throttle timer there, and Prometheus stops scraping it, so it doesn't alert as down. On a client, also clear `[client] metrics_textfile_dir`. To switch it off on the Pi right away: `sudo systemctl disable --now prometheus-node-exporter rpi-throttled.timer`.

There's no firewall on the Pis, so port 9100 is open to anyone on the same network. It only serves read-only metrics, but keep it off networks you don't trust.

## Setup

1. Add the `metrics` group to `deploy/ansible/inventory.yml`, with the Pi that should run Prometheus and Grafana:

   ```yaml
   all:
     children:
       # ... your existing groups ...
       metrics:
         hosts:
           pibench-server: {}
   ```

   Prometheus scrapes each Pi at its `ansible_host` (for example `piclient-neo.local`). If the metrics Pi can't resolve `.local` names, set `metrics_scrape_address: 192.168.1.50` on that host in the inventory.

2. Set the Grafana admin password, and optionally an ntfy topic, in `deploy/ansible/group_vars/all/secrets.yml` (see `secrets.example.yml`):

   ```yaml
   vault_grafana_admin_password: "something-long"     # 8+ characters, no single quote
   vault_grafana_ntfy_topic: "lsp-alerts-3f9c0a1b7e2d"  # empty = no phone alerts
   ```

   Anyone who knows the ntfy topic can read your alerts, so use a long random one (`openssl rand -hex 12`).

3. Deploy:

   ```bash
   make monitoring                      # node_exporter on every Pi + Prometheus/Grafana on the metrics Pi
   make monitoring HOST=piclient-neo        # just one Pi
   ASK_VAULT=1 make monitoring          # if secrets.yml is vault-encrypted
   ```

   `make provision HOST=<pi>` also installs node_exporter, and Prometheus and Grafana too if that Pi is in `metrics`.

## Alerts on your phone

1. Install the ntfy app (iOS or Android) and subscribe to your topic on `ntfy.sh`.
2. Set `vault_grafana_ntfy_topic` and run `make monitoring HOST=metrics`.

Grafana sends every alert to `https://ntfy.sh/<topic>?template=grafana`, which ntfy turns into a readable notification. If the topic is empty, no contact point is created and alerts only show in Grafana. Clearing the topic later removes the file but not the contact point Grafana already stored; delete it in Grafana under Alerting, Contact points.

| Alert | Fires when |
|---|---|
| Pi down | `up == 0` for 5 minutes (Prometheus can't reach node_exporter) |
| Under-voltage | the Pi reported under-voltage in the last 5 minutes |
| Relay mismatch | `lightshow_client_relay_mismatch > 0` for 1 minute |
| Client receiving no packets | **paused**: packet age above 120 s. There is no "server is playing" metric yet, so it would fire all day outside show hours. Unpause it in `alert-rules.yml` once there is one. |
| Disk almost full | under 10 % free on `/` for 10 minutes |
| CPU hot | above 80 °C for 5 minutes |

The rules are in `deploy/ansible/roles/metrics_server/files/provisioning/alert-rules.yml`.

## Viewing the dashboard

Open `http://pibench-server.local:3000` (or the metrics Pi's IP) and log in as `admin` with the vault password. The dashboard is under Dashboards, LightShowPi, **LightShowPi fleet**. Pick Pis with the "Pi" drop-down at the top; each one gets its own row.

The dashboard is provisioned from `deploy/ansible/roles/metrics_server/files/dashboards/lightshowpi-fleet.json` and can't be saved from the UI. To change it, edit it in Grafana, export the JSON (Share, Export), replace the file in the repo, and run `make monitoring HOST=metrics`.

Prometheus itself is at `http://pibench-server.local:9090`. Debian's Prometheus package may ship without the web UI; the API (`/api/v1/...`) always works, and Grafana's Explore page does the same job.

## Metrics

From node_exporter (standard names):

| Metric | Meaning |
|---|---|
| `up{job="node",instance="piclient-neo"}` | 1 if Prometheus reached the Pi on the last scrape: the "last heard" history |
| `node_boot_time_seconds` | uptime is `time() - node_boot_time_seconds` |
| `node_thermal_zone_temp` | CPU temperature, °C |
| `node_wifi_station_signal_dbm` | Wi-Fi signal |
| `node_network_carrier_changes_total` | link drops (Wi-Fi disconnects) |
| `node_filesystem_avail_bytes`, `node_filesystem_size_bytes` | disk space |
| `node_memory_MemAvailable_bytes` | memory available |
| `node_systemd_unit_state{name=~"lightshowpi.*"}` | state of the show's systemd units |

From `rpi_throttled.prom` (`vcgencmd get_throttled`, every 30 s; 1 = yes):

| Metric | Bit |
|---|---|
| `rpi_throttled_raw` | the whole value |
| `rpi_undervoltage_now`, `rpi_undervoltage_occurred` | 0, 16 |
| `rpi_freq_capped_now`, `rpi_freq_capped_occurred` | 1, 17 |
| `rpi_throttled_now`, `rpi_throttled_occurred` | 2, 18 |
| `rpi_soft_temp_limit_now`, `rpi_soft_temp_limit_occurred` | 3, 19 |
| `rpi_throttled_updated_timestamp_seconds` | when the file was written |

"Occurred" means at some point since boot.

From `lightshow_client.prom`, written by the client status writer on client Pis (only once that feature is enabled with `[client] metrics_textfile_dir`):

| Metric | Meaning |
|---|---|
| `lightshow_client_last_packet_age_seconds` | seconds since the last light-data packet |
| `lightshow_client_packets_total` | packets received (the dashboard shows the rate) |
| `lightshow_client_relay_mismatch` | relays whose GPIO readback differs from what the show set |

Every series has `instance` (the inventory name), `role` (the host's first group in show, bench, client, server) and `groups` (all of them) labels.

## Verify

On any Pi:

```bash
systemctl status prometheus-node-exporter rpi-throttled.timer
curl -s localhost:9100/metrics | grep -E '^(rpi_|node_wifi_station_signal_dbm|node_systemd_unit_state.*lightshowpi)'
cat /run/lightshowpi/node-exporter/rpi_throttled.prom
ls -ld /run/lightshowpi/node-exporter          # drwxrwsr-x root <show user's group>
```

On the metrics Pi:

```bash
systemctl status prometheus grafana-server
promtool check config /etc/prometheus/prometheus.yml
getent hosts piclient-neo.local                    # can it resolve the .local names?
curl -s localhost:9090/api/v1/targets | python3 -m json.tool | grep -E '"(instance|health|lastError)"'
curl -s 'localhost:9090/api/v1/query?query=up' | python3 -m json.tool
curl -s localhost:3000/api/health
journalctl -u grafana-server -n 50 --no-pager      # provisioning errors show up here
```

Every target should show `"health": "up"`. Then check that the dashboard has a row per Pi, and in Grafana under Alerting, Alert rules, that the LightShowPi rules are listed. To test the phone alert, use Alerting, Contact points, ntfy, **Test**.

## Troubleshooting

- **A target is down with "no such host".** The metrics Pi can't resolve that `.local` name. Set `metrics_scrape_address: <ip>` on the host in the inventory (a DHCP reservation keeps the IP fixed).
- **No `rpi_*` metrics.** Run `sudo systemctl start rpi-throttled.service; journalctl -u rpi-throttled -n 20`. It needs `vcgencmd` (package `raspi-utils` or `libraspberrypi-bin`) and the `video` group.
- **No Wi-Fi signal.** The `wifi` collector only reports interfaces in station mode; a wired Pi shows "no Wi-Fi".
- **Grafana admin password changed in the vault.** The role applies it with `grafana cli admin reset-admin-password` on the next run.
