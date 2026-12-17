"""The lightshow doctor (api/services/doctor.py) against fixture inputs."""

from collections import namedtuple

import pytest

from api.services import doctor

KEYS = {"id", "title", "status", "summary", "hint"}
Usage = namedtuple("Usage", "total used free")

NODE_METRICS = """\
# HELP node_wifi_station_signal_dbm The current WiFi signal strength, in decibel-milliwatts (dBm).
# TYPE node_wifi_station_signal_dbm gauge
node_wifi_station_signal_dbm{device="wlan0",mac_address="aa:bb:cc:dd:ee:ff"} -58
node_network_carrier_changes_total{device="eth0"} 1
node_network_carrier_changes_total{device="wlan0"} 4
node_thermal_zone_temp{type="cpu-thermal",zone="0"} 52.1
node_thermal_zone_temp{type="gpu",zone="1"} 49.0
node_timex_sync_status 1
node_memory_MemAvailable_bytes 3.5e+08
node_boot_time_seconds 1.7e+09
node_time_seconds 1.7000864e+09
node_filesystem_avail_bytes{device="/dev/root",fstype="ext4",mountpoint="/"} 1.2e10 1700000000000
weird_label{path="a b,c}d"} NaN
"""

PROC_WIRELESS = """\
Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE
 face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22
 wlan0: 0000   34.  -76.  -256        0      0      0      0     78        0
"""


class FakeProbe:
    """Every system read is a plain attribute the test sets."""

    def __init__(self, **kw):
        self.status = kw.get("status")
        self.enabled = kw.get("status_enabled", True)
        self.metrics = kw.get("metrics")
        self.files = kw.get("files", {})
        self.commands = kw.get("commands", {})
        self.health = kw.get("health")
        self.configured = kw.get("server_configured", True)
        self.process = kw.get("process", {"state": "managed", "gave_up": False})
        self.boot = kw.get("boot", "boot-1")
        self.usage = kw.get("usage", Usage(100, 50, 50))
        self.mono_now = kw.get("mono", 1000.0)
        self.wall_now = kw.get("now", 1.7e9)

    def read_status_file(self):
        return self.status

    def status_enabled(self):
        return self.enabled

    def node_metrics(self):
        return doctor.parse_prometheus(self.metrics) if self.metrics is not None else None

    def read_file(self, path):
        return self.files.get(path)

    def run(self, argv, timeout=3.0):
        return self.commands.get(" ".join(argv))

    def now(self):
        return self.wall_now

    def mono(self):
        return self.mono_now

    def boot_id(self):
        return self.boot

    def disk_usage(self):
        return self.usage

    def server_configured(self):
        return self.configured

    def server_health(self):
        return self.health

    def show_process(self):
        return self.process


def status(**kw):
    base = {"schema": 1, "running": True, "pid": 1234, "boot_id": "boot-1",
            "written_mono": 999.0, "last_packet_age_s": 0.2, "last_packet_mono": 998.8,
            "expected": [True, False, True], "relay_readback": [1, 0, 1],
            "relay_mismatch": 0}
    base.update(kw)
    return base


@pytest.fixture(autouse=True)
def fresh_state():
    doctor.reset_state()
    yield
    doctor.reset_state()


@pytest.mark.unit
class TestPrometheusParser:

    def test_parse(self):
        m = doctor.parse_prometheus(NODE_METRICS)
        assert doctor.metric_value(m, "node_wifi_station_signal_dbm", device="wlan0") == -58
        assert doctor.metric_value(m, "node_network_carrier_changes_total", device="wlan0") == 4
        assert doctor.metric_value(m, "node_memory_MemAvailable_bytes") == 3.5e8
        # trailing timestamp ignored
        assert doctor.metric_value(m, "node_filesystem_avail_bytes", mountpoint="/") == 1.2e10
        # label values with spaces, commas and braces; NaN skipped by metric_value
        assert m["weird_label"][0][0] == {"path": "a b,c}d"}
        assert doctor.metric_value(m, "weird_label") is None
        assert sorted(doctor.metric_values(m, "node_thermal_zone_temp")) == [49.0, 52.1]

    def test_garbage_is_skipped(self):
        m = doctor.parse_prometheus("not a metric\n{x=\"1\"} 2\nok 1\nbad_value abc\n")
        assert m == {"ok": [({}, 1.0)]}

    def test_escaped_quotes(self):
        m = doctor.parse_prometheus('x{a="say \\"hi\\""} +Inf\n')
        assert m["x"][0] == ({"a": 'say "hi"'}, float("inf"))


@pytest.mark.unit
class TestShowProcess:

    @pytest.mark.parametrize("process,expected", [
        ({"state": "managed", "gave_up": False}, "ok"),
        ({"state": "adopted", "gave_up": False}, "ok"),
        ({"state": "stopped", "gave_up": False}, "fail"),
        ({"state": "duplicate", "gave_up": False}, "fail"),
        ({"state": "managed", "gave_up": True}, "fail"),
        (None, "skip"),
    ])
    def test_states(self, process, expected):
        res = doctor.check_show_process(FakeProbe(process=process))
        assert set(res) == KEYS and res["status"] == expected

    def test_stopped_message_is_plain(self):
        res = doctor.check_show_process(FakeProbe(process={"state": "stopped"}))
        assert res["summary"] == "The lights program isn't running."
        assert res["hint"].startswith("Press Restart show.")


@pytest.mark.unit
class TestStatusFresh:

    def test_fresh(self):
        assert doctor.check_status_fresh(FakeProbe(status=status()))["status"] == "ok"

    def test_stale_same_boot_is_frozen(self):
        res = doctor.check_status_fresh(FakeProbe(status=status(written_mono=990.0)))
        assert res["status"] == "fail" and "frozen" in res["summary"]

    def test_other_boot(self):
        res = doctor.check_status_fresh(FakeProbe(status=status(boot_id="old", written_mono=1.0)))
        assert res["status"] == "warn"

    def test_incomplete_report_is_warn(self):
        res = doctor.check_status_fresh(FakeProbe(status={"schema": 1}))
        assert res["status"] == "warn" and "incomplete" in res["summary"]

    def test_missing_when_disabled_is_skip(self):
        assert doctor.check_status_fresh(
            FakeProbe(status=None, status_enabled=False))["status"] == "skip"

    def test_missing_when_enabled_is_warn(self):
        assert doctor.check_status_fresh(FakeProbe(status=None))["status"] == "warn"


@pytest.mark.unit
class TestPackets:

    def test_recent_packets(self):
        assert doctor.check_packets(FakeProbe(status=status()))["status"] == "ok"

    def test_age_includes_time_since_write(self):
        # 8 s old when written, written 3 s ago: 11 s > 10
        probe = FakeProbe(status=status(last_packet_age_s=8.0, written_mono=997.0),
                          health={"lightshow_state": "playing"})
        assert doctor.check_packets(probe)["status"] == "fail"

    def test_quiet_while_server_plays_is_fail(self):
        probe = FakeProbe(status=status(last_packet_age_s=60.0),
                          health={"lightshow_state": "playing"})
        res = doctor.check_packets(probe)
        assert res["status"] == "fail" and "playing" in res["summary"]

    def test_quiet_while_server_idle_is_ok(self):
        probe = FakeProbe(status=status(last_packet_age_s=60.0),
                          health={"lightshow_state": "idle"})
        res = doctor.check_packets(probe)
        assert res["status"] == "ok" and "idle" in res["summary"]

    def test_never_any_packets_while_playing(self):
        probe = FakeProbe(status=status(last_packet_age_s=None, last_packet_mono=None),
                          health={"lightshow_state": "playing"})
        assert doctor.check_packets(probe)["status"] == "fail"

    def test_server_unreachable_is_warn(self):
        probe = FakeProbe(status=status(last_packet_age_s=60.0), health=None)
        assert doctor.check_packets(probe)["status"] == "warn"

    def test_no_server_configured_is_warn(self):
        probe = FakeProbe(status=status(last_packet_age_s=60.0), server_configured=False)
        assert doctor.check_packets(probe)["status"] == "warn"

    def test_no_status_is_skip(self):
        assert doctor.check_packets(FakeProbe(status=None))["status"] == "skip"


@pytest.mark.unit
class TestServerReachable:

    def test_reachable(self):
        res = doctor.check_server_reachable(FakeProbe(health={"lightshow_state": "playing"}))
        assert res["status"] == "ok" and "playing" in res["summary"]

    def test_unreachable(self):
        res = doctor.check_server_reachable(FakeProbe(health=None))
        assert res["status"] == "warn"
        assert res["summary"] == "Can't reach the main show box."

    def test_not_configured(self):
        assert doctor.check_server_reachable(
            FakeProbe(server_configured=False))["status"] == "skip"

    def test_url(self):
        assert doctor.server_health_url("piserver", 8000) == "http://piserver:8000/api/health"
        assert doctor.server_health_url("fe80::1", 8000) == "http://[fe80::1]:8000/api/health"
        assert doctor.server_health_url("", 8000) is None


@pytest.mark.unit
class TestWifi:

    def iw(self, state="off"):
        return {"iw dev wlan0 get power_save": (0, f"Power save: {state}\n")}

    def test_node_metrics_signal_ok(self):
        res = doctor.check_wifi(FakeProbe(metrics=NODE_METRICS, commands=self.iw()))
        assert res["status"] == "ok" and "-58" in res["summary"]

    def test_proc_wireless_fallback(self):
        probe = FakeProbe(metrics=None, files={"/proc/net/wireless": PROC_WIRELESS},
                          commands=self.iw())
        res = doctor.check_wifi(probe)
        assert res["status"] == "warn" and "-76" in res["summary"]

    @pytest.mark.parametrize("dbm,expected", [(-65, "ok"), (-71, "warn"), (-85, "fail")])
    def test_thresholds(self, dbm, expected):
        metrics = f'node_wifi_station_signal_dbm{{device="wlan0"}} {dbm}\n'
        assert doctor.check_wifi(FakeProbe(metrics=metrics,
                                           commands=self.iw()))["status"] == expected

    def test_power_save_on_is_warn(self):
        res = doctor.check_wifi(FakeProbe(metrics=NODE_METRICS, commands=self.iw("on")))
        assert res["status"] == "warn" and "power saving" in res["summary"]

    def test_no_wifi_is_skip(self):
        assert doctor.check_wifi(FakeProbe(metrics="", files={}))["status"] == "skip"

    def test_carrier_changes_in_the_last_hour(self):
        def probe(count, mono):
            metrics = ('node_wifi_station_signal_dbm{device="wlan0"} -50\n'
                       f'node_network_carrier_changes_total{{device="wlan0"}} {count}\n')
            return FakeProbe(metrics=metrics, mono=mono, commands=self.iw())
        assert doctor.check_wifi(probe(10, 0.0))["status"] == "ok"      # first sample
        assert doctor.check_wifi(probe(11, 600.0))["status"] == "ok"    # 1 drop
        res = doctor.check_wifi(probe(14, 1200.0))                      # 4 drops
        assert res["status"] == "warn" and "4 times" in res["summary"]
        # An hour later the old samples age out
        assert doctor.check_wifi(probe(14, 5000.0))["status"] == "ok"

    def test_counter_reset_is_not_negative(self):
        def probe(count, mono):
            metrics = f'node_network_carrier_changes_total{{device="wlan0"}} {count}\n' \
                      'node_wifi_station_signal_dbm{device="wlan0"} -50\n'
            return FakeProbe(metrics=metrics, mono=mono, commands=self.iw())
        doctor.check_wifi(probe(50, 0.0))
        assert doctor.check_wifi(probe(2, 10.0))["status"] == "ok"


@pytest.mark.unit
class TestThrottle:

    def vc(self, value):
        return {"vcgencmd get_throttled": (0, f"throttled={value}\n")}

    def test_parse(self):
        assert doctor.parse_throttled("throttled=0x50005") == 0x50005
        assert doctor.parse_throttled("throttled=0x0") == 0
        assert doctor.parse_throttled("nope") is None

    def test_undervoltage_now_is_fail(self):
        res = doctor.check_throttle(FakeProbe(commands=self.vc("0x50005")))
        assert res["status"] == "fail" and "too weak" in res["summary"]

    def test_occurred_is_warn(self):
        res = doctor.check_throttle(FakeProbe(commands=self.vc("0x50000")))
        assert res["status"] == "warn" and "too weak" in res["summary"]

    def test_throttled_now_is_fail(self):
        assert doctor.check_throttle(FakeProbe(commands=self.vc("0x4")))["status"] == "fail"

    def test_clean(self):
        assert doctor.check_throttle(FakeProbe(commands=self.vc("0x0")))["status"] == "ok"

    def test_missing_vcgencmd_is_skip(self):
        assert doctor.check_throttle(FakeProbe(commands={}))["status"] == "skip"

    def test_node_metrics_bits(self):
        probe = FakeProbe(metrics="rpi_throttled 327680\n")  # 0x50000
        assert doctor.check_throttle(probe)["status"] == "warn"

    def test_node_metrics_named(self):
        probe = FakeProbe(metrics="rpi_undervoltage_now 1\nrpi_undervoltage_occurred 1\n")
        assert doctor.check_throttle(probe)["status"] == "fail"


@pytest.mark.unit
class TestCpuTemp:

    @pytest.mark.parametrize("millideg,expected", [("52000", "ok"), ("76000", "warn"),
                                                   ("83500", "fail")])
    def test_sysfs(self, millideg, expected):
        probe = FakeProbe(files={"/sys/class/thermal/thermal_zone0/temp": millideg + "\n"})
        assert doctor.check_cpu_temp(probe)["status"] == expected

    def test_node_metrics_hottest_zone(self):
        res = doctor.check_cpu_temp(FakeProbe(metrics=NODE_METRICS))
        assert res["status"] == "ok" and "52" in res["summary"]

    def test_missing(self):
        assert doctor.check_cpu_temp(FakeProbe())["status"] == "skip"


@pytest.mark.unit
class TestDisk:

    @pytest.mark.parametrize("free,expected", [(50, "ok"), (8, "warn"), (2, "fail")])
    def test_thresholds(self, free, expected):
        probe = FakeProbe(usage=Usage(100, 100 - free, free))
        assert doctor.check_disk(probe)["status"] == expected


@pytest.mark.unit
class TestClock:

    def test_node_metrics(self):
        assert doctor.check_clock(FakeProbe(metrics=NODE_METRICS))["status"] == "ok"
        assert doctor.check_clock(
            FakeProbe(metrics="node_timex_sync_status 0\n"))["status"] == "warn"

    @pytest.mark.parametrize("out,expected", [("yes\n", "ok"), ("no\n", "warn")])
    def test_timedatectl(self, out, expected):
        cmd = {"timedatectl show -p NTPSynchronized --value": (0, out)}
        assert doctor.check_clock(FakeProbe(commands=cmd))["status"] == expected

    def test_missing(self):
        assert doctor.check_clock(FakeProbe())["status"] == "skip"


@pytest.mark.unit
class TestRelays:

    def test_match(self):
        res = doctor.check_relays(FakeProbe(status=status()))
        assert res["status"] == "ok"
        assert "welded" in res["hint"] and "unplug" in res["hint"]

    def test_one_mismatch_names_the_light(self):
        probe = FakeProbe(status=status(relay_readback=[1, 1, 1], relay_mismatch=1))
        res = doctor.check_relays(probe)
        assert res["status"] == "fail"
        assert res["summary"] == "Light 2 isn't doing what the show asked."
        assert "unplug" in res["hint"]

    def test_several_mismatches(self):
        probe = FakeProbe(status=status(relay_readback=[0, 1, 1], relay_mismatch=2))
        assert "Lights 1, 2" in doctor.check_relays(probe)["summary"]

    def test_mismatch_count_without_detail(self):
        probe = FakeProbe(status=status(relay_mismatch=1))
        res = doctor.check_relays(probe)
        assert res["status"] == "fail" and "Some lights" in res["summary"]

    def test_no_readback_is_skip(self):
        probe = FakeProbe(status=status(relay_readback=None, relay_mismatch=None))
        assert doctor.check_relays(probe)["status"] == "skip"
        assert doctor.check_relays(FakeProbe(status=None))["status"] == "skip"


@pytest.mark.unit
class TestMemoryAndUptime:

    def test_memory_node_metrics(self):
        assert doctor.check_memory(FakeProbe(metrics=NODE_METRICS))["status"] == "ok"

    def test_memory_low_from_proc(self):
        probe = FakeProbe(files={"/proc/meminfo": "MemTotal: 900000 kB\nMemAvailable: 40000 kB\n"})
        assert doctor.check_memory(probe)["status"] == "warn"

    def test_uptime_from_node_metrics(self):
        res = doctor.check_uptime(FakeProbe(metrics=NODE_METRICS))  # 86400 s
        assert res["status"] == "ok" and "24 hours" in res["summary"]

    def test_recent_reboot_is_warn(self):
        res = doctor.check_uptime(FakeProbe(files={"/proc/uptime": "120.5 300.0\n"}))
        assert res["status"] == "warn" and "restarted recently" in res["summary"]

    def test_missing(self):
        assert doctor.check_memory(FakeProbe())["status"] == "skip"
        assert doctor.check_uptime(FakeProbe())["status"] == "skip"


@pytest.mark.unit
class TestRunDoctor:

    def healthy(self, **kw):
        base = dict(status=status(), metrics=NODE_METRICS,
                    health={"lightshow_state": "playing"},
                    commands={"iw dev wlan0 get power_save": (0, "Power save: off\n"),
                              "vcgencmd get_throttled": (0, "throttled=0x0\n")})
        base.update(kw)
        return FakeProbe(**base)

    def test_all_ok(self):
        report = doctor.run_doctor(self.healthy())
        assert report["overall"] == "ok"
        assert report["generated_at"] == 1.7e9
        ids = [c["id"] for c in report["checks"]]
        assert ids == ["show_process", "status_fresh", "packets", "server_reachable", "relays",
                       "wifi", "throttle", "cpu_temp", "disk", "clock", "memory", "uptime"]
        for c in report["checks"]:
            assert set(c) == KEYS
            assert c["status"] == "ok", c

    def test_overall_is_the_worst(self):
        assert doctor.overall_status([{"status": "ok"}, {"status": "skip"}]) == "ok"
        assert doctor.overall_status([{"status": "warn"}, {"status": "ok"}]) == "warn"
        assert doctor.overall_status([{"status": "warn"}, {"status": "fail"},
                                      {"status": "ok"}]) == "fail"
        assert doctor.overall_status([{"status": "skip"}]) == "ok"
        report = doctor.run_doctor(self.healthy(commands={
            "vcgencmd get_throttled": (0, "throttled=0x50000\n")}))
        assert report["overall"] == "warn"

    def test_exceptions_become_skip(self):
        def broken(probe):
            raise ValueError("boom")
        report = doctor.run_doctor(self.healthy(), checks=[broken, doctor.check_disk])
        assert report["checks"][0]["status"] == "skip"
        assert report["checks"][0]["summary"] == "check failed"
        assert set(report["checks"][0]) == KEYS
        assert report["checks"][1]["status"] == "ok"

    def test_probe_errors_become_skip(self):
        class Exploding(FakeProbe):
            def node_metrics(self):
                raise OSError("boom")
        report = doctor.run_doctor(Exploding(status=status()))
        by_id = {c["id"]: c for c in report["checks"]}
        assert by_id["cpu_temp"]["status"] == "skip"
        assert by_id["cpu_temp"]["id"] == "cpu_temp"
        assert by_id["show_process"]["status"] == "ok"

    def test_reads_are_cached_per_run(self):
        calls = []

        class Counting(FakeProbe):
            def node_metrics(self):
                calls.append(1)
                return super().node_metrics()
        doctor.run_doctor(Counting(metrics=NODE_METRICS, status=status()))
        assert len(calls) == 1


@pytest.mark.unit
class TestRealProbe:

    def test_reads_missing_things_without_raising(self, tmp_path):
        probe = doctor.Probe(status_file=str(tmp_path / "none.json"),
                             metrics_url="http://127.0.0.1:9/metrics", server_url=None)
        assert probe.read_status_file() is None
        assert probe.node_metrics() is None
        assert probe.server_health() is None
        assert probe.server_configured() is False
        assert probe.read_file(str(tmp_path / "nope")) is None
        assert probe.run(["definitely-not-a-command-xyz"]) is None
        assert probe.show_process() is None

    def test_status_file(self, tmp_path):
        path = tmp_path / "s.json"
        path.write_text('{"schema": 1}')
        assert doctor.Probe(status_file=str(path)).read_status_file() == {"schema": 1}
        path.write_text("[1]")
        assert doctor.Probe(status_file=str(path)).read_status_file() is None
