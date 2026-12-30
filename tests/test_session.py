"""Exercise the flight runner with deterministic simulator I/O and real local leases."""

from datetime import datetime, timedelta
import hashlib
import json
import socket
import subprocess
import sys

import pytest

from flight_samples import MS, flight_events


METRICS = {"hover_s", "minimum_rise_m", "horizontal_drift_m", "vertical_range_m", "landing_error_m"}
RESULT_FIELDS = METRICS | {
    "schema", "run_id", "started_utc", "vehicle", "sensors", "status", "code", "receipt_sha256",
    "platform", "pilot_sha256", "frames_valid", "cleanup", "reason",
}


class Runtime:
    """Only the native I/O is scripted. The runner owns deadlines, scoring, records and leases."""

    def __init__(self, platform="windows-x64", *, fault=None):
        self.platform = platform
        self.fault = fault
        self.now = 17.0
        self.verified = False
        self.lease = self.argv = self.stop_budget = None
        self.waits = self.polls = 0
        self.events = [{k: v for k, v in e.items() if k not in {"run_id", "seq", "wall_ms"}}
                       for e in flight_events(rendered=platform == "windows-x64")]

    def verify(self, root, path):
        assert path == root / "out/sample/receipt.json"
        if self.fault == "stale":
            raise ValueError("stale sample receipt")
        self.verified = True
        return json.loads(path.read_bytes())

    def monotonic(self):
        return self.now

    def start(self, lease, *, tick_ns):
        assert self.verified and tick_ns == 3_000_000
        assert lease.host == "127.0.0.1"
        assert lease.work_dir.is_absolute() and lease.work_dir.is_dir()
        self.lease = lease
        if self.fault == "startup":
            raise RuntimeError("controller exited during startup")

    def ready(self):
        self.waits += 1
        assert self.waits <= 10, "launcher did not enforce its wall deadline"
        if self.fault == "warmup":
            self.now += 301
            return None
        self.now += 1
        return [e for e in self.events if e["sim_ns"] <= 1005 * MS]

    def launch_pilot(self, argv):
        self.argv = list(map(str, argv))
        self.pilot_start = self.now

    def poll(self):
        """Return observer and pilot messages and the pilot's exit code, if available."""
        self.polls += 1
        assert self.polls <= 10, "runner did not enforce the pilot wall deadline"
        if self.fault == "hang":
            self.now += 61
            return [], None
        self.now += 1
        if self.fault == "early":
            return [], 0
        messages = [e for e in self.events if e["sim_ns"] > 1005 * MS]
        return messages, 7 if self.fault == "nonzero" else 0

    def stop(self, *, timeout_s):
        self.stop_budget = timeout_s
        if self.fault == "teardown":
            self.now += timeout_s
            return False
        return True


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "sample project"
    receipt = project / "out/sample/receipt.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_bytes(b'{ "schema": 1, "target": "sample" }\r\n')
    (project / "pilot.py").write_bytes(b"# Test pilot\r\n")
    return project


def fly(root, runtime, *, out="runs/first", pilot="pilot.py"):
    from uaviary.flight import fly as run

    return run(root, pilot, out, runtime=runtime)


def result_for(root, runtime, code):
    path = root / "runs/first/result.json"
    result = json.loads(path.read_bytes())
    assert RESULT_FIELDS <= result.keys()
    assert result["schema"] == 1 and result["run_id"]
    assert datetime.fromisoformat(result["started_utc"]).utcoffset() == timedelta(0)
    assert result["vehicle"] == "x650" and result["platform"] == runtime.platform
    assert result["code"] == code
    assert result["pilot_sha256"] == hashlib.sha256((root / "pilot.py").read_bytes()).hexdigest()
    assert result["receipt_sha256"] == hashlib.sha256((root / "out/sample/receipt.json").read_bytes()).hexdigest()
    assert result["cleanup"] is (runtime.fault != "teardown")
    assert runtime.stop_budget is not None and 0 < runtime.stop_budget <= 30
    assert_released(runtime.lease)
    return result


def assert_released(lease):
    assert not lease.lock_path.exists()
    for kind, port in lease.ports.values():
        assert kind in {"udp", "tcp"}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if kind == "udp" else socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", port))


@pytest.mark.parametrize("path", ["../outside", "runs/../../outside", "occupied", "through-link", "missing-pilot"])
def test_unsafe_or_invalid_inputs_fail_before_launch(root, path, capsys):
    runtime = Runtime()
    existing = root / "runs/first"
    outside = root.parent / "outside"
    occupied = path == "occupied"
    pilot = "pilot.py"
    if path == "occupied":
        existing.mkdir(parents=True)
        (existing / "sentinel").write_bytes(b"keep")
        path = "runs/first"
    elif path == "through-link":
        sibling = root.parent / "sibling"
        sibling.mkdir()
        outside = sibling / "outside"
        if sys.platform == "win32":
            # Directory junctions need no elevated symlink privilege.
            import _winapi
            _winapi.CreateJunction(str(sibling), str(root / "link"))
        else:
            (root / "link").symlink_to(sibling, target_is_directory=True)
        path = "link/outside"
    elif path == "missing-pilot":
        pilot, path = "absent.py", "runs/first"
    assert fly(root, runtime, out=path, pilot=pilot) == 2
    assert capsys.readouterr().err.strip()
    assert runtime.lease is None and not outside.exists()
    if occupied:
        assert list(existing.iterdir()) == [existing / "sentinel"]
        assert (existing / "sentinel").read_bytes() == b"keep"
    else:
        assert not existing.exists()


def test_stale_sample_stops_before_simulation(root, capsys):
    runtime = Runtime(fault="stale")
    assert fly(root, runtime) == 3
    assert runtime.lease is None
    run = root / "runs/first"
    if run.exists():
        result = json.loads((run / "result.json").read_bytes())
        assert result["code"] == 3 and result["status"] == "fail" and result["reason"]
    else:
        assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("platform", ["windows-x64", "linux-x86_64"])
def test_success_records_commands_and_independent_observations(root, platform):
    runtime = Runtime(platform)
    assert fly(root, runtime) == 0
    assert runtime.argv == [sys.executable, str(root / "pilot.py"), "--host", "127.0.0.1",
                            "--port", str(runtime.lease.api_port), "--vehicle", "x650"]
    result = result_for(root, runtime, 0)
    assert result["status"] == "pass" and result["reason"] is None
    assert result["hover_s"] == pytest.approx(3.0)
    assert result["minimum_rise_m"] == pytest.approx(1.0)
    assert result["horizontal_drift_m"] == pytest.approx(1.0)
    assert result["vertical_range_m"] == pytest.approx(0.5)
    assert result["landing_error_m"] == pytest.approx(0.125)
    lines = (root / "runs/first/events.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines]
    assert all(e["schema"] == 1 and e["run_id"] == result["run_id"] for e in events)
    assert all(a["seq"] < b["seq"] and 0 <= a["wall_ms"] <= b["wall_ms"] for a, b in zip(events, events[1:]))
    assert all(e["wall_ms"] <= (runtime.now - 17) * 1000 for e in events)
    for source in ("pilot", "observer"):
        expected = [e for e in runtime.events if e["source"] == source]
        actual = [e for e in events if e["source"] == source]
        assert len(expected) == len(actual) > 0
        for before, after in zip(expected, actual):
            assert all(after[k] == v for k, v in before.items())
    if platform == "windows-x64":
        assert result["frames_valid"] is True
        sensors = {s["name"]: s for s in result["sensors"]}
        for name, kind in [("d455", "DepthPlanar"), ("d455_color", "Scene")]:
            assert sensors[name]["type"] == kind
            assert (sensors[name]["width"], sensors[name]["height"]) == (2, 1)
    else:
        assert not any(e.get("kind") == "frame" for e in events)


@pytest.mark.parametrize("fault", ["startup", "warmup", "early", "nonzero", "hang", "teardown"])
def test_failures_keep_diagnostics_and_release_the_lease(root, fault):
    runtime = Runtime(fault=fault)
    assert fly(root, runtime) == 4
    result = result_for(root, runtime, 4)
    assert result["status"] == "fail" and result["reason"]
    if fault in {"startup", "warmup", "early", "hang"}:
        assert all(result[k] is None for k in METRICS)
    if fault in {"startup", "warmup"}:
        assert runtime.argv is None
    if fault == "warmup":
        assert runtime.waits == 3  # 903 wall seconds, with no simulation ticks.
    if fault == "hang":
        assert runtime.polls == 3  # 183 wall seconds, with no new observations.


def test_overlapping_leases_share_no_ports_or_working_files(root):
    from uaviary.session import reserve

    with reserve(root, "first") as first:
        assert first.host == "127.0.0.1" and first.ports and first.lock_path.is_file()
        sentinel = first.work_dir / "owned"
        sentinel.write_bytes(b"first")
        with reserve(root, "second") as second:
            assert second.host == "127.0.0.1" and second.ports and second.lock_path.is_file()
            assert set(first.ports.values()).isdisjoint(second.ports.values())
            assert first.api_port != second.api_port
            assert second.work_dir != first.work_dir and second.work_dir.is_dir()
            assert first.lock_path != second.lock_path
        assert_released(second)
        assert first.lock_path.is_file() and sentinel.read_bytes() == b"first"
    assert_released(first)


def test_teardown_only_stops_the_owned_process():
    from uaviary.session import stop_owned

    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    owned, other = subprocess.Popen(command), subprocess.Popen(command)
    try:
        assert stop_owned([owned], timeout_s=5)
        assert owned.poll() is not None and other.poll() is None
    finally:
        for process in (owned, other):
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
