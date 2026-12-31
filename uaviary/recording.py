"""Save a flight so that it can be watched later, and package the sample runs. docs/recording.md describes the files."""

import base64
import csv
from dataclasses import dataclass
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil

from . import aircraft, courses
from .manifest import unique

HEADER, TRACK, COMMANDS, DECISIONS = "recording.json", "track.csv", "commands.jsonl", "decisions.jsonl"
FILES = (HEADER, TRACK, COMMANDS, DECISIONS)
COLUMNS = ["sim_ns", "north", "east", "down", "qw", "qx", "qy", "qz", "v_north", "v_east", "v_down"]
SAMPLES = "samples.json"


@dataclass(frozen=True)
class Moment:
    sim_ns: int
    position_ned_m: list
    orientation_wxyz: list
    velocity_ned_m_s: list


@dataclass(frozen=True)
class Flight:
    run_id: str
    vehicle: str
    platform: str
    body_height_m: float
    wheelbase_m: float
    started_utc: str
    status: str
    reason: str | None
    course: dict | None
    contacts: list
    track: list
    commands: list
    decisions: list


def numbers(values, count):
    return type(values) is list and len(values) == count and all(type(v) in (int, float) and math.isfinite(v) for v in values)


def check_decision(event):
    """What a pilot decided: the velocity it wants and, if it likes, the depth picture it decided from."""
    allowed = {"schema", "source", "phase", "sim_ns", "velocity_ned_m_s", "depth"}
    if event.keys() - allowed or event.get("schema") != 1 or type(event.get("sim_ns")) is not int:
        raise ValueError("the decision has missing or unknown parts")
    if not 0 <= event["sim_ns"] < 2 ** 63:
        raise ValueError("the decision's sim_ns is not a simulated time")
    if not numbers(event.get("velocity_ned_m_s"), 3):
        raise ValueError("the decision's velocity_ned_m_s is not three numbers")
    picture = event.get("depth")
    if picture is not None:
        if type(picture) is not dict or picture.keys() != {"width", "height", "depth_mm"} or type(picture["depth_mm"]) is not str \
                or any(type(picture[side]) is not int or not 0 < picture[side] <= 640 for side in ("width", "height")) \
                or len(base64.b64decode(picture["depth_mm"], validate=True)) != 2 * picture["width"] * picture["height"]:
            raise ValueError("the decision's depth is not a complete picture of at most 640 by 640 pixels")
    return event


def lines(values):
    return "".join(json.dumps(value, separators=(",", ":")) + "\n" for value in values)


def write(folder, result, events, course):
    """Save a flight in a new or existing folder. Returns False when there is nothing to watch."""
    states = [event for event in events if event.get("kind") == "state"
              and all(map(math.isfinite, event["position_ned_m"] + event["orientation_wxyz"] + event["velocity_ned_m_s"]))]
    if not states:
        return False
    # The simulator's origin depends on the level. The resting place does not.
    origin = states[0]["position_ned_m"]
    text = io.StringIO()
    table = csv.writer(text, lineterminator="\n")
    table.writerow(COLUMNS)
    last = -1
    for state in states:
        if state["sim_ns"] > last:
            last = state["sim_ns"]
            place = [value - start for value, start in zip(state["position_ned_m"], origin)]
            table.writerow([last, *(f"{value:.6g}" for value in place + state["orientation_wxyz"] + state["velocity_ned_m_s"])])
    # A pilot's report can arrive after a later one, or name an earlier moment.
    reports = sorted((event for event in events if event["source"] == "pilot"), key=lambda event: event["sim_ns"])
    contacts = sorted((event for event in events if event.get("kind") == "contact"), key=lambda event: event["sim_ns"])
    # Recordings are shared. What follows a colon can name folders on this computer or repeat what the pilot printed.
    reason = result["reason"] and result["reason"].split(": ")[0]
    keep = {TRACK: text.getvalue(),
            COMMANDS: lines({k: e[k] for k in ("sim_ns", "command", "phase", "args", "ok") if k in e} for e in reports if "command" in e),
            DECISIONS: lines({k: e[k] for k in ("sim_ns", "velocity_ned_m_s", "depth") if k in e}
                             for e in reports if e["phase"] == "decision")}
    craft = aircraft.named(result["vehicle"])
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in keep.items():
        (folder / name).write_bytes(content.encode())
    header = dict(schema=1, run_id=result["run_id"], vehicle=result["vehicle"], platform=result["platform"],
                  started_utc=result["started_utc"], status=result["status"], reason=reason, course=course,
                  body_height_m=craft.body_height_m, wheelbase_m=craft.wheelbase_m,
                  contacts=[dict(sim_ns=e["sim_ns"], object=e["object"]) for e in contacts],
                  files={name: hashlib.sha256(content.encode()).hexdigest() for name, content in keep.items()})
    # Last, so that a folder without it is not a recording.
    (folder / HEADER).write_text(json.dumps(header, indent=1) + "\n", encoding="utf-8", newline="\n")
    return True


def read(folder):
    """Load a recording. Raises ValueError starting with "missing: <file>" or "damaged: <file>"."""
    def load(name):
        try:
            return (Path(folder) / name).read_bytes()
        except OSError:
            raise ValueError(f"missing: {name}") from None

    content = {name: load(name) for name in FILES}
    try:
        header = json.loads(content[HEADER].decode(), object_pairs_hook=unique)
        if type(header) is not dict or type(header.get("schema")) is not int:
            raise ValueError("it has no version")
    except ValueError as error:
        raise ValueError(f"damaged: {HEADER}: {error}") from None
    if header["schema"] != 1:
        raise ValueError(f"{HEADER} was made by a newer version of Uaviary")
    try:
        texts = {key: header[key] for key in ("run_id", "vehicle", "platform", "started_utc", "status")}
        contacts, course, digests = header["contacts"], header["course"], header["files"]
        if not all(type(value) is str for value in texts.values()) or type(contacts) is not list or digests.keys() != set(FILES[1:]):
            raise ValueError("a part has the wrong type")
        if texts["status"] not in ("pass", "fail") or type(header["reason"]) not in (str, type(None)):
            raise ValueError("it does not say how the flight ended")
        if any(type(c.get("sim_ns")) is not int or type(c.get("object")) is not str for c in contacts):
            raise ValueError("a contact is not valid")
        if course is not None:
            courses.valid(course)
        texts["reason"] = header["reason"]
        sizes = {key: header[key] for key in ("body_height_m", "wheelbase_m")}
        if not numbers(list(sizes.values()), 2) or min(sizes.values()) <= 0:
            raise ValueError("the vehicle's size is not valid")
    except (ValueError, KeyError, AttributeError) as error:
        raise ValueError(f"damaged: {HEADER}: {error}") from None
    for name, digest in digests.items():
        if hashlib.sha256(content[name]).hexdigest() != digest:
            raise ValueError(f"damaged: {name}: it is not the file that was recorded")
    try:
        name, rows = TRACK, list(csv.reader(io.StringIO(content[TRACK].decode())))
        if rows[0] != COLUMNS or len(rows) < 2:
            raise ValueError("it has the wrong columns or no rows")
        track = []
        for row in rows[1:]:
            values = [float(value) for value in row[1:]]
            if not numbers(values, 10):
                raise ValueError("a row is not valid")
            track.append(Moment(int(row[0]), values[:3], values[3:7], values[7:]))
        name = COMMANDS
        commands = [json.loads(line) for line in content[COMMANDS].decode().splitlines()]
        name = DECISIONS
        decisions = [json.loads(line) for line in content[DECISIONS].decode().splitlines()]
    except (ValueError, IndexError) as error:
        raise ValueError(f"damaged: {name}: {error}") from None
    return Flight(**texts, **sizes, course=course, contacts=contacts, track=track, commands=commands, decisions=decisions)


def package_samples(listing, out):
    """Copy the listed recordings beside their list, ready to ship. Returns their folder names. The list may be empty."""
    listing, out = Path(listing), Path(out)
    try:
        samples = json.loads(listing.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if samples.keys() != {"schema", "runs"} or samples["schema"] != 1 or type(samples["runs"]) is not list \
                or any(run.keys() != {"folder", "title"} or not all(type(text) is str for text in run.values()) for run in samples["runs"]):
            raise ValueError("it needs schema 1 and runs with a folder and a title")
    except (OSError, ValueError, AttributeError) as error:
        raise ValueError(f"{listing.name} is not a usable list of sample runs: {error}") from None
    folders = [run["folder"] for run in samples["runs"]]
    for run in samples["runs"]:
        try:
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", run["folder"]):
                raise ValueError("its folder must be a simple name beside the list")
            if folders.count(run["folder"]) > 1:
                raise ValueError("its folder is listed twice")
            read(listing.parent / run["folder"])
        except ValueError as error:
            raise ValueError(f"sample run {run['title']!r}: {error}") from None
    out.mkdir(parents=True, exist_ok=True)
    for run in samples["runs"]:
        (out / run["folder"]).mkdir()
        for name in FILES:
            shutil.copyfile(listing.parent / run["folder"] / name, out / run["folder"] / name)
    (out / SAMPLES).write_text(json.dumps(samples, indent=1) + "\n", encoding="utf-8", newline="\n")
    return folders
