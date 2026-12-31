"""Integration checks for a prepared public range. Run these serially on the simulator host."""

import math
from pathlib import Path
import sys

import pytest

from test_aircraft import LIMITS

ROOT = Path(__file__).resolve().parents[1]


def assert_lockstep(run):
    assert run["vehicle"] == "x650"
    assert run["tick_ns"] == 3_000_000
    assert run["lockstep"] is True
    assert run["cleanup"] is True
    assert run["relay_clean"] is True
    for fault in ("irregular_steps", "not_awaited", "wrong_time", "duplicate",
                  "replies_while_held", "without_lockstep_flag"):
        assert run["relay_faults"][fault] == 0, fault


def test_x650_hover_and_velocity_steps_on_public_range(tmp_path):
    from held_flight import run_x650_response

    run = run_x650_response(ROOT, tmp_path / "response")
    assert_lockstep(run)
    assert run["armed_throughout"] is True
    assert 0.57 <= run["hover_motor_command"] <= 0.63
    assert 0 <= run["hover_height_spread_m"] <= 0.5
    # Recompute the RMSE over the measured velocity steps, independently of a pass flag.
    for axis, limit in (("horizontal", 0.30), ("vertical", 0.20)):
        errors = run[f"{axis}_velocity_residuals_m_s"]
        assert errors and all(math.isfinite(value) for value in errors)
        rmse = math.sqrt(math.fsum(value ** 2 for value in errors) / len(errors))
        assert run[f"{axis}_velocity_error_m_s"] == pytest.approx(rmse)
        assert rmse <= limit, axis


@pytest.mark.skipif(sys.platform != "win32", reason="The headless sample has no cameras")
def test_checked_and_settled_captures_match_each_held_pose(tmp_path):
    from held_flight import run_camera_check

    run = run_camera_check(ROOT, tmp_path / "camera")
    assert_lockstep(run)
    assert run["passed"] is True
    assert run["stale_not_flagged"] == 0
    assert run["settled_depth_pixels_differing"] == 0
    pairs = run["captures"]
    assert len(pairs) == run["pictures"] >= 280
    for camera in ("d455", "d455_color"):
        stamps = [pair[camera]["time_stamp"] for pair in pairs]
        assert all(a < b for a, b in zip(stamps, stamps[1:]))
        for pair in pairs:
            image = pair[camera]
            assert image["valid"] is True
            assert image["held_pose"] is True
            assert abs(image["floor_error_m"]) <= 0.002
        assert abs(run["floor_lag_ms"][camera]) < 1


@pytest.mark.skipif(sys.platform != "win32", reason="Courses need the rendered range")
@pytest.mark.parametrize("aim", ["finish", "sphere"])
def test_a_course_is_flown_scored_and_recorded(monkeypatch, aim):
    import shutil
    from uaviary import courses, flight, recording

    monkeypatch.setenv("COURSE_AIM", aim)
    out = f"runs/test-course-{aim}"
    shutil.rmtree(ROOT / out, ignore_errors=True)
    code = flight.fly(ROOT, "tests/course_pilot.py", out, course="easy")
    flown = recording.read(ROOT / out)
    assert flown.course == courses.named("easy") and flown.decisions and flown.decisions[0]["depth"]["width"] == 92
    touched = [contact for contact in flown.contacts if contact["object"].startswith("Sphere")]
    if aim == "finish":
        assert code == 0 and flown.status == "pass" and not touched
        assert max(moment.position_ned_m[0] for moment in flown.track) >= flown.course["settings"]["length_m"]
    else:
        assert code == 4 and flown.status == "fail" and touched
        nearest = min(range(len(flown.course["spheres"])), key=lambda n: flown.course["spheres"][n]["position_ned_m"][0])
        assert touched[0]["object"] == f"Sphere{nearest}"
        assert flown.reason == f"the vehicle touched Sphere{nearest}"


@pytest.mark.parametrize("name", LIMITS)
def test_each_aircraft_takes_off_hovers_and_lands(name):
    import shutil
    from held_flight import run_sample_hover

    out = f"runs/test-hover-{name}"
    shutil.rmtree(ROOT / out, ignore_errors=True)
    run = run_sample_hover(ROOT, out, name)
    # The flight's own limits are on height, drift and landing.
    assert run["code"] == 0 and run["vehicle"] == name and run["cleanup"] is True
    # Half of what a flight may use, so that the example passes on any computer.
    assert run["vertical_range_m"] <= 0.25
    low, high = LIMITS[name]["hover_throttle"]
    assert low <= run["hover_throttle"] <= high
    # Without wind, holding still needs no tilt and no turn. 5 degrees leaves room for corrections.
    assert run["largest_tilt_deg"] <= 5 and run["largest_turn_deg"] <= 5


@pytest.mark.parametrize("name", LIMITS)
def test_a_pilot_is_told_the_position_in_time_to_steer_by_it(name, monkeypatch, tmp_path):
    """At the 3 m/s of the course pilot, 0.1 s is 0.3 m. The X650 itself takes over 0.3 s to begin to follow a command."""
    import shutil
    from held_flight import run_position_check

    out, notes = f"runs/test-position-{name}", tmp_path / "notes.json"
    monkeypatch.setenv("POSITION_NOTES", str(notes))
    shutil.rmtree(ROOT / out, ignore_errors=True)
    run = run_position_check(ROOT, out, name, notes)
    assert run["code"] == 0 and run["vehicle"] == name and run["cleanup"] is True
    assert run["estimate_age_s"] <= 0.1
    assert run["estimate_error_m"] <= 0.1
    # A pilot that decides ten times a second then has a new position each time.
    assert run["renewed_95_percent_within_s"] <= 0.1
