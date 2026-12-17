# Maintenance

## Updating

**Ansible installs** (from the laptop):

```bash
make deploy HOST=show          # git pull main, update config/services, restart the API
make provision HOST=show       # also when environment.yml or system packages changed
```

`make deploy` doesn't do two things:

- It doesn't update the conda env. Use `make provision`, or `make deploy HOST=show ARGS='--tags conda_env,lightshowpi'`.
- It doesn't restart the button service. Run `sudo systemctl restart lightshowpi-buttons` on the Pi.

**Manual installs** (on the Pi):

```bash
cd ~/lightshowpi
git pull
conda activate lightshowpi-neo
conda env update -f environment.yml --prune     # if environment.yml changed
cd web && npm ci && npm run build && cd ..      # if you use the web UI
sudo systemctl restart lightshowpi-api lightshowpi-buttons
```

After updating:

1. Read the upgrade notes at the top of [CHANGELOG.md](../CHANGELOG.md) and [RELEASE_NOTES.md](../RELEASE_NOTES.md). New settings come with defaults, so `overrides.cfg` normally needs no changes.
2. Check the show: `python py/hardware_controller.py --state flash`, then play one song.
3. Run `pytest -q -m "not gpio and not audio and not platform"` on the Pi if you want extra confidence (a minute or two).

**During the season:** update only for fixes you need, and not on a show day. Before updating, note the current commit (`git rev-parse HEAD`) so you can go back with `git checkout <commit>` (or set `lsp_git_version` for Ansible).

**OS updates:** `sudo apt update && sudo apt full-upgrade`. These are fine off-season. In season, avoid kernel upgrades right before a show night. If a Python minor version changes, the lgpio link breaks: re-run `./bin/link_lgpio.sh`, or rebuild the env with `make provision`.

## Backups

Keep a copy, off the Pi, of:

| What | Where |
|---|---|
| Your settings | `config/overrides.cfg`, `config/*.cfg` (LED configs) |
| Music, playlists, per-song settings, caches | `music/` (incl. hidden `.*.cfg`, `.*.sync`, `.playlist`) |
| Sequence variants | `music/sequences/` |
| Users and schedules | `data/lightshowpi.db` |
| Show history | `data/events.db` |
| Secrets | `/etc/lightshowpi/api.env`, `/etc/lightshowpi/buttons.env` |

```bash
rsync -av pi@<pi>:lightshowpi/{config,music,data} ~/lsp-backup/$(date +%F)/
```

The SD card image is the fastest full restore: use Raspberry Pi Imager or `dd` while the Pi is off. To move to a new Pi, provision it, then `make media HOST=<new> SRC=~/lsp-backup/<date>` copies music and configs back, fixing old paths.

The web UI's config editor also keeps the last 20 versions of each config file in `config/backups/`.

## Routine care

**Before the season**

- Update the Pi (above) and the SD card image backup.
- Test every channel: `hardware_controller.py --state flash`, or Devices → Test mode.
- Test buttons, LED controllers (power, Wi-Fi) and Nanoleaf (pairing still valid?).
- Play one song from each playlist; check audio level (`bin/vol +`/`-`) and light delay.
- Check outdoor wiring, GFCIs, and that relay boxes are sealed against water.

**Weekly in season**

- Look at the web UI's **Activity** page for errors. **Insights** shows which songs get skipped.
- Check free disk space (`df -h /`) and the log size (`du -sh ~/lightshowpi/logs`).
- Check temperature and throttling: `vcgencmd measure_temp; vcgencmd get_throttled` (`0x0` is good; anything else means undervoltage or heat).

**Logs**

- `logs/music_and_lights.play.dbg` keeps growing. Truncate it off-hours with `: > ~/lightshowpi/logs/music_and_lights.play.dbg`, or add a logrotate rule.
- Cap the systemd journal with `sudo journalctl --vacuum-time=14d`.
- `data/events.db` is small (a few MB per season) and needs no cleanup.

**After the season**

- Back up (above), then shut down with `sudo shutdown -h now` before unplugging. Pulling power on a running Pi can corrupt the SD card.
- Store relay boards and controllers dry.

## Security

- The API listens on all interfaces (`0.0.0.0:8000`). Keep it on your LAN, or put it behind the Cloudflare tunnel and Access login (see [deploy/README.md](../deploy/README.md)). Never port-forward 8000 to the internet.
- Change the admin password in the web UI (**Password**), or run `python -m api.manage set-password admin`. Then update `/etc/lightshowpi/buttons.env`.
- Give helpers an operator account instead of the admin password: `python -m api.manage create-user <name> --role operator`. Operators are denied every admin route (403). `python -m api.manage list-users` shows who has which role; `set-role <name> operator` demotes someone straight away. On a client Pi an operator can use the `/api/client/` routes (doctor, restart, relay test, reboot): see [the lightshow doctor](troubleshooting.md#client-pi-the-lightshow-doctor).
- Failed logins are rate-limited (5 per minute per IP).
- `overrides.cfg`, `data/*.db` and `/etc/lightshowpi/*.env` contain secrets. Don't commit or share them.
