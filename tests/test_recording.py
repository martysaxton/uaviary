"""Recordings: what a flight leaves behind to be watched later, and the list of sample runs."""

import base64
import json
import math
from pathlib import Path
import struct

import pytest

from build_fixtures import commit, put, sources
from flight_samples import MS, commands, flight_events, states

RESULT = dict(schema=1, run_id="sample", vehicle="x650", platform="windows-x64", status="fail", reason="the landing was hard",
              started_utc="2027-01-01T00:00:00.000+00:00")
DECISION = dict(schema=1, source="pilot", phase="decision", sim_ns=2000 * MS, velocity_ned_m_s=[1.0, 0.0, 0.0])
TURN = [math.cos(0.3), 0.0, 0.0, math.sin(0.3)]


@pytest.fixture
def recording():
    from uaviary import recording
    return recording


@pytest.fixture
def events():
    """A flight that ends turned and moving, so a lost attitude or velocity shows."""
    events = flight_events()
    states(events)[-1].update(orientation_wxyz=TURN, velocity_ned_m_s=[0.5, -0.25, 0.125])
    return events


def files(folder):
    return {file.name: file.read_bytes() for file in folder.iterdir()}


def sample_list(folder, *runs):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "samples.json").write_text(json.dumps(dict(schema=1, runs=[dict(folder=name, title=title) for name, title in runs])),
                                         encoding="utf-8")
    return folder / "samples.json"


def test_a_flight_survives_being_recorded_and_read(tmp_path, recording, events):
    from uaviary import courses

    course = courses.generate(3, courses.Settings())
    contact = dict(schema=1, source="observer", kind="contact", vehicle="x650", sim_ns=3000 * MS, object="Sphere4")
    picture = dict(width=2, height=1, depth_mm=base64.b64encode(struct.pack("<2H", 1500, 3000)).decode())
    recording.write(tmp_path / "run", RESULT, [*events, DECISION | {"depth": picture}, contact], course)
    flight = recording.read(tmp_path / "run")
    for field in ("run_id", "vehicle", "platform", "status", "reason", "started_utc"):
        assert getattr(flight, field) == RESULT[field]
    assert flight.course == course
    seen = states(events)
    assert [moment.sim_ns for moment in flight.track] == [state["sim_ns"] for state in seen]
    for moment, state in zip(flight.track, seen):
        # Positions are measured from the resting place, not from the simulator's own origin.
        moved = [b - a for a, b in zip(seen[0]["position_ned_m"], state["position_ned_m"])]
        assert moment.position_ned_m == pytest.approx(moved, abs=1e-4)
        assert moment.orientation_wxyz == pytest.approx(state["orientation_wxyz"], abs=1e-4)
        assert moment.velocity_ned_m_s == pytest.approx(state["velocity_ned_m_s"], abs=1e-4)
    kept = ("sim_ns", "command", "phase", "args", "ok")
    assert flight.commands == [{key: report[key] for key in kept if key in report} for report in commands(events)]
    assert flight.contacts == [dict(sim_ns=3000 * MS, object="Sphere4")]
    assert flight.decisions == [dict(sim_ns=2000 * MS, velocity_ned_m_s=[1, 0, 0], depth=picture)]


def test_a_flight_without_decisions_can_be_followed_from_start_to_end(tmp_path, recording, events):
    assert not any(event.get("phase") == "decision" for event in events)
    recording.write(tmp_path / "run", RESULT, events, None)
    flight = recording.read(tmp_path / "run")
    assert flight.decisions == [] and flight.contacts == [] and flight.course is None
    times = [moment.sim_ns for moment in flight.track]
    assert times == sorted(set(times)) and len(times) == len(states(events))
    assert times[0] == states(events)[0]["sim_ns"] and times[-1] == states(events)[-1]["sim_ns"]
    assert len(flight.commands) == len(commands(events))


def test_a_flight_that_was_never_observed_is_not_recorded(tmp_path, recording, events):
    assert recording.write(tmp_path / "run", RESULT, commands(events), None) is False
    assert not (tmp_path / "run").exists()


def test_each_missing_file_is_named(tmp_path, recording, events):
    recording.write(tmp_path / "run", RESULT, [*events, DECISION], None)
    saved = files(tmp_path / "run")
    assert saved
    for name, content in saved.items():
        file = tmp_path / "run" / name
        file.unlink()
        with pytest.raises(ValueError, match=f"missing: {name}"):
            recording.read(tmp_path / "run")
        file.write_bytes(content)
    recording.read(tmp_path / "run")


@pytest.mark.parametrize("damage", [
    lambda content: b"", lambda content: b"\xff\x00{", lambda content: b"{}\n", lambda content: content[:-20],
    lambda content: b"".join(content.splitlines(keepends=True)[:-1])],
    ids=["empty", "not text", "nothing in it", "cut short", "last line lost"])
def test_each_damaged_file_is_named(tmp_path, recording, events, damage):
    recording.write(tmp_path / "run", RESULT, [*events, DECISION], None)
    saved = files(tmp_path / "run")
    assert saved
    for name, content in saved.items():
        file = tmp_path / "run" / name
        file.write_bytes(damage(content))
        with pytest.raises(ValueError, match=f"damaged: {name}"):
            recording.read(tmp_path / "run")
        file.write_bytes(content)
    recording.read(tmp_path / "run")


def test_a_recording_from_a_newer_version_is_refused(tmp_path, recording, events):
    recording.write(tmp_path / "run", RESULT, events, None)
    file = tmp_path / "run/recording.json"
    file.write_text(json.dumps(json.loads(file.read_text(encoding="utf-8")) | {"schema": 2}), encoding="utf-8")
    with pytest.raises(ValueError, match="newer version"):
        recording.read(tmp_path / "run")


@pytest.mark.parametrize("change", [dict(velocity_ned_m_s=[1, 2]), dict(velocity_ned_m_s=[1, 2, math.inf]),
                                    dict(depth=dict(width=2, height=2, depth_mm="AAA=")),
                                    dict(depth=dict(width=1, height=1, depth_mm="?")), dict(extra=1)])
def test_an_invalid_decision_is_refused(recording, change):
    assert recording.check_decision(dict(DECISION)) == DECISION
    with pytest.raises(ValueError):
        recording.check_decision(DECISION | change)


def test_an_empty_sample_list_can_be_packaged(tmp_path, recording):
    assert recording.package_samples(sample_list(tmp_path / "samples"), tmp_path / "out") == []
    # The viewer still gets a list, so it can say that there are no sample runs.
    assert json.loads((tmp_path / "out/samples.json").read_bytes()) == {"schema": 1, "runs": []}
    assert list(files(tmp_path / "out")) == ["samples.json"]


def test_the_list_in_this_checkout_can_be_packaged(tmp_path, recording):
    listing = Path(__file__).parents[1] / "samples/samples.json"
    listed = json.loads(listing.read_bytes())
    assert recording.package_samples(listing, tmp_path / "out") == [run["folder"] for run in listed["runs"]]
    assert json.loads((tmp_path / "out/samples.json").read_bytes()) == listed


def test_listed_recordings_are_packaged_in_order_and_can_be_read(tmp_path, recording, events):
    for name in ("second", "first", "unlisted"):
        recording.write(tmp_path / "samples" / name, RESULT | {"run_id": name}, events, None)
    listing = sample_list(tmp_path / "samples", ("second", "Second flight"), ("first", "First flight"))
    assert recording.package_samples(listing, tmp_path / "out") == ["second", "first"]
    assert json.loads((tmp_path / "out/samples.json").read_bytes()) == json.loads(listing.read_bytes())
    assert {path.name for path in (tmp_path / "out").iterdir()} == {"samples.json", "first", "second"}
    for name in ("first", "second"):
        assert files(tmp_path / "out" / name) == files(tmp_path / "samples" / name)
        flight = recording.read(tmp_path / "out" / name)
        assert flight.run_id == name and flight.decisions == [] and len(flight.track) == len(states(events))


@pytest.mark.parametrize("folder", ["../outside", "missing", "damaged", ""])
def test_a_sample_that_cannot_be_packaged_is_named(tmp_path, recording, events, folder):
    recording.write(tmp_path / "outside", RESULT, events, None)
    recording.write(tmp_path / "samples/damaged", RESULT, events, None)
    (tmp_path / "samples/damaged/recording.json").write_bytes(b"{")
    with pytest.raises(ValueError, match="Bad"):
        recording.package_samples(sample_list(tmp_path / "samples", (folder, "Bad")), tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("listed", [[], ["first"]], ids=["empty list", "one recording"])
def test_the_sample_build_ships_the_list_and_its_recordings(tmp_path, monkeypatch, events, listed):
    from uaviary import prepare, receipt

    tree = sources(tmp_path, monkeypatch)
    for name in listed:
        from uaviary import recording

        recording.write(tree.root / "samples" / name, RESULT, events, None)
    sample_list(tree.root / "samples", *((name, "First flight") for name in listed))
    commit(tree.root, "List the sample runs")
    # A finished runtime. Only compiling the range is left out.
    runtime = tree.root / "out/runtime/development"
    for path in ("controller/bin/px4", "notices/NOTICE", "simulator/x650.json", "plugins/Uaviary/Uaviary.uplugin"):
        put(runtime, path, "{}")
    monkeypatch.setattr(prepare, "recipe_digest", lambda root: "3" * 64)
    monkeypatch.setattr(prepare, "unreal_range", lambda root, plugins, out: put(out, "Range.uproject", "{}").parent)
    controller = dict(key="1" * 64, manifest_sha256="2" * 64, origin="built", compile_count=1, reason="new build")
    receipt.issue(tree.root, "runtime", "development", controller, "5.9", {}, "3" * 64,
                  {name: runtime / name for name in ("controller", "notices", "simulator", "plugins")})
    built = prepare.sample(tree.root)
    shipped = built.parent / "samples"
    assert [run["folder"] for run in json.loads((shipped / "samples.json").read_bytes())["runs"]] == listed
    for name in listed:
        assert files(shipped / name) == files(tree.root / "samples" / name)
    # The receipt covers them, so a changed or lost sample run is noticed.
    receipt.verify(tree.root, built)
    (shipped / "samples.json").unlink()
    with pytest.raises(ValueError):
        receipt.verify(tree.root, built)
