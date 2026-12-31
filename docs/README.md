# LightShowPi Neo documentation

LightShowPi Neo creates light shows synced to music on a Raspberry Pi 3, 4 or 5. It is a fork of [LightShowPi](https://www.lightshowpi.org/) that adds (and removes) features to keep the project modern and stable on current and future hardware.

## Start here

1. [Hardware](hardware.md): what to buy, how to wire it, pin numbering, what works.
2. [Software setup](setup.md): install on the Pi (by hand or with Ansible), the API and web UI, adding music.
3. [Configuration reference](configuration.md): every setting in `defaults.cfg`, LED config files and per-song files.

## How-to guides

- [Add GPIO (relay) lights](howto/gpio-lights.md)
- [Add LED (pixel) lights over sACN](howto/led-lights.md)
- [Add Nanoleaf lights](howto/nanoleaf.md)
- [Songs, playlists and sequences](howto/songs-and-sequences.md)
- [Use the pattern lab](howto/pattern-lab.md) to compose sequences on a Mac
- [Add buttons](howto/buttons.md)
- [Schedule the show](howto/scheduling.md)
- [New Year's show](howto/new-year-show.md)
- [Multi-Pi shows](howto/multi-pi.md)
- [The client box page](howto/client-box.md): a how-to for the neighbor who hosts a client Pi
- Public page, Cloudflare tunnel and cloud Worker: [deploy/README.md](../deploy/README.md)

## Running it

- [Maintenance](maintenance.md): updates, backups, seasonal checklist, security
- [Monitoring](monitoring.md): Prometheus and Grafana dashboard for every Pi, alerts on your phone
- [Troubleshooting](troubleshooting.md): where the logs are, debugging step by step, common problems, known issues
- [FAQ](faq.md)

## How it works

LightShowPi Neo takes music in and creates a light show to go with it automatically. No programming is needed: set up the hardware and software, load some music, and it does the rest.

The original LightShowPi uses a Fast Fourier Transform (FFT) to split the music into frequency bands, one band per light channel. The lowest notes drive one set of lights, the highest notes another, and the notes in between are spread across as many channels as you have. Louder turns a channel on (or brighter), quieter turns it off. The first time a song plays, LightShowPi analyses it and saves the result in a `.sync` cache file next to the song. It then plays the music while switching relays wired to the Pi's GPIO pins. You never have to synchronise lights to music by hand.

Neo keeps that FFT show and can also play pre-composed sequences per song, made by the [pattern lab](howto/pattern-lab.md).

### What changed from LightShowPi

| Area | LightShowPi | LightShowPi Neo |
|---|---|---|
| Music | Song files, audio-in, streaming. Output to speakers or the Pi's own FM transmitter. | Song files, audio-in, streaming. Output to speakers; use an external FM transmitter for radio. |
| Controllers | Many Raspberry Pi generations, GPIO expanders (MCP23017 etc.). | Raspberry Pi 3, 4 and 5. Modern GPIO through lgpio. Expanders not yet supported. |
| Networking | Server/client over its own UDP protocol. | The original protocol plus standard sACN (E1.31) between Pis. |
| Show | FFT settings, PWM dimming, pre/post-show, channel mapping, custom CSV sequences. | All of that, plus per-song sequence variants composed offline from beats, onsets and instrument stems ([pattern lab](howto/pattern-lab.md)). |
| Interfaces | Microweb page, SMS/Twitter song requests. | A REST API with an admin web UI (schedules, songs, config editor, test mode, show history) and a public "now playing" page. Physical buttons. |
| Lights | Mechanical and solid-state relays. LED strips over SPI, USB serial or sACN. | Relays. LED strips and matrices over sACN. Nanoleaf over Wi-Fi. SPI and USB serial LEDs were dropped (their library can't be installed). |
| Deployment | Install script. | Install script, or Ansible for the Pis and Terraform/Cloudflare for remote and public web access. |

## How it fits together

```
            music/ + playlist                     config/overrides.cfg (+ LED and per-song .cfg)
                    │                                         │
                    ▼                                         ▼
   ┌───────────────────────────────── py/synchronized_lights.py ─────────────────────────────────┐
   │ decode audio ─► FFT (or CSV sequence) ─► channel levels ─► GPIO relays (lgpio)              │
   │                                                          ├─► LED outputs: sACN, Nanoleaf    │
   │                                                          └─► network clients (sACN)         │
   └──────────────────────────────────────────▲─────────────────────────────────────────────────┘
                                              │ starts/stops, reads config/state.cfg
         cron (bin/start_music_and_lights) ───┤
         buttons (py/buttonmanager.py) ───────┤
         API + web UI (api/, web/) ───────────┘  ── public page, schedules, Songs, Config, Devices, Activity
```

- The show plays one song per process; a loop (cron script or API) starts the next.
- Shared runtime state is in `config/state.cfg`; show history is in `data/events.db`.
- The pattern lab (`research/`) runs on a Mac and only produces CSV files for the Pi.

## Other docs in the repo

- [README.md](../README.md): project overview.
- [CHANGELOG.md](../CHANGELOG.md), [RELEASE_NOTES.md](../RELEASE_NOTES.md), [ROADMAP.md](../ROADMAP.md).
- [systemd/README.md](../systemd/README.md): service units.
- [tests/README.md](../tests/README.md): the test suite and bench tests.
- [docs/bench/SACN_BENCH.md](bench/SACN_BENCH.md): multi-Pi sACN bench procedure.
- [research/README.md](../research/README.md), [docs/research/](research/): pattern lab internals.
