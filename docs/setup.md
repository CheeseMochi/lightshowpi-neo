# Software setup

There are two ways to install Neo on a Pi:

- **[Manual install](#manual-install)**: run `install.sh` on the Pi and follow its steps. Good for one Pi.
- **[Ansible install](#ansible-install-one-command-from-a-laptop)**: one `make provision` from your laptop sets up any number of Pis, plus the optional Cloudflare tunnel. Good for several Pis or rebuilding a Pi quickly.

Both use **Miniforge** (conda-forge only) in `~/miniforge3` and a conda env named `lightshowpi-neo`. Ansible installs Miniforge for you; by hand you install it first. Both run the show **as your normal user, never as root**: see [Run as your user, not root](#run-as-your-user-not-root).

## 1. Prepare the Pi

1. Flash **Raspberry Pi OS 64-bit** (Bookworm or Trixie; Lite is fine) with Raspberry Pi Imager. In the Imager settings, set the hostname, user, Wi-Fi and enable SSH with your public key.
2. Boot, SSH in, and update:

   ```bash
   sudo apt update && sudo apt full-upgrade -y && sudo reboot
   ```

3. Set the time zone, because schedules and cron use local time:

   ```bash
   sudo raspi-config     # Localisation Options > Timezone
   ```

4. If your terminal is unusual (Ghostty, kitty, …), install its terminfo on the Pi, or curses tools (terminal mode, `htop`) fail with `Error opening terminal`. For Ghostty: `infocmp -x xterm-ghostty | ssh <pi> 'cat > /tmp/t.ti && sudo tic -x -o /usr/share/terminfo /tmp/t.ti'`.

## Manual install

```bash
# On the Pi
git clone https://github.com/CheeseMochi/lightshowpi-neo.git lightshowpi
cd lightshowpi

# Miniforge (ARM64, conda-forge), installed to ~/miniforge3
wget https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-aarch64.sh
bash Miniforge3-Linux-aarch64.sh -b -p ~/miniforge3
~/miniforge3/bin/conda init bash
source ~/.bashrc

# System packages + optional automated setup (answer y). sudo is for apt only;
# the conda env and config files are created as your user
sudo ./install.sh
source ~/.bashrc

# Hardware groups for the show user (log out and back in afterwards)
sudo usermod -aG gpio,audio,i2c,spi $USER

# Link the apt lgpio into the env (always required)
conda activate lightshowpi-neo
./bin/link_lgpio.sh
python -c "import lgpio; print(lgpio.__version__)"

# ffmpeg is needed for M4A/AAC files
sudo apt install -y ffmpeg
```

What `install.sh` does:

1. Checks the Pi model (stops on Pi 1/2/Zero).
2. Installs `python3-lgpio`, `libasound2`, `libasound2-dev` and `alsa-utils`.
3. If you answer **y**:
   - It creates the `lightshowpi-neo` conda env from `environment.yml`.
   - It adds `SYNCHRONIZED_LIGHTS_HOME` to `~/.bashrc`.
   - It creates `config/overrides.cfg` as a copy of `defaults.cfg`.

   It does not run `link_lgpio.sh`.

It logs to `install.log` and is safe to re-run. Its messages still say "Miniconda"; use Miniforge as above. If it reports `conda not found` (sudo's PATH doesn't include `~/miniforge3`), create the env yourself as your user: `conda env create -f environment.yml`.

> **Tip:** the generated `overrides.cfg` is a full copy of `defaults.cfg`. That works, but it makes it hard to see what you changed. You can replace it with only the settings you change; see [Configuration](configuration.md#how-config-files-layer).

**Python version mismatch:** `link_lgpio.sh` symlinks the system `lgpio`, so the env's Python must match the system `python3` (check with `python3 --version`). `environment.yml` allows 3.9–3.13, so conda may pick a newer one. If they differ, either recreate the env with the system version (`conda create -n lightshowpi-neo python=3.11 && pip install -r requirements.txt`), or `pip install lgpio` after `sudo apt install liblgpio-dev`. Ansible pins this automatically.

### Smoke test

```bash
export SYNCHRONIZED_LIGHTS_HOME=~/lightshowpi   # if not already in .bashrc
cd $SYNCHRONIZED_LIGHTS_HOME

python py/hardware_controller.py --state flash   # each channel flashes
python py/hardware_controller.py --state off
python py/synchronized_lights.py                 # plays one song from the sample playlist
```

`synchronized_lights.py` plays **one song per run**. To play a playlist continuously, use `bin/start_music_and_lights` (see [Scheduling](howto/scheduling.md)) or the web UI.

### Run as your user, not root

The show never needs root. `lgpio` uses `/dev/gpiochip*`, which the `gpio` group can open (the original LightShowPi's WiringPi needed `/dev/mem`, hence its `sudo`). Audio needs the `audio` group. So:

- Run every show command as the user who owns the repo, **without `sudo`**: `python py/…`, `bin/start_music_and_lights`, `bin/stop_music_and_lights`.
- Put cron entries in **your** crontab (`crontab -e`), not root's.
- The API's systemd unit runs as the same user, so the show it starts can read and write the same `.sync` caches, logs and `state.cfg`.

Root runs leave root-owned files (`.sync` caches, `logs/*.dbg`), and the API then can't write them. On older versions this crashed shows started from the web UI. The `bin/` start scripts guard against it: started as root (`sudo`, an old root crontab), they stop the old show, then re-run themselves as the repo owner. If you ran things as root before, hand the files back once:

```bash
sudo chown -R $USER: ~/lightshowpi
```

`sudo` is still right for system tasks: `apt`, `systemctl`, `/etc/lightshowpi/*.env`, `install.sh`.

### API and web UI (optional)

The show runs fine without the API: CLI, cron and buttons all work standalone. The API adds the web admin UI, schedules, the Songs page, the config editor, test mode, the event log and the public Home page.

1. Build the web UI (on the Pi, or on a laptop and copy `web/dist` over):

   ```bash
   cd web && npm ci && npm run build && cd ..   # needs Node 20+
   ```

   The API serves `web/dist` itself (`[api] web_dist` to change the folder): `/` is the public Home page, and `/admin` is the admin UI.

2. Enable it in `config/overrides.cfg`:

   ```ini
   [api]
   enabled = true
   ```

3. Create the secrets file. The API refuses to start without a `JWT_SECRET_KEY` of 32+ characters. `ADMIN_PASSWORD` creates the first `admin` user, and only while the user database is empty:

   ```bash
   sudo mkdir -p /etc/lightshowpi
   sudo tee /etc/lightshowpi/api.env > /dev/null <<EOF
   JWT_SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
   ADMIN_PASSWORD="choose-a-real-password"
   EOF
   sudo chmod 600 /etc/lightshowpi/api.env
   ```

4. Install the systemd unit. **Edit the paths and `User=` first**: the unit in `systemd/` assumes `/home/pi/lightshowpi`, user `pi` and `/home/pi/miniconda3`, so change that to `/home/<you>/miniforge3`. Add `SupplementaryGroups=gpio audio` under `[Service]` (the Ansible unit does). Use the unit rather than `bin/start_api.sh`, which still runs the API as root from `~/miniconda3`.

   ```bash
   sudo cp systemd/lightshowpi-api.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now lightshowpi-api
   journalctl -u lightshowpi-api -f
   ```

5. Open `http://<pi>:8000/admin` and log in as `admin`. API docs are at `http://<pi>:8000/docs`.

Forgot the password? `python -m api.manage set-password admin`. Run it in the env, from the repo root, as the API's user.

To give someone a limited account, create an operator: `python -m api.manage create-user <name> --role operator` (it prompts for the password; `--password-stdin` reads it from stdin). Operators can log in and change their own password; every other route is admin-only for now. `python -m api.manage set-role <name> admin|operator` changes a role (it applies on the user's next request) and `python -m api.manage list-users` lists users and roles. Users from before roles existed are admins.

For development on a laptop, see [Development](#development-on-a-mac).

## Ansible install (one command from a laptop)

Full details are in [deploy/README.md](../deploy/README.md). In short, from the repo root on your laptop:

```bash
pip install ansible-core ansible-lint && make deploy-deps

cp deploy/ansible/inventory.example.yml deploy/ansible/inventory.yml          # list your Pis
cp deploy/ansible/secrets.example.yml   deploy/ansible/group_vars/all/secrets.yml  # admin password

make provision HOST=all     # packages, Miniforge + env, app, systemd, (cloudflared)
make deploy HOST=show       # later: git pull main + restart the API
```

Inventory groups:

- `show`: the main Pi, with the API and the optional tunnel.
- `server` / `client`: multi-Pi shows. Clients don't run the API.
- `bench`: test Pis with a GitHub Actions runner.

Provisioning does the following:

- It adds the user to the `gpio`, `audio`, `i2c` and `spi` groups.
- It installs `ffmpeg`.
- It pins the env's Python to the system Python, so lgpio links.
- It creates `/etc/lightshowpi/api.env` with a JWT key, which is kept across runs.
- It creates `config/overrides.cfg` only if it is missing (with `[api] enabled = True`), and never overwrites it.

Optional extras, all in `deploy/README.md`:

- A Cloudflare Tunnel plus Access login, for reaching the admin UI from anywhere.
- A cloud copy of the public page (a Cloudflare Worker), so crowds of phones never hit the Pi.
- A Turnstile CAPTCHA on the admin login.

## Add your music

1. Copy songs to the Pi, e.g. `rsync -av ~/Music/Christmas/ pi@<pi>:lightshowpi/music/`. The formats are MP3, WAV, FLAC, OGG, and M4A/AAC (M4A/AAC need `ffmpeg`).
2. Make a playlist: `python tools/playlist_generator.py` (it asks for the folder and writes `<folder>/.playlist`), or write one by hand (see [Songs, playlists and sequences](howto/songs-and-sequences.md)).
3. Point the show at it:

   ```ini
   [lightshow]
   playlist_path = $SYNCHRONIZED_LIGHTS_HOME/music/.playlist
   ```

The first play of each song runs an FFT and writes a `.<song>.sync` cache next to it. Later plays start instantly. To build all the caches ahead of time, run `python py/synchronized_lights.py --file <song> --createcache` per song.

## Development on a Mac

The show itself can't run on macOS (it needs ALSA and lgpio), but the tests, API and web UI can, and so can the pattern lab.

```bash
make dev-env && conda activate lightshowpi-neo-dev
export SYNCHRONIZED_LIGHTS_HOME=$(pwd)
pytest -q                                  # hardware tests skip

LSP_DEV=1 python -m api.main               # API on :8000, throwaway JWT key (needs [api] enabled = true)
cd web && npm install && npm run dev       # UI on :3000, proxies /api to :8000
```

The pattern lab has its own env: see [Use the pattern lab](howto/pattern-lab.md).
