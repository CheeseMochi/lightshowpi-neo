"""Checks for the monitoring Ansible roles (deploy/ansible/roles/node_exporter
and metrics_server): the Grafana dashboard and provisioning files, the
Prometheus scrape config generated from the inventory, and the rpi-throttled
textfile script. Nothing here needs Ansible, Grafana or a Pi.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
jinja2 = pytest.importorskip("jinja2")

pytestmark = pytest.mark.unit

ROLES = Path(__file__).resolve().parent.parent / "deploy" / "ansible" / "roles"
NODE = ROLES / "node_exporter"
METRICS = ROLES / "metrics_server"
DASHBOARD = METRICS / "files" / "dashboards" / "lightshowpi-fleet.json"
DATASOURCE = METRICS / "files" / "provisioning" / "datasource.yml"
RULES = METRICS / "files" / "provisioning" / "alert-rules.yml"
METRICS_VARS = ROLES.parent / "group_vars" / "metrics" / "main.yml"


def _load_yaml(path):
    return yaml.safe_load(path.read_text())


def _datasource_uid():
    sources = _load_yaml(DATASOURCE)["datasources"]
    assert len(sources) == 1
    return sources[0]["uid"]


def _render(template, **context):
    """Render a role template the way Ansible does (trim_blocks on)."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(template.parent)),
        trim_blocks=True,
        undefined=jinja2.StrictUndefined,
    )
    # Ansible's bool filter, as the templates use it
    env.filters["bool"] = lambda v: v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
    env.filters["dirname"] = os.path.dirname
    context.setdefault("ansible_managed", "Ansible managed")
    return env.get_template(template.name).render(**context)


def _all_panels(dashboard):
    for panel in dashboard["panels"]:
        yield panel
        yield from panel.get("panels", [])


# --- Grafana -----------------------------------------------------------------


def test_datasource_uid_matches_role_default():
    defaults = _load_yaml(METRICS_VARS)
    assert defaults["grafana_datasource_uid"] == _datasource_uid()


def test_dashboard_panels_all_use_the_provisioned_datasource():
    uid = _datasource_uid()
    dashboard = json.loads(DASHBOARD.read_text())
    assert dashboard["uid"] == "lsp-fleet"

    for var in dashboard["templating"]["list"]:
        assert var["datasource"]["uid"] == uid

    data_panels = [p for p in _all_panels(dashboard) if p["type"] != "row"]
    assert data_panels
    for panel in data_panels:
        assert panel["datasource"]["uid"] == uid, panel["title"]
        assert panel["targets"], panel["title"]
        for target in panel["targets"]:
            assert target["datasource"]["uid"] == uid, panel["title"]
            assert target["expr"].strip(), panel["title"]

    ids = [p["id"] for p in _all_panels(dashboard)]
    assert len(ids) == len(set(ids))


def test_dashboard_repeats_a_row_per_pi_and_covers_the_metrics():
    dashboard = json.loads(DASHBOARD.read_text())
    variables = {v["name"] for v in dashboard["templating"]["list"]}
    repeated = [p for p in dashboard["panels"] if p.get("repeat")]
    assert [p["repeat"] for p in repeated] == ["instance"]
    assert "instance" in variables

    exprs = " ".join(
        t["expr"] for p in _all_panels(dashboard) for t in p.get("targets", [])
    )
    for metric in (
        "up{",
        "node_boot_time_seconds",
        "node_thermal_zone_temp",
        "rpi_undervoltage_now",
        "rpi_throttled_now",
        "node_wifi_station_signal_dbm",
        "node_network_carrier_changes_total",
        "node_filesystem_avail_bytes",
        "node_memory_MemAvailable_bytes",
        "node_systemd_unit_state",
        "lightshow_client_last_packet_age_seconds",
        "lightshow_client_relay_mismatch",
        "lightshow_client_packets_total",
    ):
        assert metric in exprs, metric


def test_alert_rules_are_well_formed():
    uid = _datasource_uid()
    doc = _load_yaml(RULES)
    assert doc["apiVersion"] == 1
    rules = [r for g in doc["groups"] for r in g["rules"]]
    uids = [r["uid"] for r in rules]
    assert len(uids) == len(set(uids))

    for rule in rules:
        assert len(rule["uid"]) <= 40
        assert rule["noDataState"] == "OK", rule["uid"]
        ref_ids = [d["refId"] for d in rule["data"]]
        assert rule["condition"] in ref_ids
        for query in rule["data"]:
            assert query["datasourceUid"] in (uid, "__expr__"), rule["uid"]
            if query["datasourceUid"] == uid:
                assert query["model"]["expr"].strip()
                assert query["model"]["instant"] is True
            else:
                assert query["model"]["expression"] in ref_ids

    by_uid = {r["uid"]: r for r in rules}
    assert set(by_uid) >= {
        "lsp-host-down",
        "lsp-undervoltage",
        "lsp-relay-mismatch",
        "lsp-client-no-packets",
        "lsp-disk-low",
        "lsp-cpu-hot",
    }
    # No "server is playing" metric yet, so the packet-age alert ships paused
    assert by_uid["lsp-client-no-packets"]["isPaused"] is True
    assert not any(r.get("isPaused") for u, r in by_uid.items() if u != "lsp-client-no-packets")
    assert by_uid["lsp-host-down"]["for"] == "5m"


def test_ntfy_contact_point_uses_the_grafana_template():
    text = _render(
        METRICS / "templates" / "ntfy-contact-point.yml.j2",
        grafana_ntfy_server="https://ntfy.sh",
        grafana_ntfy_topic="abc123",
    )
    doc = yaml.safe_load(text)
    receiver = doc["contactPoints"][0]["receivers"][0]
    assert receiver["type"] == "webhook"
    assert receiver["settings"]["url"] == "https://ntfy.sh/abc123?template=grafana"
    assert doc["policies"][0]["receiver"] == doc["contactPoints"][0]["name"]


# --- Prometheus scrape config ---------------------------------------------------


def test_scrape_config_lists_each_pi_once_with_role_labels():
    defaults = _load_yaml(METRICS_VARS)
    groups = {
        "show": ["piserver-neo"],
        "server": ["piserver-neo", "pibench-server"],
        "client": ["piclient", "pibench-client"],
        "bench": ["pibench-server", "pibench-client"],
        "metrics": ["pibench-server"],
    }
    hostvars = {
        "piserver-neo": {"ansible_host": "piserver-neo.local"},
        "piclient": {"ansible_host": "piclient-neo.local", "metrics_scrape_address": "192.168.1.50"},
        "pibench-server": {"ansible_host": "pibench-server.local"},
        "pibench-client": {},
    }
    text = _render(
        METRICS / "templates" / "prometheus.yml.j2",
        prometheus_scrape_groups=defaults["prometheus_scrape_groups"],
        prometheus_scrape_interval=defaults["prometheus_scrape_interval"],
        groups=groups,
        hostvars=hostvars,
    )
    doc = yaml.safe_load(text)
    assert doc["global"]["scrape_interval"] == "15s"
    node = next(j for j in doc["scrape_configs"] if j["job_name"] == "node")
    by_instance = {sc["labels"]["instance"]: sc for sc in node["static_configs"]}
    assert sorted(by_instance) == ["pibench-client", "pibench-server", "piclient", "piserver-neo"]

    assert by_instance["piserver-neo"]["targets"] == ["piserver-neo.local:9100"]
    assert by_instance["piclient"]["targets"] == ["192.168.1.50:9100"]
    assert by_instance["pibench-client"]["targets"] == ["pibench-client:9100"]

    roles = {i: sc["labels"]["role"] for i, sc in by_instance.items()}
    assert roles == {
        "piserver-neo": "show",
        "piclient": "client",
        "pibench-server": "bench",
        "pibench-client": "bench",
    }
    assert by_instance["piserver-neo"]["labels"]["groups"] == "server,show"


def test_scrape_config_leaves_out_hosts_with_monitoring_off():
    text = _render(
        METRICS / "templates" / "prometheus.yml.j2",
        prometheus_scrape_groups=["show", "client"],
        prometheus_scrape_interval="15s",
        groups={"show": ["piserver-neo"], "client": ["piclient"]},
        hostvars={"piserver-neo": {"node_exporter_enabled": False},
                  "piclient": {"node_exporter_enabled": True}},
    )
    node = next(j for j in yaml.safe_load(text)["scrape_configs"] if j["job_name"] == "node")
    assert [sc["labels"]["instance"] for sc in node["static_configs"]] == ["piclient"]


def test_textfile_dir_is_in_ram_and_recreated_at_boot():
    all_vars = _load_yaml(ROLES.parent / "group_vars" / "all" / "main.yml")
    assert all_vars["node_exporter_textfile_dir"].startswith("/run/")
    assert all_vars["node_exporter_enabled"] is True
    text = _render(
        NODE / "templates" / "lightshowpi-node-exporter.tmpfiles.j2",
        node_exporter_textfile_dir="/run/lightshowpi/node-exporter",
        node_exporter_textfile_group_resolved="scroce",
    )
    lines = [line.split() for line in text.splitlines() if line and not line.startswith("#")]
    assert lines == [["d", "/run/lightshowpi", "0755", "root", "root", "-"],
                     ["d", "/run/lightshowpi/node-exporter", "2775", "root", "scroce", "-"]]


def test_node_exporter_role_has_an_off_switch():
    tasks = _load_yaml(NODE / "tasks" / "main.yml")
    conditions = [str(t.get("when")) for t in tasks]
    assert any("node_exporter_enabled" in c and "not" not in c for c in conditions)
    off = next(t for t in tasks if "not (node_exporter_enabled" in str(t.get("when")))
    names = " ".join(t["name"] for t in off["block"])
    assert "Stop and disable node_exporter" in names
    assert "Stop and disable the rpi-throttled timer" in names


def test_scrape_config_with_no_hosts_is_still_valid_yaml():
    text = _render(
        METRICS / "templates" / "prometheus.yml.j2",
        prometheus_scrape_groups=["show"],
        prometheus_scrape_interval="15s",
        groups={},
        hostvars={},
    )
    node = next(j for j in yaml.safe_load(text)["scrape_configs"] if j["job_name"] == "node")
    assert node["static_configs"] == [{"targets": []}]


# --- node_exporter ---------------------------------------------------------------


def _textfile_group(override, passwd, group, lsp_user="scroce"):
    """Evaluate the role's set_fact expression with plain Jinja (dict2items stubbed)."""
    tasks = _load_yaml(NODE / "tasks" / "main.yml")
    flat = [t for top in tasks for t in (top.get("block") or [top])]
    task = next(t for t in flat if "ansible.builtin.set_fact" in t)
    expression = task["ansible.builtin.set_fact"]["node_exporter_textfile_group_resolved"]
    env = jinja2.Environment()
    env.filters["dict2items"] = lambda d: [{"key": k, "value": v} for k, v in d.items()]
    return env.from_string(expression).render(
        node_exporter_textfile_group=override,
        lsp_user=lsp_user,
        ansible_facts={"getent_passwd": passwd, "getent_group": group},
    )


def test_textfile_group_is_the_show_users_primary_group():
    # getent passwd: [password, uid, gid, gecos, home, shell]; group: [password, gid, members]
    passwd = {"scroce": ["x", "1000", "1001", "", "/home/scroce", "/bin/bash"]}
    group = {"scroce": ["x", "1000", ""], "staff": ["x", "1001", ""], "video": ["x", "44", "scroce"]}
    assert _textfile_group("", passwd, group) == "staff"
    assert _textfile_group("lsp", passwd, group) == "lsp"
    assert _textfile_group("", {}, group) == "root"


def test_node_exporter_args_enable_the_extra_collectors():
    defaults = _load_yaml(NODE / "defaults" / "main.yml")
    text = _render(
        NODE / "templates" / "prometheus-node-exporter.default.j2",
        node_exporter_textfile_dir="/run/lightshowpi/node-exporter",
        **{k: v for k, v in defaults.items() if k.startswith("node_exporter_")},
    )
    args_line = next(line for line in text.splitlines() if line.startswith("ARGS="))
    args = args_line.removeprefix('ARGS="').removesuffix('"').split()
    assert "--collector.wifi" in args
    assert "--collector.systemd" in args
    assert "--collector.textfile.directory=/run/lightshowpi/node-exporter" in args
    assert "--collector.systemd.unit-include=(lightshowpi|cloudflared|ssh).*" in args
    assert all(a.startswith("--") for a in args)


SCRIPT = NODE / "files" / "rpi-throttled-textfile"


def _fake_vcgencmd(bin_dir, output, exit_code=0):
    fake = bin_dir / "vcgencmd"
    fake.write_text(f"#!/bin/sh\necho '{output}'\nexit {exit_code}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)


def _run_script(tmp_path, bin_dir):
    out_dir = tmp_path / "textfile"
    out_dir.mkdir()
    env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
    result = subprocess.run(
        [shutil.which("bash"), str(SCRIPT), str(out_dir)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result, out_dir


def _parse_prom(text):
    values = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            name, value = line.split()
            values[name] = int(value)
    return values


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_rpi_throttled_script_decodes_the_bits(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_vcgencmd(bin_dir, "throttled=0x50005")
    result, out_dir = _run_script(tmp_path, bin_dir)
    assert result.returncode == 0, result.stderr
    # Only the final file: the temp file was renamed into place
    assert [p.name for p in out_dir.iterdir()] == ["rpi_throttled.prom"]
    values = _parse_prom((out_dir / "rpi_throttled.prom").read_text())
    assert values["rpi_throttled_raw"] == 0x50005
    assert values["rpi_undervoltage_now"] == 1
    assert values["rpi_freq_capped_now"] == 0
    assert values["rpi_throttled_now"] == 1
    assert values["rpi_soft_temp_limit_now"] == 0
    assert values["rpi_undervoltage_occurred"] == 1
    assert values["rpi_freq_capped_occurred"] == 0
    assert values["rpi_throttled_occurred"] == 1
    assert values["rpi_soft_temp_limit_occurred"] == 0
    assert values["rpi_throttled_updated_timestamp_seconds"] > 0


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("output, exit_code", [("garbage", 0), ("VCHI init failed", 1)])
def test_rpi_throttled_script_writes_nothing_on_bad_output(tmp_path, output, exit_code):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _fake_vcgencmd(bin_dir, output, exit_code)
    result, out_dir = _run_script(tmp_path, bin_dir)
    assert result.returncode == 0
    assert list(out_dir.iterdir()) == []


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_rpi_throttled_script_without_vcgencmd_writes_nothing(tmp_path):
    empty_bin = tmp_path / "bin"
    empty_bin.mkdir()
    if shutil.which("vcgencmd", path="/usr/bin:/bin"):
        pytest.skip("vcgencmd is installed on this machine")
    result, out_dir = _run_script(tmp_path, empty_bin)
    assert result.returncode == 0
    assert list(out_dir.iterdir()) == []


def test_task_files_never_use_ansible_managed():
    """ansible_managed exists only inside the template module; in a task's
    copy content it fails with "'ansible_managed' is undefined"."""
    offenders = [
        str(path.relative_to(ROLES))
        for path in ROLES.glob("*/tasks/*.yml")
        if "ansible_managed" in path.read_text()
    ]
    assert offenders == []
