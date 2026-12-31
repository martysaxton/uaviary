"""Fly a pilot on the prepared sample and decide from independent observations whether the flight was good."""

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import uuid

from . import aircraft as fleet, courses, observer, recording, session
from .manifest import unique

START_S, PILOT_S, STOP_S = 900, 180, 30
START_WITHOUT_GRAPHICS_S = 180      # only Unreal needs long, for its shaders
MAX_GAP_NS = 250_000_000
HOVER_NS = 3_000_000_000
MINIMUM_RISE_M, DRIFT_M, HEIGHT_RANGE_M, LANDING_M = 1.0, 1.0, 0.5, 0.5
ROUNDING = 1e-9
# The commands of a flight, in order, with the argument that tells two uses apart.
COMMANDS = [("enableApiControl", {"is_enabled": True}), ("armDisarm", {"arm": True}), ("takeoffAsync", {}), ("hoverAsync", {}),
            ("landAsync", {}), ("armDisarm", {"arm": False}), ("enableApiControl", {"is_enabled": False})]
METRICS = ("hover_s", "minimum_rise_m", "horizontal_drift_m", "vertical_range_m", "landing_error_m", "frames_valid")


def parse_command(line):
    """One line of a pilot's report. Raises ValueError unless it is complete."""
    def refuse(value):
        raise ValueError(f"{value} is not a number")

    try:
        event = json.loads(line, object_pairs_hook=unique, parse_constant=refuse)
    except ValueError as error:
        raise ValueError(f"the pilot printed something other than a command report: {line.strip()[:200]!r} ({error})") from None
    phase = event.get("phase") if isinstance(event, dict) else None
    if phase == "decision":
        return recording.check_decision(event)
    detail = {"request": "args", "result": "ok"}.get(phase) if type(phase) is str else None
    if not detail or event.keys() != {"schema", "command", "phase", "sim_ns", detail} or event["schema"] != 1 \
            or event["command"] not in list(dict(COMMANDS)) or type(event["sim_ns"]) is not int \
            or type(event[detail]) is not {"args": dict, "ok": bool}[detail]:
        raise ValueError(f"the pilot's command report is not valid: {line.strip()[:200]!r}")
    return event


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def check_commands(events, expected, vehicle):
    """Each command's request and result, once every command was made in order and accepted."""
    reports = [event for event in events if "command" in event]
    require(len(reports) == 2 * len(expected), f"the pilot reported {len(reports)} command events, not {2 * len(expected)}")
    pairs = []
    for (name, wanted), request, result in zip(expected, reports[::2], reports[1::2]):
        require(request["command"] == result["command"] == name and request["phase"] == "request" and result["phase"] == "result",
                f"expected {name} with its result, but got {request['command']} and {result['command']}")
        arguments = request["args"]
        require(all(arguments.get(key) is value for key, value in wanted.items()), f"{name} had the wrong arguments")
        require(arguments.get("vehicle_name", vehicle) == vehicle, f"{name} was for another vehicle")
        require(result["ok"] is True, f"{name} was refused")
        pairs.append((request, result))
    return pairs


def measure(events, *, rendered, course=None, vehicle=fleet.DEFAULT):
    """The flight's measurements. Raises ValueError when the evidence is incomplete or a limit is exceeded."""
    require(events, "nothing was recorded")
    require(all(event["schema"] == 1 and event["run_id"] == events[0]["run_id"] for event in events), "events of two flights are mixed")
    require(all(a["seq"] < b["seq"] and a["wall_ms"] <= b["wall_ms"] for a, b in zip(events, events[1:])), "events are out of order")
    states = [event for event in events if event.get("kind") == "state"]
    frames = [event for event in events if event.get("kind") == "frame"]
    pairs = check_commands(events, [command for command in COMMANDS if not (course and command[0] == "hoverAsync")], vehicle)
    require(all(event["vehicle"] == vehicle for event in states + frames), "another vehicle was observed")
    for stream in (states, [event for pair in pairs for event in pair]):
        require(all(a["sim_ns"] <= b["sim_ns"] for a, b in zip(stream, stream[1:])), "simulated time went backwards")
    require(states, "the vehicle was never observed")
    require(all(math.isfinite(value) for state in states for value in state["position_ned_m"]), "a position is not a number")
    gap = max((b["sim_ns"] - a["sim_ns"] for a, b in zip(states, states[1:])), default=0)
    require(gap <= MAX_GAP_NS, f"the vehicle was not observed for {gap / 1e6:.0f} simulated ms")

    begin, land = pairs[0][0]["sim_ns"], pairs[-3][0]["sim_ns"]
    before = [state for state in states if state["sim_ns"] <= begin]
    require(before and before[-1]["landed_state"] == "Landed", "the vehicle was not at rest before the flight")
    rest = before[-1]["position_ned_m"][2]
    last = states[-1]
    if course:
        contacts = [event["object"] for event in events if event.get("kind") == "contact" and event["object"].startswith("Sphere")]
        require(not contacts, f"the vehicle touched {contacts and contacts[0]}")
        require(finished(course, before[-1], states), "the vehicle did not reach the finish inside the course")
        require(last["sim_ns"] > land and last["landed_state"] == "Landed", "no landing was observed")
        return {}

    hover = pairs[3][1]["sim_ns"]
    held = [state for state in states if hover <= state["sim_ns"] <= land]
    require(held, "no hover was observed")
    require(held[0]["sim_ns"] - hover <= MAX_GAP_NS and land - held[-1]["sim_ns"] <= MAX_GAP_NS, "part of the hover was not observed")
    duration = held[-1]["sim_ns"] - held[0]["sim_ns"]
    require(duration >= HOVER_NS, f"the hover lasted {duration / 1e9:.2f} s, not 3 s")
    require(all(state["landed_state"] == "Flying" for state in held), "the vehicle was not flying throughout the hover")
    north, east, down = zip(*(state["position_ned_m"] for state in held))
    rise, spread = rest - max(down), max(down) - min(down)
    drift = max(math.hypot(n - north[0], e - east[0]) for n, e in zip(north, east))
    require(rise >= MINIMUM_RISE_M - ROUNDING, f"the hover was only {rise:.2f} m above the ground")
    require(drift <= DRIFT_M + ROUNDING, f"the hover drifted {drift:.2f} m")
    require(spread <= HEIGHT_RANGE_M + ROUNDING, f"the hover's height varied by {spread:.2f} m")

    require(last["sim_ns"] > land and last["landed_state"] == "Landed", "no landing was observed")
    error = abs(last["position_ned_m"][2] - rest)
    require(error < LANDING_M, f"the vehicle came to rest {error:.2f} m from its starting height")

    for camera in observer.CAMERAS if rendered else ():
        taken = [frame for frame in frames if frame["camera"] == camera]
        require(all(frame["valid"] is True for frame in taken), f"{camera} sent an unusable picture")
        for period, found in (("at rest", [f for f in taken if f["time_stamp"] <= begin]),
                              ("in the hover", [f for f in taken if hover <= f["time_stamp"] <= land])):
            stamps = [frame["time_stamp"] for frame in found]
            require(len(stamps) >= 2 and all(a < b for a, b in zip(stamps, stamps[1:])), f"{camera} did not send two new pictures {period}")
    return dict(hover_s=duration / 1e9, minimum_rise_m=rise, horizontal_drift_m=drift, vertical_range_m=spread,
                landing_error_m=error, frames_valid=True if rendered else None)


def finished(course, start, states):
    """Whether the vehicle crossed the finish without having left the course through a side or the top."""
    length, width, height = (course["settings"][name] for name in ("length_m", "width_m", "height_m"))
    for state in states:
        north, east, down = (value - origin for value, origin in zip(state["position_ned_m"], start["position_ned_m"]))
        if north >= length:
            return True
        if abs(east) > width / 2 or -down > height:
            return False
    return False


def choose_course(root, name):
    """A sample course by its name, or a course file in the checkout."""
    if name in courses.SAMPLES:
        return courses.named(name)
    if (root / name).is_file():
        return courses.read(root / name)
    raise ValueError(f"there is no course {name!r}. Give a file, or one of: {', '.join(courses.SAMPLES)}")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fly(root, pilot, out, runtime=None, course=None, aircraft=fleet.DEFAULT):
    """Run one flight and write its events, result and recording. Returns the program's exit code."""
    root = Path(root).resolve()
    script, folder = root / pilot, (root / out).resolve()
    receipt = root / "out/sample/receipt.json"
    try:
        craft = fleet.named(aircraft)
        runtime = runtime or session.Simulator(root, craft=craft)
        with open(script, "rb"):
            pass
        require(folder != root and folder.is_relative_to(root), f"{out} is outside {root}")
        require(not (root / out).exists(), f"{out} already exists. Choose another folder.")
        if course:
            require(runtime.platform.startswith("windows"), "courses need the rendered simulator, which runs on Windows")
            course = choose_course(root, course)
    except (OSError, ValueError) as error:
        print(f"Cannot fly: {error}", file=sys.stderr)
        return 2
    print("Checking that the build still matches the source. This takes up to half a minute.", file=sys.stderr, flush=True)
    try:
        runtime.verify(root, receipt)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Cannot fly: {error}", file=sys.stderr)
        return 3

    run_id, rendered = uuid.uuid4().hex, runtime.platform.startswith("windows")
    result = dict(schema=1, run_id=run_id, started_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                  vehicle=craft.name, sensors=[], status="fail", code=4, receipt_sha256=sha256(receipt),
                  platform=runtime.platform, pilot_sha256=sha256(script), cleanup=False, reason=None) | dict.fromkeys(METRICS)
    folder.mkdir(parents=True)
    events, interrupted = [], None
    try:
        with session.reserve(root, run_id) as lease, open(folder / "events.jsonl", "w", encoding="utf-8", newline="\n") as file:
            launched = runtime.monotonic()
            if course:
                courses.write(lease.work_dir / session.COURSE, course)

            def record(messages):
                for message in messages:
                    event = message | dict(run_id=run_id, seq=len(events), wall_ms=round((runtime.monotonic() - launched) * 1000))
                    events.append(event)
                    file.write(json.dumps(event) + "\n")
                file.flush()

            try:
                run(runtime, lease, script, record, craft.name)
            except (OSError, ValueError, RuntimeError) as error:
                result["reason"] = str(error) or type(error).__name__
            except KeyboardInterrupt as error:
                result["reason"], interrupted = "interrupted", error
            finally:
                result["cleanup"] = runtime.stop(timeout_s=STOP_S)
                for log in lease.work_dir.glob("*.log"):
                    shutil.copyfile(log, folder / log.name)
        try:
            result |= measure(events, rendered=rendered, course=course, vehicle=craft.name)
        except (ValueError, KeyError) as error:
            result["reason"] = result["reason"] or str(error)
    except (OSError, RuntimeError) as error:
        result["reason"] = result["reason"] or str(error)
    if not result["cleanup"]:
        result["reason"] = result["reason"] or f"the simulator was still running {STOP_S} s after it was told to stop"
    latest = {event["camera"]: event for event in events if event.get("kind") == "frame"}
    result["sensors"] = [dict(name=name, type=kind, width=latest[name]["width"], height=latest[name]["height"])
                         for name, (kind, _) in observer.CAMERAS.items() if name in latest]
    if not result["reason"]:
        result.update(status="pass", code=0)
    (folder / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    try:
        recording.write(folder, result, events, course)
    except OSError as error:
        print(f"The recording could not be saved: {error}", file=sys.stderr)
    print(f"{'Passed' if result['code'] == 0 else 'Failed: ' + result['reason']}\nResult: {folder / 'result.json'}",
          file=sys.stdout if result["code"] == 0 else sys.stderr)
    if interrupted:
        raise interrupted
    return result["code"]


def run(runtime, lease, script, record, vehicle):
    begin, limit = runtime.monotonic(), START_S if runtime.platform.startswith("windows") else START_WITHOUT_GRAPHICS_S
    runtime.start(lease, tick_ns=session.TICK_NS)
    while not (rest := runtime.ready()):
        if runtime.monotonic() - begin > limit:
            raise RuntimeError(f"the simulator was not ready after {limit} s: {getattr(runtime, 'waiting', 'no reason given')}")
    record(rest)
    begin = runtime.monotonic()
    runtime.launch_pilot([sys.executable, script, "--host", lease.host, "--port", lease.api_port, "--vehicle", vehicle])
    while True:
        messages, code = runtime.poll()
        record(messages)
        if code is not None:
            break
        if runtime.monotonic() - begin > PILOT_S:
            raise RuntimeError(f"the pilot was still flying after {PILOT_S} s")
    if code:
        raise RuntimeError(f"the pilot stopped with code {code}")
