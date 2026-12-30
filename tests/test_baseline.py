"""Integration checks for a prepared public range. Run these serially on the simulator host."""

import math
from pathlib import Path
import sys

import pytest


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
