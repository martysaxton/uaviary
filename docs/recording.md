# Recordings

Every flight leaves a recording in its results folder, whether it passed or
failed: where the drone went, what the pilot commanded, what the drone touched,
the course and the pilot's own decisions if it reports them.

A recording is four files. Together they are complete: you can copy them to
another computer and read them without the simulator or this checkout.

| File | Contents |
| --- | --- |
| `recording.json` | What was flown, how it ended, the course and the contacts |
| `track.csv` | Position, attitude and velocity over time |
| `commands.jsonl` | The commands your pilot reported |
| `decisions.jsonl` | The decisions your pilot reported. Empty if it reported none. |

Watch one with `moon run uaviary:watch -- runs/first`.

To share a flight, copy only these four. `result.json` and the logs beside them
can name folders on your computer.

## Units, directions and times

- All files are UTF-8 text with `\n` line ends.
- Lengths are in metres and speeds in metres per second.
- Directions are north, east, **down**. A drone that has climbed 3 m is at down -3.
- Times are whole nanoseconds of simulated time, named `sim_ns`. They count from
  the start of the simulator, so a recording does not begin at 0. All four files
  use this one clock. Simulated time can run slower or faster than real time.
- Lines and lists are in order of time.

**Where positions come from.** The track is the drone's true position, attitude
and velocity in the simulation, read by Uaviary through a connection of its own.
It is not what the pilot was told. The position a pilot reads with
`getMultirotorState` is PX4's estimate, which is [a little older](pilot.md#read-the-drone).
So a pilot can decide something that looks late or slightly wrong beside the track.

**Where positions start.** The track starts at 0, 0, 0 where the drone rested
before the flight. This is the middle of its body, `body_height_m` above the ground.

## recording.json

One JSON object:

| Field | Meaning |
| --- | --- |
| `schema` | The version of this format, 1. Refuse a number you do not know. |
| `run_id` | A name for this flight that no other flight has |
| `vehicle` | The [aircraft](../README.md#choose-an-aircraft), `x650` or `fpv5` |
| `platform` | `windows-x64` or `linux-x86_64` |
| `started_utc` | When the flight was started, such as `2027-01-01T12:00:00.000+00:00` |
| `status` | `pass` or `fail` |
| `reason` | Why the flight failed, or `null` if it passed. `result.json` can say more. |
| `course` | The whole [sphere course](courses.md#the-file), or `null` for a flight without one |
| `body_height_m` | From the ground to the middle of the drone's body when it stands on level ground |
| `wheelbase_m` | From one motor to the one diagonally opposite |
| `contacts` | What the drone touched. See below. |
| `files` | The SHA-256 of each of the other three files, in hexadecimal, to notice damage |

Ignore fields you do not know.

**Contacts.** Each has `sim_ns`, when it was touched, and `object`, the name of
what was touched. The spheres of a course are `Sphere0`, `Sphere1` and so on, in the
order of the course. Other names are the ground and scenery, so a good flight
usually has a few at its landing. Uaviary looks about 20 times per simulated second and notes the
latest touch, so a long touch is listed again and again. On Linux the list is
always empty, because there is only the ground.

**The course beside the track.** The course's positions start from the ground under
the drone, the track's from the middle of its body. North and east agree. For down,
subtract `body_height_m` from the track before you compare the two:

```text
distance to a sphere's surface =
    length of (north, east, down - body_height_m) - position_ned_m, minus radius_m
```

## track.csv

The first line names the columns. Each later line is one moment:

| Column | Meaning |
| --- | --- |
| `sim_ns` | The moment. Always later than on the line before. |
| `north`, `east`, `down` | Position of the middle of the body |
| `qw`, `qx`, `qy`, `qz` | Attitude: the quaternion that turns the drone's own forward, right, down into north, east, down. 1, 0, 0, 0 is level and facing north. |
| `v_north`, `v_east`, `v_down` | Velocity |

There is a line about every 0.05 simulated seconds. The steps are not all equal, and
a slow computer makes them longer, so use `sim_ns` and never count lines. The
position is usually within 3 ms of its `sim_ns`, one step of the simulation. Numbers
have six digits.

The track begins with at least one second at rest. It ends about a second after the pilot has
finished, or where the flight was cut off.

## commands.jsonl

One JSON object per line, two for each command:

```json
{"sim_ns":5721000000,"command":"armDisarm","phase":"request","args":{"arm":true,"vehicle_name":"x650"}}
{"sim_ns":5802000000,"command":"armDisarm","phase":"result","ok":true}
```

| Field | Meaning |
| --- | --- |
| `sim_ns` | The time the pilot gave |
| `command` | The [name of the call](pilot.md#command-the-drone) |
| `phase` | `request` before the call, `result` after it |
| `args` | On a request: the arguments, as the pilot printed them |
| `ok` | On a result: whether it worked |

A command without a result was still running when the flight ended.

## decisions.jsonl

One JSON object per line:

| Field | Meaning |
| --- | --- |
| `sim_ns` | The time the pilot gave |
| `velocity_ned_m_s` | The velocity the pilot wants from now on: north, east, down |
| `depth` | Only if the pilot added it: the depth picture it decided from |

`depth` has:

| Field | Meaning |
| --- | --- |
| `width`, `height` | Its size in pixels, each at most 640 |
| `depth_mm` | The pixels, encoded as base64. Each is a 16-bit whole number, low byte first: the distance in millimetres, or 0 for no measurement. Rows run from top to bottom, pixels from left to right. |

## Report decisions from your pilot

This is optional. Print a line like this to standard output whenever your pilot
chooses a new velocity, and flush it:

```json
{"schema": 1, "phase": "decision", "sim_ns": 9120000000, "velocity_ned_m_s": [2.0, 0.0, -0.5]}
```

`sim_ns` is the `timestamp` of the latest state you read, as for commands. To
include a picture, add `depth`. A small copy is enough:

```python
import base64
import numpy as np

metres = np.array(image.image_data_float).reshape(image.height, image.width)[::14, ::14]
small = np.where((metres > 0) & (metres < 60), metres * 1000, 0).round().astype("<u2")
depth = {"width": small.shape[1], "height": small.shape[0], "depth_mm": base64.b64encode(small.tobytes()).decode()}
```

[tests/course_pilot.py](../tests/course_pilot.py) does this. Decisions never
count for or against a flight. But a line that is not in this form fails it, as
anything else unexpected on standard output does.

## When a flight goes wrong

- A flight that failed or was interrupted has `"status": "fail"` and a `reason`. Its
  track ends where the watching ended.
- A flight that ended before the simulator was ready has no recording, because the
  drone was never seen at rest.
- `recording.json` is written last. If Uaviary itself is killed, that file is missing, and
  the folder is not a recording.

## Read one in Python

From the checkout, with `uv run --locked python`:

```python
from uaviary import recording

flight = recording.read("runs/first")
print(flight.status, len(flight.track), "moments")
for moment in flight.track[-3:]:
    print(moment.sim_ns / 1e9, moment.position_ned_m)
```

The other fields have the names used above. `read` raises `ValueError` with
`missing: <file>` or `damaged: <file>` if the recording cannot be used.

## Sample recordings

`samples/samples.json` lists the recordings that ship with the prepared sample. The
list is empty for now:

```json
{"schema": 1, "runs": []}
```

To add a flight:

1. Make a folder beside the list, such as `samples/first-course`. Its name can have
   letters, digits, `-`, `_` and `.`
2. Copy the four files of the recording into it, and nothing else.
3. Add it to `runs`, in the order you want them shown:

   ```json
   {"schema": 1, "runs": [{"folder": "first-course", "title": "Through the easy course"}]}
   ```

4. Run `moon run uaviary:sample`. It checks each listed recording and copies the
   list with its recordings to `out/sample/samples`. A missing or damaged
   one stops the build and is named.

No code changes are needed.
