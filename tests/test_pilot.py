"""Check the flight contract from pilot messages and independent observations."""

import json
import math
from types import SimpleNamespace

import pytest

from flight_samples import CAMERAS, MS, commands, flight_events, frames, states


def measure(events, *, rendered=True, course=None):
    from uaviary.flight import measure as evaluate

    return evaluate(events, rendered=rendered, course=course)


def test_pilot_json_line_does_not_need_launcher_metadata():
    from uaviary.flight import parse_command

    for event in commands(flight_events()):
        message = {k: v for k, v in event.items() if k not in {"seq", "source", "wall_ms", "run_id"}}
        assert parse_command(json.dumps(message) + "\n") == message


@pytest.mark.parametrize("line", [
    "diagnostics",
    '{"schema":1,"command":"hoverAsync","phase":"request","sim_ns":1}',
    '{"schema":1,"command":"hoverAsync","phase":"result","sim_ns":1,"ok":1}',
    '{"schema":1,"command":"hoverAsync","phase":"result","sim_ns":1,"ok":false,"ok":true}',
    '{"schema":1,"command":"hoverAsync","phase":"result","sim_ns":NaN,"ok":true}',
    '{"schema":2,"command":"hoverAsync","phase":"result","sim_ns":1,"ok":true}',
    '{"schema":1,"command":"hoverAsync","phase":"result","ok":true}',
    '{"schema":1,"command":["hoverAsync"],"phase":"result","sim_ns":1,"ok":true}',
    '{"schema":1,"command":"hoverAsync","phase":["result"],"sim_ns":1,"ok":true}',
    '{"schema":1,"phase":"decision","sim_ns":-1,"velocity_ned_m_s":[1,0,0]}',
])
def test_pilot_lines_require_unambiguous_schema_and_arguments(line):
    from uaviary.flight import parse_command

    with pytest.raises(ValueError):
        parse_command(line)


@pytest.mark.parametrize("rendered", [False, True])
def test_exact_hover_limits_use_final_ground_truth_rest_and_simulated_time(rendered):
    events = flight_events(rendered=rendered)
    # A pilot's estimated down may disagree with ground truth.
    for sample in states(events):
        sample["estimated_ned_m"][2] = 0.0
    result = measure(events, rendered=rendered)
    assert result["hover_s"] == pytest.approx(3.0)
    assert result["minimum_rise_m"] == pytest.approx(1.0)
    assert result["horizontal_drift_m"] == pytest.approx(1.0)
    assert result["vertical_range_m"] == pytest.approx(0.5)
    assert result["landing_error_m"] == pytest.approx(0.125)
    if rendered:
        assert result["frames_valid"] is True


@pytest.mark.parametrize("fault", [
    "result-first", "missing-result", "rejected", "mismatch", "missing-release", "wrong-order",
    "duplicate-seq", "wrong-run", "wrong-vehicle", "reversed-simulation", "reversed-wall",
])
def test_commands_and_observations_must_form_one_ordered_flight(fault):
    events = flight_events()
    pilot = commands(events)
    takeoff, outcome, hover = pilot[4:7]
    match fault:
        case "result-first":
            takeoff.update(phase="result", ok=True)
            del takeoff["args"]
        case "missing-result":
            events.remove(outcome)
        case "rejected":
            outcome["ok"] = False
        case "mismatch":
            outcome["command"] = "landAsync"
        case "missing-release":
            events = events[:-2]
        case "wrong-order":
            takeoff["command"], hover["command"] = hover["command"], takeoff["command"]
            outcome["command"], pilot[7]["command"] = pilot[7]["command"], outcome["command"]
            takeoff["args"], hover["args"] = hover["args"], takeoff["args"]
        case "duplicate-seq":
            outcome["seq"] = events[outcome["seq"] - 1]["seq"]
        case "wrong-run":
            outcome["run_id"] = "other"
        case "wrong-vehicle":
            states(events)[12]["vehicle"] = "other"
        case "reversed-simulation":
            outcome["sim_ns"] = takeoff["sim_ns"] - 3 * MS
        case "reversed-wall":
            outcome["wall_ms"] = takeoff["wall_ms"] - 1
    with pytest.raises(ValueError):
        measure(events)


@pytest.mark.parametrize("fault", [
    "gap", "backwards", "nan", "infinite", "low", "diagonal-drift", "vertical-spread",
    "not-flying", "short-hover", "still-flying", "landing-above", "landing-below", "no-landing",
])
def test_acknowledgements_cannot_hide_incomplete_or_failed_flight(fault):
    events = flight_events()
    samples = states(events)
    hovering = [s for s in samples if 1650 * MS <= s["sim_ns"] <= 4650 * MS]
    middle, last = hovering[10], samples[-1]
    match fault:
        case "gap":
            events.remove(middle)  # A 300 ms gap in simulated time, only 150 ms on the wall clock.
        case "backwards":
            middle["sim_ns"] = hovering[9]["sim_ns"] - 3 * MS
        case "nan":
            middle["position_ned_m"][0] = math.nan
        case "infinite":
            middle["position_ned_m"][2] = math.inf
        case "low":
            middle["position_ned_m"][2] = 8.001
        case "diagonal-drift":
            middle["position_ned_m"][:2] = [2.8, 0.8]
        case "vertical-spread":
            middle["position_ned_m"][2] = 7.499
        case "not-flying":
            middle["landed_state"] = "Landed"
        case "short-hover":
            # More than 3 seconds on the wall clock, just under 3 in simulation.
            hovering[-1]["sim_ns"] -= 3 * MS
            for event in events:
                event["wall_ms"] *= 4
        case "still-flying":
            last["landed_state"] = "Flying"
        case "landing-above":
            last["position_ned_m"][2] = 8.5
        case "landing-below":
            last["position_ned_m"][2] = 9.5
        case "no-landing":
            events.remove(last)
    with pytest.raises(ValueError):
        measure(events)


@pytest.mark.parametrize("camera", CAMERAS)
@pytest.mark.parametrize("period", ["rest", "hover"])
@pytest.mark.parametrize("fault", ["absent", "duplicate", "invalid"])
def test_each_camera_must_advance_at_rest_and_again_in_hover(camera, period, fault):
    events = flight_events()
    pictures = frames(events, camera)
    first, second = pictures[:2] if period == "rest" else pictures[2:]
    if fault == "absent":
        events.remove(second)
    elif fault == "duplicate":
        second["time_stamp"] = first["time_stamp"]
    else:
        second["valid"] = False
    with pytest.raises(ValueError):
        measure(events)


@pytest.mark.parametrize("camera", CAMERAS)
def test_uncompressed_pixels_match_response_dimensions(camera):
    from uaviary.observer import valid_frame

    image = SimpleNamespace(width=2, height=1, time_stamp=123, image_data_uint8=bytes([5, 11, 7, 4, 11, 7]),
                            image_data_float=[1.0, 2.001])
    assert valid_frame(camera, image)
    if camera == "d455":
        bad = [{"image_data_float": values} for values in ([4.0], [4.0] * 3, [1, 2], [1, math.inf], [1, math.nan])]
    else:
        bad = [{"image_data_uint8": values} for values in (bytes(5), bytes(8), bytes([4, 11, 7]) * 2)]
    for changes in [{"width": 0}, {"height": -1}, *bad]:
        assert not valid_frame(camera, SimpleNamespace(**(vars(image) | changes))), changes


@pytest.mark.parametrize("rendered", [False, True])
def test_readiness_is_a_full_simulated_second_at_the_settled_position(rendered):
    from uaviary.session import ready

    rest = [e for e in flight_events(rendered=rendered) if e["sim_ns"] <= 1005 * MS]
    healthy = dict(responsive=True, vehicles=["x650"], home=[47.2, 8.5, 1.0], events=rest, rendered=rendered)
    assert ready(**healthy)
    for failure in (dict(responsive=False), dict(vehicles=["other"]), dict(home=[47.2, math.nan, 1.0]),
                    dict(events=rest[:-1])):
        assert not ready(**(healthy | failure))
    if rendered:
        assert not ready(**(healthy | {"events": states(rest)}))
    final = states(rest)[-1]
    for change in (dict(position_ned_m=[0.015, 0.015, 8.985]), dict(landed_state="Flying"), dict(sim_ns=0)):
        assert not ready(**(healthy | {"events": [*rest[:-1], final | change]}))


def course_events(*, contact=None, north=12.0, east=0.0, down=6.0):
    """The sample flight without its hover command, passing one point on its way."""
    events = [e for e in flight_events() if e.get("command") != "hoverAsync"]
    crossing = next(e for e in states(events) if e["sim_ns"] > 3000 * MS)
    crossing["position_ned_m"] = [north, east, down]
    if contact:
        events.append(dict(crossing, source="observer", kind="contact", object=contact))
        events.sort(key=lambda e: e["sim_ns"])
    for seq, event in enumerate(events):
        event["seq"] = seq
    return events


COURSE = dict(settings=dict(length_m=10, width_m=6, height_m=5))


def test_a_course_is_passed_by_reaching_the_finish_and_landing():
    assert measure(course_events(), course=COURSE) == {}
    # Touching the ground is part of every flight.
    measure(course_events(contact="Ground"), course=COURSE)


@pytest.mark.parametrize("change, reason", [
    (dict(contact="Sphere7"), "touched Sphere7"), (dict(north=9.0), "finish"),
    (dict(north=5.0, east=4.0), "finish"), (dict(north=5.0, down=3.0), "finish")])
def test_a_course_is_failed_by_a_contact_or_by_not_reaching_the_finish(change, reason):
    with pytest.raises(ValueError, match=reason):
        measure(course_events(**change), course=COURSE)


def test_leaving_the_course_cannot_be_made_good_later():
    events = course_events()
    earlier = next(e for e in states(events) if e["sim_ns"] > 2000 * MS)
    earlier["position_ned_m"] = [4.0, 3.5, 7.0]
    with pytest.raises(ValueError, match="finish"):
        measure(events, course=COURSE)
