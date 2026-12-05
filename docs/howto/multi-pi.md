# Multi-Pi shows

One **server** Pi plays the music and sends every channel's level over the network. Any number of **client** Pis receive the levels and drive their own relays. Use this for more channels, or for props too far from the main Pi to wire.

Use the **sACN** family (`sacn_server`/`sacn_client`). The legacy `server`/`client` (pickle over UDP) still exists for old setups.

## Server

```ini
[network]
networking = sacn_server
sacn_address = 192.168.1.21,192.168.1.22   # client IPs; strongly recommended on Wi-Fi
universe_start = 100
```

Blank `sacn_address` broadcasts, and `enable_multicast = True` multicasts instead. On Wi-Fi, unicast is much more reliable: unicast frames are acknowledged and retried, while broadcast frames are sent once at the slowest rate.

To send the clients channels the server has no relays for, give the server extra channels. One way is extra entries in `gpio_pins` using unused numbers (e.g. `100,101,…`); another is an EXTEND LED config.

## Client

```ini
[network]
networking = sacn_client
universe_start = 100            # same as the server
channels = 8,9,10,11,12,13,14,15  # 0-based server channels for local channels 0..7
```

- Blank `channels` mirrors the server: local channel *i* plays server channel *i*.
- A negative entry leaves that local channel unused.
- `get_overrides = True` also applies the server's per-song always-on/off/invert overrides (`network_always_on` etc. in the song's `.cfg`).

Start the client:

```bash
./bin/start_lightshow_client      # checks networking is a client mode, then runs the show
./bin/stop_lightshow_client
```

Or run `python py/synchronized_lights.py`. In client mode it waits for packets instead of playing music. Clients don't need the API.

## Client web page

With the API running on the client, `http://<client>.local:8000` is a phone-friendly status page with restart, light-test and reboot buttons. The server's admin UI reaches the same page under **Clients**. See [The client box page](client-box.md).

## Check

On the client, while the server plays (stop the client first, because they share port 5568):

```bash
python3 tools/sacn_monitor.py --seconds 30 --universe 100 --min-fps 8   # ends with PASS
```

The log lines to look for, in `logs/music_and_lights.play.dbg`:

- server: `sACN server mode - unicast to <IP>:5568`
- client: `sACN client mode starting`, `Client channels mapped as …`

A full bench procedure is in [docs/bench/SACN_BENCH.md](../bench/SACN_BENCH.md).

## Limits

Neo's E1.31 sender skips sync, termination and keepalive packets, so it isn't yet a drop-in source for xLights/Falcon players. Pixel controllers driven by LED configs are fine.
