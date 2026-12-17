# Schedule the show

There are two ways to start and stop the show at set times. **Use one, not both**: two schedulers will start two shows that fight over the lights.

## Option A: web UI schedules (API)

**Dashboard → Schedules → New:**

- start time and stop time
- mode (playlist, ambient, audio-in, stream-in)
- days of the week
- enabled

The schedules live in the API database and survive reboots. The dashboard's controls:

- **Start:** starts now and resumes the schedule.
- **Pause:** stops until the next scheduled start.
- **Stop:** stops and suspends the schedule until you press Start again.
- **Skip:** next song.

Schedules show on the public page automatically. Example: a playlist from 17:30 to 22:00, then ambient from 22:00 to 23:00 for an hour of steady lights.

## Option B: cron (no API needed)

Use **your own** crontab (the user who owns the repo), not root's. The show doesn't need root.

```bash
crontab -e
```

Cron doesn't load your conda env, and the scripts use the first `python` on `PATH`, so set both variables at the top:

```cron
SYNCHRONIZED_LIGHTS_HOME=/home/pi/lightshowpi
PATH=/home/pi/miniforge3/envs/lightshowpi-neo/bin:/usr/local/bin:/usr/bin:/bin
30 17 * * * $SYNCHRONIZED_LIGHTS_HOME/bin/start_music_and_lights >> $SYNCHRONIZED_LIGHTS_HOME/logs/music_and_lights.play 2>&1
0 22 * * *  $SYNCHRONIZED_LIGHTS_HOME/bin/stop_music_and_lights  >> $SYNCHRONIZED_LIGHTS_HOME/logs/music_and_lights.stop 2>&1
```

- `start_music_and_lights` loops the playlist (one song per run) and writes `logs/show_loop.pid`. It starts the button manager if buttons are enabled. `--config=x.cfg` uses another overrides file.
- `stop_music_and_lights` stops the loop, the show and the button manager, then turns all lights off.
- Leave lights on after the show with `python py/hardware_controller.py --state on --light 0,1,3` (0-based), or `python py/synchronized_lights.py --mode ambient`.
- Cron uses the Pi's time zone: `sudo raspi-config` → Localisation.
- Ansible can install these entries for you, in the show user's crontab with the env on `PATH` (`show_schedule_entries` in the inventory; see `deploy/ansible/roles/show_schedule/`). It also removes old entries from root's crontab.
- Upgrading from an old root-crontab setup? Move the entries from `sudo crontab -e` to `crontab -e`, then run `sudo chown -R $USER: ~/lightshowpi`.

When the show runs from cron, the API can't see the schedule. Tell the public page the times with `[api] public_show_start = 17:30`, `public_show_stop = 22:00` and `public_show_days`, or use free text in `public_schedule`.

## Stopping a show started the other way

- **The web UI's Stop/Pause** stops only a show the API started itself. A show started by cron keeps looping. The status and public page still see it as playing.
- **`bin/stop_music_and_lights`** stops a cron or shell-started show: the loop, the show process and the button manager. It then turns the lights off. For a show the API started, use the web UI's Stop instead, so the API's own loop doesn't start the next song.
