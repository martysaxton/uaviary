"""Exercise the flight runner with deterministic simulator I/O and real local leases."""

from datetime import datetime, timedelta
import hashlib
import json
import queue
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from flight_samples import MS, flight_events


METRICS = {"hover_s", "minimum_rise_m", "horizontal_drift_m", "vertical_range_m", "landing_error_m"}
RESULT_FIELDS = METRICS | {
    "schema", "run_id", "started_utc", "vehicle", "sensors", "status", "code", "receipt_sha256",
    "platform", "pilot_sha256", "frames_valid", "cleanup", "reason",
}

# What can end a flight in the air.
STOPPED = {
    "crash": RuntimeError("UnrealEditor.exe stopped with code 3"),
    "file": OSError(13, "Permission denied", "D:\\somebody\\range"),
    "printed": ValueError("the pilot printed something other than a command report: '/srv/somebody/pilot.py' (no JSON)"),
    "interrupted": KeyboardInterrupt(),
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
        if self.fault in STOPPED:
            if self.polls == 1:
                return [e for e in messages if e["sim_ns"] <= 3000 * MS], None
            raise STOPPED[self.fault]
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


@pytest.mark.parametrize("platform, course, reason", [
    ("linux-x86_64", "easy", "Windows"), ("windows-x64", "absent", "easy, medium, hard"), ("windows-x64", "pilot.py", "pilot.py")])
def test_a_course_that_cannot_be_flown_is_refused_before_launch(root, capsys, platform, course, reason):
    from uaviary.flight import fly as run

    runtime = Runtime(platform)
    assert run(root, "pilot.py", "runs/first", runtime=runtime, course=course) == 2
    assert reason in capsys.readouterr().err
    assert runtime.lease is None and not (root / "runs").exists()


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


def test_without_graphics_the_launch_is_given_up_sooner_with_what_was_missing(root):
    runtime = Runtime("linux-x86_64", fault="warmup")
    runtime.waiting = "the flight controller has not connected"
    assert fly(root, runtime) == 4
    assert runtime.waits == 1       # 301 wall seconds. The limit is 180, against 900 with graphics.
    reason = result_for(root, runtime, 4)["reason"]
    assert "not ready after 180 s" in reason and runtime.waiting in reason


@pytest.mark.parametrize("home, rested, missing", [
    (float("nan"), False, "flight controller"), (47.0, False, "come to rest"), (47.0, True, "camera")])
def test_a_simulator_that_is_not_ready_says_what_is_missing(monkeypatch, home, rested, missing):
    from uaviary import session

    monkeypatch.setattr(session, "WINDOWS", True)
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)
    states = [e for e in flight_events() if e.get("kind") == "state" and e["sim_ns"] <= 1005 * MS]
    simulator = session.Simulator(".")
    simulator.observer = SimpleNamespace(read=lambda: states if rested else [], vehicles=["x650"], home=[home] * 3)
    assert simulator.ready() is None
    assert missing in simulator.waiting


@pytest.mark.parametrize("windows, log", [(True, "px4/px4.log"), (False, "px4.log")])
def test_a_pilot_starts_only_once_the_flight_controller_allows_arming(monkeypatch, tmp_path, windows, log):
    from uaviary import session

    monkeypatch.setattr(session, "WINDOWS", windows)
    monkeypatch.setattr(session.time, "sleep", lambda seconds: None)
    news = [[e for e in flight_events(rendered=windows) if e.get("kind") and e["sim_ns"] <= 1005 * MS], [], []]
    simulator = session.Simulator(".")
    simulator.lease = SimpleNamespace(work_dir=tmp_path)
    simulator.observer = SimpleNamespace(read=lambda: news.pop(0), vehicles=["x650"], home=[47.0] * 3)
    assert simulator.ready() is None and "arming" in simulator.waiting
    (tmp_path / log).parent.mkdir(exist_ok=True)
    (tmp_path / log).write_text("WARN  [health_and_arming_checks] Preflight: GPS fix too low\n", encoding="utf-8")
    assert simulator.ready() is None and "arming" in simulator.waiting
    with open(tmp_path / log, "a", encoding="utf-8") as file:
        file.write("INFO  [commander] \x1b[32mReady for takeoff!\x1b[0m\n")
    assert simulator.ready()


@pytest.mark.parametrize("platform", ["windows-x64", "linux-x86_64"])
def test_a_good_flight_leaves_its_recording(root, platform):
    from uaviary import recording

    runtime = Runtime(platform)
    assert fly(root, runtime) == 0
    flight = recording.read(root / "runs/first")
    assert (flight.run_id, flight.status, flight.reason, flight.platform) == (runtime.lease.run_id, "pass", None, platform)
    observed = [e for e in runtime.events if e.get("kind") == "state"]
    assert [moment.sim_ns for moment in flight.track] == [e["sim_ns"] for e in observed]
    assert len(flight.commands) == 14


def test_a_course_flight_keeps_its_course_and_contacts(root):
    from uaviary import courses, flight, recording

    runtime = Runtime()
    runtime.events.append(dict(schema=1, source="observer", kind="contact", vehicle="x650", sim_ns=3000 * MS, object="Sphere4"))
    assert flight.fly(root, "pilot.py", "runs/first", runtime=runtime, course="easy") == 4
    flown = recording.read(root / "runs/first")
    assert flown.course == courses.named("easy") and flown.contacts == [dict(sim_ns=3000 * MS, object="Sphere4")]


@pytest.mark.parametrize("fault, reason", [
    ("nonzero", "the pilot stopped with code 7"), ("hang", "the pilot was still flying after 180 s"),
    ("crash", "UnrealEditor.exe stopped with code 3"), ("file", "[Errno 13] Permission denied"),
    ("printed", "the pilot printed something other than a command report"), ("interrupted", "interrupted")])
def test_a_flight_that_ends_early_says_so_in_its_recording(root, fault, reason):
    from uaviary import recording

    runtime = Runtime(fault=fault)
    if fault == "interrupted":
        with pytest.raises(KeyboardInterrupt):
            fly(root, runtime)
    else:
        assert fly(root, runtime) == 4
    # The result keeps the details, which can name folders on this computer. The recording must not.
    assert json.loads((root / "runs/first/result.json").read_bytes())["reason"].startswith(reason)
    flight = recording.read(root / "runs/first")
    assert flight.status == "fail" and flight.reason == reason
    if fault in STOPPED:
        assert 2700 * MS < flight.track[-1].sim_ns <= 3000 * MS and len(flight.commands) == 8
    for name in recording.FILES:
        assert b"somebody" not in (root / "runs/first" / name).read_bytes()


def test_a_moment_without_a_usable_position_does_not_spoil_the_recording(root):
    from uaviary import recording

    runtime = Runtime()
    lost = [e for e in runtime.events if e.get("kind") == "state"][10]
    lost["position_ned_m"][1] = float("nan")
    assert fly(root, runtime) == 4
    assert lost["sim_ns"] not in [moment.sim_ns for moment in recording.read(root / "runs/first").track]


def test_a_recording_that_cannot_be_saved_does_not_change_the_result(root, monkeypatch, capsys):
    from uaviary import recording

    def full(*_):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(recording, "write", full)
    runtime = Runtime()
    assert fly(root, runtime) == 0
    assert result_for(root, runtime, 0)["status"] == "pass" and "could not be saved" in capsys.readouterr().err


def test_reports_before_an_unreadable_line_are_kept(monkeypatch):
    from uaviary import session

    report = dict(schema=1, phase="decision", sim_ns=5, velocity_ned_m_s=[1, 0, 0])
    simulator = session.Simulator(".")
    simulator.pilot = SimpleNamespace(poll=lambda: 0)
    simulator.listener = SimpleNamespace(join=lambda timeout: None)
    simulator.observer = SimpleNamespace(read=lambda: [], sim_ns=9)
    for line in (json.dumps(report), "hello", json.dumps(report)):
        simulator.lines.put(line)
    assert simulator.poll() == ([report | {"source": "pilot"}], None)
    with pytest.raises(ValueError, match="hello"):
        simulator.poll()


def test_a_contact_is_seen_even_if_the_pilot_asked_first():
    from uaviary import observer

    vector = SimpleNamespace(x_val=0.0, y_val=0.0, z_val=0.0)
    turn = SimpleNamespace(w_val=1.0, x_val=0.0, y_val=0.0, z_val=0.0)
    times = iter(range(1, 5))
    # The simulator clears has_collided when anybody reads it.
    touches = iter([(0, ""), (2 * MS, "Sphere1"), (2 * MS, "Sphere1"), (4 * MS, "Sphere1")])

    def collision(vehicle_name):
        stamp, name = next(touches)
        return SimpleNamespace(has_collided=False, time_stamp=stamp, object_name=name)
    client = SimpleNamespace(
        getMultirotorState=lambda vehicle_name: SimpleNamespace(timestamp=next(times) * 10 * MS, landed_state=1,
                                                                kinematics_estimated=SimpleNamespace(position=vector)),
        simGetGroundTruthKinematics=lambda vehicle_name: SimpleNamespace(position=vector, orientation=turn, linear_velocity=vector),
        simGetCollisionInfo=collision)
    watcher = observer.Observer.__new__(observer.Observer)
    watcher.events, watcher.error, watcher.rendered, watcher.sim_ns, watcher.home = queue.SimpleQueue(), None, True, 0, [0.0] * 3
    watcher.stopping = SimpleNamespace(wait=lambda seconds: False)
    with pytest.raises(StopIteration):
        watcher.states(client)
    assert [(e["sim_ns"], e["object"]) for e in watcher.read() if e["kind"] == "contact"] == [(2 * MS, "Sphere1"), (4 * MS, "Sphere1")]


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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows gives such a port back at once")
def test_a_port_that_was_just_used_is_not_free_yet():
    """Linux holds it for up to a minute, and the simulator cannot open it meanwhile."""
    from uaviary.session import port_free, released

    with socket.create_server(("127.0.0.1", 0)) as server:       # allows reuse, which must not hide it
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)) as client:
            server.accept()[0].close()
            assert client.recv(1) == b""
    with socket.socket() as simulator, pytest.raises(OSError):
        simulator.bind(("127.0.0.1", port))
    assert not port_free("tcp", port)
    assert released("tcp", port)        # but no program is left, so a session has cleaned up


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
