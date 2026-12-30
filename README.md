# Uaviary

Uaviary is a gym for drone pilots written in software. Your Python script flies
a simulated quadcopter that behaves like a real one: the real
[PX4](https://px4.io) flight controller steers it, physics runs 333 times per
simulated second, and two cameras show what it sees. Uaviary measures every
flight independently of your script and tells you whether it was good.

You need no drone, no account and no payment beyond Unreal Engine's own terms.

## What it can do

- Fly your script through takeoff, hover and landing, and score the result.
- Give your script depth and color pictures like those of an Intel RealSense D455.
- Fly the same on a slow or fast computer. The simulator waits
  for the flight controller at every step.
- Supply the same drone, sensors and flight controller to an Unreal project of
  your own.

## Limitations

Uaviary does not connect to real drones. There is one aircraft, the X650, a 65 cm
quadcopter. Its cameras are ideal: they add no noise and see farther than a D455.

## Supported platforms

| System | What works |
| --- | --- |
| Windows x64 | Everything, including the rendered range and cameras. Needs a graphics card that runs Unreal Engine 5.9. |
| Linux x86-64, including WSL2 | Flight without graphics or cameras. **Pending:** it works for us but has not been confirmed on a clean computer. |

## Prerequisites

Every system needs [Git](https://git-scm.com/downloads),
[uv](https://docs.astral.sh/uv/getting-started/installation/) and
[moon 2.6.10](https://github.com/moonrepo/moon/releases/tag/v2.6.10). uv installs
Python for you. For moon, download the archive below, extract it and put its
folder on your PATH.

| System | moon archive |
| --- | --- |
| Windows x64 | `moon_cli-x86_64-pc-windows-msvc.zip` |
| Linux x86-64 | `moon_cli-x86_64-unknown-linux-gnu.tar.xz` |

**Windows** also needs:

- [Unreal Engine 5.9](https://www.unrealengine.com/download). If it is not in
  the usual place, set `UE_ROOT` to its folder.
- Visual Studio 2022 with "Desktop development with C++" and a Windows SDK.
- [Cygwin](https://cygwin.com), which builds the flight controller. The check
  below lists the Cygwin packages you still need.

**Ubuntu** also needs:

```sh
sudo apt install gcc g++ cmake make ninja-build rsync
```

## Set up

```sh
git clone https://github.com/martysaxton/uaviary.git
cd uaviary
git submodule update --init --recursive
moon run uaviary:prereqs
```

On Windows use a short folder such as `C:\src`. The download is about 2 GB,
because it includes the simulator and the flight controller. The last command
shows where it found each tool and how to install what is missing.

## First flight

```sh
uv sync --locked
moon run uaviary:sample
uv run --locked python -m uaviary fly --pilot examples/flight.py --out runs/first
```

`uaviary:sample` builds the flight controller, the simulator and a small flight
range. The first time took us 11 minutes on Windows and 5 on Linux, on a fast
computer. It ends by printing the path of `out/sample/receipt.json`.

The flight starts the simulator in the background, without a window. The first
start on Windows can take several minutes while Unreal prepares its graphics.
A good flight ends like this:

```text
Taking off
Hovering
Landing
Flight complete
Passed
Result: .../runs/first/result.json
```

`result.json` holds the measurements. Expect `"status": "pass"`, a hover of about
8 seconds at least 1 m up, a landing within a few centimetres and
`"cleanup": true`, which means nothing was left running. `events.jsonl` lists
each command beside what was observed.

## Write your own pilot

Start from [examples/flight.py](examples/flight.py). The
[pilot guide](docs/pilot.md) explains every call, unit and limit.

## Build it into another project

```sh
moon run uaviary:runtime-development
moon run uaviary:runtime-shipping
```

Each one leaves an Unreal plugin, the flight controller, shared settings and
notices in `out/runtime/<config>`, with a receipt that lists every file.

Set these in your environment before you run moon:

| Setting | Effect |
| --- | --- |
| `UE_ROOT` | The Unreal Engine 5.9 folder to use |
| `UAVIARY_REBUILD_CONTROLLER=1` | Build the flight controller again even if nothing changed |
| `UAVIARY_CONTROLLER_SYMBOLS=keep` | Keep its debugging information. The default is `strip`. |

## When something fails

- **A tool is missing:** run `moon run uaviary:prereqs`.
- **A source folder is empty or at the wrong commit:** run
  `git submodule update --init --recursive`.
- **"The source has changed since this build":** run `moon run uaviary:sample` again.
- **A flight fails:** read `reason` in `result.json`, then `simulator.log` beside it.

## Terms

Uaviary is available under the [Apache License 2.0](LICENSE). The simulator is a
[fork of Cosys-AirSim](https://github.com/martysaxton/uaviary-airsim) and the
flight controller a [fork of PX4](https://github.com/martysaxton/uaviary-px4).
Both keep their own licenses, listed in
[notices/THIRD_PARTY.md](notices/THIRD_PARTY.md). Unreal Engine is not included
and has its own license from Epic Games.

To help, read [CONTRIBUTING.md](CONTRIBUTING.md).
