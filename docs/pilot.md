# Write a pilot

A pilot is a Python script that flies a simulated drone. Uaviary starts the
simulator, runs your script, watches the flight through a connection of its own
and decides whether it was good.

This guide covers everything a pilot needs. [examples/flight.py](../examples/flight.py)
is a complete one.

## Run it

Prepare the sample once with `moon run uaviary:sample`. Then, from the checkout:

```text
uv run --locked python -m uaviary fly --pilot examples/flight.py --out runs/first
```

| Option | Meaning |
| --- | --- |
| `--pilot` | Your script. It runs as you, with all your permissions, so only run code you trust. |
| `--out` | A new folder inside the checkout for the results. An existing folder is refused. |
| `--aircraft` | Optional: `x650` or `fpv5`, the [aircraft](../README.md#choose-an-aircraft) to fly. The default is `x650`. |
| `--course` | Optional: a [course of spheres](courses.md) to fly through. Windows only. |

Uaviary first checks that the prepared sample is complete and matches the
source. This takes up to half a minute. If the source has changed since, Uaviary
names the files and does not fly. Undo the change or prepare the sample again.

The drone is an X650, a 65 cm quadcopter, or with `--aircraft fpv5` a 5-inch FPV
quad. Its name is `x650` or `fpv5`. The PX4 flight controller flies it. On Windows
it stands on a pad in a rendered range, facing a checkered target 10 m to the
east. On Linux there is no rendering: the drone flies the same way over flat
ground, without cameras.

Everything runs on your computer. The simulator only accepts connections from
the computer it runs on. Up to 10 flights can run at once if it is fast enough.

### Where to keep your files

Keep your pilots, courses and pictures in a new folder of the checkout, such as
`mine`, or outside it:

```text
uv run --locked python -m uaviary fly --pilot mine/my_pilot.py --out runs/mine
```

You can add and edit files there as often as you like without preparing the sample
again. Python, PNG and JSON files directly in the checkout are fine too. These
count as changes to the source:

- An edit to a file that came with Uaviary, also to `examples/flight.py`. Copy it first.
- A new file in `deps`, `headless`, `notices`, `samples`, `uaviary` or `unreal`.
- A new file of any other kind directly in the checkout, because build tools look for
  their settings there.
- A Git commit, also of your own files. Prepare the sample again after it.

## What your script receives

Uaviary starts the script with its own Python once the drone has come to rest:

```text
python your_script.py --host 127.0.0.1 --port 41451 --vehicle x650
```

Always use the values given, because the port differs between flights and
`--vehicle` names the aircraft. The script can use Python's standard library, NumPy
and the `cosysairsim` client. It must finish within 180 seconds of real time.

- **Standard output** is only for the [command report](#report-each-command) and
  [decisions](#report-decisions). Anything else printed there fails the flight.
- **Standard error** is for your own messages. They appear in the terminal.
- **Exit code** 0 means your script thinks the flight went well. Anything else
  fails the flight.

## Connect

```python
from cosysairsim import MultirotorClient

client = MultirotorClient(ip=host, port=port, timeout_value=60)
if client.ping() is not True:
    raise RuntimeError("no simulator")
```

`timeout_value` is the longest any call may take, in real seconds. Avoid
`confirmConnection()`, which prints to standard output. Pass
`vehicle_name=vehicle` on every call below.

Use a client from one thread only. To read while a command runs, create a
second client.

## Read the drone

```python
state = client.getMultirotorState(vehicle_name=vehicle)
```

| Field | Meaning |
| --- | --- |
| `timestamp` | Simulated time in nanoseconds |
| `landed_state` | `LandedState.Landed` or `LandedState.Flying` |
| `kinematics_estimated.position` | Where PX4 believes the drone is, in metres |
| `kinematics_estimated.linear_velocity` | Its velocity in metres per second |
| `kinematics_estimated.orientation` | Which way it points, as a quaternion (`w_val`, `x_val`, `y_val`, `z_val`) |

`simGetGroundTruthKinematics` returns the same `position`, `linear_velocity` and
`orientation` as they really are in the simulation. Uaviary measures your flight
with it. A pilot meant for a real drone should not use it.

**How old it is.** PX4 works its position out from sensors, so what you read is
not quite the present. In our test flights the position was 0.08 s old on average,
and a new one came about every 0.033 s. Both are in simulated time and were the
same on Windows and Linux. At 3 m/s the drone is 0.24 m past the place you read.
Do not count on an even pace: once, on Windows, 0.3 s of simulated time passed
before a call answered.

**Directions.** `x_val` is north, `y_val` is east and `z_val` is **down**. A
drone that climbs 3 m has a `z_val` 3 lower than before.

**Origins.** The two positions start from different points. Compare a position
only with an earlier one from the same call. The drone's height above its start
is the first `z_val` minus the current one.

## Read the cameras

Windows only. On Linux this call raises an error.

```python
from cosysairsim import ImageRequest, ImageType

depth, color = client.simGetImages(
    [
        ImageRequest("d455", ImageType.DepthPlanar, pixels_as_float=True, compress=False),
        ImageRequest("d455_color", ImageType.Scene, pixels_as_float=False, compress=False),
    ],
    vehicle_name=vehicle,
)
```

Both cameras look straight ahead from the front of the drone, like the two
lenses of an Intel RealSense D455.

| | `d455` | `d455_color` |
| --- | --- | --- |
| Pixels | 1280 × 748 | 1280 × 815 |
| Horizontal view | 87° | 90° |
| Data | `image_data_float`: one number per pixel | `image_data_uint8`: three bytes per pixel, red, green, blue |
| Meaning | Distance in metres, measured along the direction the camera points | Color |

Rows run from top to bottom and pixels from left to right. Read the size from
`width` and `height` instead of assuming it.

- `time_stamp` is the simulated time of the picture, in nanoseconds. It can
  differ from the state you read just before, and between the two cameras.
- `camera_position` and `camera_orientation` say where the camera was.
- An unusable picture has no size or too little data. `message` may say why.
- A real D455 cannot measure closer than about 0.5 m and becomes inaccurate
  beyond about 6 m. The simulated depth has no such limits and no noise.

## Command the drone

| Call | Effect | It worked if |
| --- | --- | --- |
| `enableApiControl(True)` | Gives your script control | `isApiControlEnabled()` returns `True` |
| `armDisarm(True)` | Starts the motors | It returns `True` |
| `takeoffAsync(timeout_sec=45)` | Climbs to about 3 m. Finishes at about 2.5 m, still climbing. | `.get()` returns `True` |
| `hoverAsync()` | Holds position, once the climb is over | `.get()` returns `True` |
| `landAsync(timeout_sec=60)` | Descends and lands | `.get()` returns `True` |
| `armDisarm(False)` | Stops the motors | It returns `True` |
| `enableApiControl(False)` | Gives control back | `isApiControlEnabled()` returns `False` |

Calls ending in `Async` return at once. Wait for them with `.get()`, which
raises an error if the simulator reports one. Do not use `.join()` for this,
because it hides errors.

`hoverAsync` finishes when the drone starts holding, not when you have hovered
for long enough. Watch the simulated time yourself, then land.

The client has many more calls, such as `moveByVelocityAsync`. They work, but
`fly` only scores the flight described here, or a [course](courses.md). Calls that change the scenery need
Windows.

Wait 2 simulated seconds after `takeoffAsync` before the next command, as the example
does. There are two reasons:

- **Before a move**, such as `moveByVelocityAsync`: PX4 is just changing from taking off
  to holding. AirSim can take that for somebody else's command and then stops passing
  your moves on.
- **Before `hoverAsync`**: it is not a move and is not lost this way. But the drone still
  climbs almost half a metre, which would count as movement in your hover.

## Two clocks

The simulator moves in steps of 3 ms, and PX4 answers each one before the next.
A slow computer therefore changes how long a flight takes, never how the drone
flies.

- **Simulated time** is what the drone experiences. Use `timestamp` for anything
  about the flight, such as how long to hover.
- **Real time** is what your clock shows. Use `time.monotonic()` only to give up
  when something takes too long. The limits on a flight are in real time.

`timeout_sec` is in simulated time. `timeout_value` is in real time.

## Report each command

Print one line of JSON immediately before each command and one immediately after
it, and flush both:

```json
{"schema": 1, "command": "armDisarm", "phase": "request", "sim_ns": 5721000000, "args": {"arm": true, "vehicle_name": "x650"}}
{"schema": 1, "command": "armDisarm", "phase": "result", "sim_ns": 5802000000, "ok": true}
```

| Field | Meaning |
| --- | --- |
| `schema` | Always 1 |
| `command` | The name of the call |
| `phase` | `request` before the call, `result` after it |
| `sim_ns` | `timestamp` from the latest state you read. Read a new one before each line. |
| `args` | On a request: the arguments by name, including `vehicle_name` |
| `ok` | On a result: `true` only if the command worked, as described above |

Include exactly these fields. Report exactly these seven commands, in this
order, each finished before the next begins:

1. `enableApiControl` with `is_enabled` true
2. `armDisarm` with `arm` true
3. `takeoffAsync`
4. `hoverAsync`
5. `landAsync`
6. `armDisarm` with `arm` false
7. `enableApiControl` with `is_enabled` false

The hover is measured from the result of `hoverAsync` to the request of
`landAsync`.

## Report decisions

If your script steers by itself, it can also print what it decides: the velocity it
wants and, if you like, the depth picture it decided from. This is optional and does
not affect the score. [Recordings](recording.md#report-decisions-from-your-pilot)
shows the line to print.

## What makes a good flight

| Part | Limit |
| --- | --- |
| Before the first command | At rest on the ground |
| Hover | At least 3 simulated seconds, flying throughout |
| Height in the hover | At least 1 m above the start, varying by no more than 0.5 m |
| Drift in the hover | No more than 1 m sideways from where it began |
| Landing | On the ground, with a height within 0.5 m of the start |
| Cameras, on Windows | At least two good new pictures from each before the flight, and two in the hover |

Uaviary takes the pictures itself, about two a second. Hover for 8 simulated
seconds or more, so that a slow computer has time for them.

## Clean up when something goes wrong

If a command fails, try to land, disarm and give back control before you exit,
and exit with a code other than 0. Uaviary closes the simulator, PX4 and your
script after every flight, whatever happened. It allows 30 seconds for that.

## Read the results

The folder holds:

- `result.json`: the verdict and measurements.
- `events.jsonl`: every command and observation, one per line.
- `recording.json`, `track.csv`, `commands.jsonl` and `decisions.jsonl`: the
  [recording](recording.md), made to be kept and shared.
- `simulator.log`: what the simulator printed.
- `px4.log` on Linux: what the flight controller printed. On Windows look in
  `console.log`, where the simulator repeats the flight controller's messages.

| In `result.json` | Meaning |
| --- | --- |
| `status`, `code`, `reason` | `pass` or `fail`, the exit code, and why it failed |
| `hover_s` | Observed length of the hover, in simulated seconds |
| `minimum_rise_m` | Lowest height in the hover, above the start |
| `horizontal_drift_m`, `vertical_range_m` | Movement during the hover |
| `landing_error_m` | Height difference between start and landing |
| `frames_valid` | `true` if every picture was good. Always `null` on Linux. |
| `sensors` | Each camera with its size |
| `cleanup` | Whether everything was closed afterwards |
| `run_id`, `started_utc`, `vehicle`, `platform` | What was flown, when and where |
| `pilot_sha256`, `receipt_sha256` | Fingerprints of your script and of the prepared sample. Other files that your script reads or imports are not included. |

A measurement is `null` when the flight ended too early to make it.

Each line of `events.jsonl` has `schema`, `run_id`, `seq` (its number), `source`
(`pilot` or `observer`), `wall_ms` (real milliseconds since the simulator was
started) and `sim_ns`. Commands and decisions keep the fields you printed. Observations
have a `kind`: `state` with positions, attitude, velocity and `landed_state`, `frame`
with the camera, its `time_stamp`, size and whether it was `valid`, or `contact`
with the `object` the drone touched.

| Exit code | Meaning |
| --- | --- |
| 0 | The flight was good and everything was closed |
| 2 | The script, folder, aircraft or course cannot be used. Nothing was started. |
| 3 | The prepared sample is missing, out of date or damaged. Run `moon run uaviary:sample`. |
| 4 | The simulator, your script, the flight or the closing failed. See `reason`. |

## If it does not work

| Problem | Try |
| --- | --- |
| The first Windows flight takes minutes to start | Wait. Unreal prepares its graphics once. Uaviary allows 15 minutes. |
| "the simulator was not ready after 900 s", or 180 s on Linux | Uaviary gave up and closed everything. The message ends with what it was still waiting for. |
| "the pilot printed something other than a command report" | Send your messages to standard error. |
| "the pilot was still flying after 180 s" | Give up earlier in your script, so that there is time to land. |
| "all 10 simulator sessions are in use" | Close another flight. |
| "belongs to another simulator" | Windows and Linux (WSL) flights started at the same moment can choose the same port. Fly again. |
