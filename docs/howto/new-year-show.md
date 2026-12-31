# New Year's show

`bin/start_new_year_show` stops the running show, counts down to midnight on every light, sets off fireworks and turns everything off.

| | Until 1:00 to go | Last minute | Last 10 seconds | After midnight |
|---|---|---|---|---|
| LED grid | the year over M:SS | a ball slides down a pole next to the seconds | big red digits | HAPPY + the year, then fireworks |
| Strips, Nanoleaf | gold shimmer | a gold bar fills from both ends | the bar beats each second | a flash, then each firework's colour where it bursts |
| Relays, client Pis | on | on | blink off on each second | a few channels per firework |

It follows the Pi's clock, so zero is midnight whenever you start it. Check the clock and time zone with `timedatectl`.

## Rehearse

```bash
bin/start_new_year_show --rehearse 75 --minutes 1 --audio music/song.mp3
```

Midnight is 75 seconds away. It stops the running show, so start that again afterwards.

## Options

- `--audio FILE`: starts the file at zero, on `[lightshow] audio_out_card`. Relative paths start at the repo. The speakers' relay is switched on 5 seconds before. `[buttons] audio_auto_shutoff` still applies, so a song longer than that stops early. If the file or sound card fails, the lights carry on in silence.
- `--audio-lead SECONDS`: starts that file earlier, for a song with its own countdown. With `10`, it starts as the lights show 10. Everything timed to the song (speakers on, button music off) moves with it.
- `--playlist FILE`: songs for the buttons, see below.
- `--minutes N`: minutes of fireworks (default 5). A longer song extends them.

The LED configs in `led_config` are used as they are, at their `max_brightness`; the grid's countdown uses `idle_brightness` when it is set. `always_on_channels` and `always_off_channels` apply to the relays.

## Buttons

With `--playlist` (the usual [playlist format](songs-and-sequences.md)), visitors can play music during the show, with the physical buttons or the web UI's:

- **Skip or audio** starts the music. The songs follow each other until the speakers go off. Holding **repeat** starts it too, and keeps the speakers on.
- **Skip** while a song plays goes to the next one. It never ends the show.
- **Audio** while a song plays turns the music off, as in a normal show. So does `audio_auto_shutoff`; the next press starts the next song.

With `--audio`, the music stops 10 seconds before that song starts, and the song starts on time whatever was pressed. Afterwards the buttons play the playlist again. Without `--audio`, the music carries on through midnight. The songs don't change the lights.

## Schedule it

```cron
50 23 31 12 * $SYNCHRONIZED_LIGHTS_HOME/bin/start_new_year_show --audio music/song.mp3 --playlist music/party.playlist >> $SYNCHRONIZED_LIGHTS_HOME/logs/cron.log 2>&1
```

**Anything that stops the show at midnight also stops this one.** Move or guard such cron entries for the night (with the right year), and check the web UI's schedules too:

```cron
0 0 * * * [ "$(date -I)" = 2027-01-01 ] || $SYNCHRONIZED_LIGHTS_HOME/bin/stop_music_and_lights
```

Add a plain `20 0 1 1 * …/bin/stop_music_and_lights` as well, so the playlist can't run all night if the New Year's show fails to start.

`bin/stop_music_and_lights` ends it early.
