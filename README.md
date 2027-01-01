# Uaviary

Uaviary is a gym for drone pilots written in software. Your Python script flies
a simulated quadcopter that behaves like a real one: the real
[PX4](https://px4.io) flight controller steers it, physics runs 333 times per
simulated second, and two cameras show what it sees. Uaviary measures every
flight independently of your script and tells you whether it was good.

You need no drone, no account and no payment beyond Unreal Engine's own terms.

## What it can do

- Fly your script through takeoff, hover and landing, and score the result.
- Fly either of [two aircraft](#choose-an-aircraft), a 65 cm quadcopter or a 5-inch FPV quad.
- Send it through a [course of spheres](docs/courses.md) and see whether it touched
  one. Three courses are included, and you can generate your own.
- Keep a [recording](docs/recording.md) of every flight: its path, commands,
  contacts and your script's own decisions. [Watch](#watch-a-flight) it afterwards.
- Give your script depth and color pictures like those of an Intel RealSense D455.
- Fly the same on a slow or fast computer. The simulator waits
  for the flight controller at every step.
- Supply the same drone, sensors and flight controller to an Unreal project of
  your own.

## Limitations

Uaviary does not connect to real drones. There are two aircraft, and
[several of their numbers are estimates](#where-the-numbers-come-from). Their cameras
are ideal: they add no noise and see farther than a D455.

## Supported platforms

| System | What works |
| --- | --- |
| Windows x64 | Everything, including the rendered range, cameras, courses and watching flights. Needs a graphics card that runs Unreal Engine 5.9. |
| Linux x86-64, including WSL2 | Flight without graphics, cameras or courses. You can watch its recordings on Windows. Flights and the hover and velocity checks passed on Ubuntu 26.04 under WSL2. The build tools were already installed there, so the `apt` line below has not been tried on a new system. |

## Prerequisites

Every system needs [Git](https://git-scm.com/downloads),
[uv](https://docs.astral.sh/uv/getting-started/installation/) and
[moon 2.6.10](https://github.com/moonrepo/moon/releases/tag/v2.6.10), which runs the
builds. uv installs Python for you.

**Windows:** Install Git and uv from the links above. For moon, download
`moon_cli-x86_64-pc-windows-msvc.zip`, extract it and put its folder on your PATH.
You also need:

- [Unreal Engine 5.9](https://www.unrealengine.com/download). If it is not in
  the usual place, set `UE_ROOT` to its folder.
- Visual Studio 2022 with "Desktop development with C++" and a Windows SDK.
- [Cygwin](https://cygwin.com), which builds the flight controller. The check
  below lists the Cygwin packages you still need.

**Ubuntu:** The first line installs Git and the build tools, the others uv and moon
in `~/.local/bin`:

```sh
sudo apt install git curl xz-utils gcc g++ cmake make ninja-build rsync
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -LO https://github.com/moonrepo/moon/releases/download/v2.6.10/moon_cli-x86_64-unknown-linux-gnu.tar.xz
tar -xf moon_cli-x86_64-unknown-linux-gnu.tar.xz
cp moon_cli-x86_64-unknown-linux-gnu/moon ~/.local/bin/
```

Then open a new terminal, so that it finds uv and moon.

## Set up

```sh
git clone https://github.com/martysaxton/uaviary.git
cd uaviary
git submodule update --init --recursive
moon run uaviary:prereqs
```

On Windows use a short folder such as `C:\src`. The download is about 2 GB,
because it includes the simulator and the flight controller. It took us about 45
minutes, with long stretches in which nothing is printed. The checkout takes
3.9 GB on disk before you build anything, and after that about 12 GB on Windows
or 7 GB on Linux. The last command shows where it found each build tool and how to
install what is missing. It runs through moon and uv, so if one of those is missing it
stops with an [error](#when-something-fails) instead.

## First flight

```sh
uv sync --locked
moon run uaviary:sample
uv run --locked python -m uaviary fly --pilot examples/flight.py --out runs/first
```

`uaviary:sample` builds the flight controller, the simulator and a small flight
range. The first time took us 15 minutes on Windows and 5 on Linux, on a fast
computer. It ends by printing the path of `out/sample/receipt.json`.

Uaviary first checks that the build still matches the source, which takes up to
half a minute. Then it starts the simulator in the background, without a window.
The first start on Windows can take several minutes while Unreal prepares its
graphics. A good flight ends like this. On Linux there is no line about cameras
after "Hovering":

```text
Taking off
Hovering
Cameras: depth 1280x748, color 1280x815
Landing
Flight complete
Passed
Result: .../runs/first/result.json
```

`result.json` holds the measurements. Expect `"status": "pass"`, a hover of about
8 seconds at least 1 m up, a landing within a few centimetres and
`"cleanup": true`, which means nothing was left running. `events.jsonl` lists
each command beside what was observed. The folder also holds a
[recording](docs/recording.md) of the flight that you can keep and share.

## Choose an aircraft

```sh
uv run --locked python -m uaviary fly --aircraft fpv5 --pilot examples/flight.py --out runs/fpv5
```

| Name | Aircraft | Mass | Motor to opposite motor | Propellers | Throttle in a hover |
| --- | --- | --- | --- | --- | --- |
| `x650` | Holybro X650, flown unless you choose another | 2.8 kg | 65 cm | 15 inches | 60% |
| `fpv5` | 5-inch FPV quad, a small and strong one for freestyle | 0.63 kg | 24 cm | 5.1 inches | 33% |

Both take the same commands and carry the same two cameras. In the rendered range
both have AirSim's drone model, at their own size. The flight controller's turning
response is adjusted so that the small quad answers as calmly as the X650. It does
not fly as sharply as a real one with its own software.

The numbers of both are in
[aircraft.json](unreal/Uaviary/Resources/aircraft.json). An Unreal project gets the
list to choose from with `Uaviary::ListAircraft()`, and the simulator's settings for
one of them with `Uaviary::AircraftSettings(Name)`. Both are in
[UaviarySettings.h](unreal/Uaviary/Source/Uaviary/Public/UaviarySettings.h).

### Where the numbers come from

Nobody has weighed or measured a finished aircraft for Uaviary. **Maker** means the
company that makes the part publishes the number, **shop** that a shop lists it, and
**estimate** that we chose it. **Not confirmed** means we found the number only in
search results and could not open the page itself.

The 5-inch quad is put together from these parts:

| Part | Number | Source |
| --- | --- | --- |
| TBS Source One V6 5-inch frame | 136.5 g, 24 cm from motor to opposite motor | Shop: [Rotor Village](https://rotorvillage.ca/tbs-source-one-v6-5/) |
| T-Motor Velox V2207 V3 1950KV motors | 37.1 g each | Maker: [T-Motor](https://www.ligpower.com/product/v2207-v3-kv1950-fpv-motor.html) |
| T-Motor T5143S propellers | 5.1 inches | Maker, on the same page, by the propeller's name |
| | 4.1 g each | Not confirmed: search results for getfpv.com. Other results say 3.8 g, which would make the quad 1.2 g lighter. |
| CNHL Black Series battery, 6 cells, 1300 mAh | 230 g | Shop: [MyFPVStore](https://www.myfpvstore.com/batteries/cnhl-black-series-1300mah-22-2v-6s-100c-lipo-battery/) |
| SpeedyBee F405 V4 flight controller with 55 A motor controllers | 34 g | Maker: speedybee.com |
| DJI O3 Air Unit with its antenna | 39.4 g | Maker: [DJI](https://www.dji.com/at/support/product/o3-air-unit), 36.4 g and 3 g, both approximate |
| RadioMaster RP1 receiver | 2.2 g | Maker: radiomasterrc.com |
| Lumenier battery strap | 7.5 g | Not confirmed: search results for getfpv.com |
| Wiring, solder and battery pad | 15 g | Estimate |

The simulator and the flight controller use:

| 5-inch quad | Value | How we got it |
| --- | --- | --- |
| Mass | 629.4 g | Calculated: the sum of the parts |
| Thrust | 1.42 kg from each motor at most | Calculated from the maker's test of this motor and propeller, for a battery at 22.2 V |
| Top motor speed | 31,908 turns per minute | Calculated from the same test, for 22.2 V |
| Throttle in a hover | 33.3% of the top speed | Calculated from mass and thrust |
| Resistance to turning (inertia), middle of the mass | See the file | Calculated from the parts' masses, their sizes and where they sit. The places are estimates, and so is how the frame's mass divides into arms and plates. |
| Power the propellers take | Coefficient 0.0897 | Estimate: three quarters of the electrical power in the maker's test |
| Time the motors take to change speed | 33 ms | Measured on a similar 5-inch quad with other motors: [NeuroBEM](https://arxiv.org/abs/2106.08015), 2021 |
| Air drag | None | Left out, as for the X650. At speed a real one is slowed by the air. |
| Strength of the flight controller's turning commands | 20%, 23% and 10% of the X650's for roll, pitch and yaw | Calculated, so that both aircraft turn alike for the same command |
| Height of its middle on the ground | 7.2 cm | Measured in the simulator, on AirSim's drone model at this size. A real one without legs sits lower. |
| Places of the cameras | 4.4 cm ahead of and above the middle, 2.2 cm between the lenses | Calculated: the X650's 12 cm and 5.9 cm, made smaller. The cameras weigh nothing. |

The X650:

| X650 | Value | How we got it |
| --- | --- | --- |
| Motor to opposite motor, propeller size | 65 cm, 15 inches | Maker: [Holybro](https://docs.holybro.com/drone-development-kit/x650-development-kit/overview) |
| Mass | 2.8 kg | Estimate: the maker's 2 kg kit, a 699 g battery and 101 g for the rest |
| Thrust and top motor speed | 1.94 kg from each motor, 6,000 turns per minute | Calculated from [T-Motor's test](https://store.tmotor.com/product/mn4014-kv330-motor-navigator-type.html) of its motor with a similar 15-inch propeller |
| Throttle in a hover | 60% of the top speed | Calculated from mass and thrust |
| Inertia | See AirSim's X650 preset | Calculated from estimated places and masses of the parts |
| Turning force of the propellers, time the motors take to change speed | 0.016 m, 25 ms up and 50 ms down | Estimates |
| Air drag | None | Left out |
| Height of its middle on the ground | 19.3 cm | Measured in the simulator, on AirSim's drone model |

## Watch a flight

```sh
moon run uaviary:watch -- runs/first
```

This opens the [recording](docs/recording.md) in the range. You see the drone fly
its path again, the spheres of its course, its speed, how close it came to a
sphere and the depth pictures your script reported. It is drawn from the recorded
path and is not a video. No simulator or flight controller runs. Playback stops
once at the first contact. Press H for the keys, and drag in the scene to look
around.

Without a folder, `moon run uaviary:watch` opens a window that lists the sample runs
and the flights in `runs`, newest first. The command ends when you close the window.
There are no sample runs yet. Two options can follow the
folder: `--at 20` starts paused at 20 seconds, and `--picture view.png` saves the
screen and stops.

Watching needs Windows and the prepared sample. To watch a flight from Linux, copy
the four files of its recording to a Windows computer. The viewer does not open a
recording with a missing file, or one whose path, commands or decisions changed after
the flight. It names the file. Nothing protects `recording.json` itself, so the viewer
only notices when parts of it are missing or make no sense.

### From your own Unreal project

The Uaviary plugin has the same viewer for any level and game mode. Add
`UaviaryViewer` to your module's dependencies, then:

```cpp
#include "UaviaryViewer.h"

UaviaryViewer::FWatch Options;
Options.Folder = TEXT("C:/flights/first");
FString Error;
if (!UaviaryViewer::Watch(*GetWorld(), Options, Error))
{
	UE_LOG(LogTemp, Warning, TEXT("Cannot watch this flight: %s"), *Error);
}
```

The flight starts on the ground under the level's player start, or at
`Options.Ground`. Other options choose the drone's model, the first moment and what
happens when the person closes the viewer. `ListSamples` and `ListFlights` give you
the recordings to offer, and `SetCovered` holds the viewer while your own menu is in
front.
[UaviaryViewer.h](unreal/Uaviary/Source/UaviaryViewer/Public/UaviaryViewer.h)
describes each of them.

## Write your own pilot

Copy [examples/flight.py](examples/flight.py) into a new folder of your own in the
checkout, such as `mine`, and change the copy. New files there never call for another
build. The [pilot guide](docs/pilot.md) explains every call, unit and limit. Then try
a [course](docs/courses.md).

## Use several checkouts

Compiling PX4, the flight controller, takes about 10 minutes on Windows and 3 on
Linux. Uaviary keeps a copy of the result in a folder of your user account. Your next
checkout with the same PX4 copies it from there in under a minute. Its first
`uaviary:sample` then took us 6 minutes on Windows instead of 15. On Linux you save
less, because the simulator is compiled at the same time and takes almost as long.

The checkouts stay independent. Each one checks its copy and flies only with that.
If you change PX4 or its settings in one of them, the others do not notice. A damaged
copy is replaced, and you can delete the shared folder whenever no build is running.

You do not need to set anything. If you want to, set these in your environment before
you start moon:

| Setting | Effect |
| --- | --- |
| `UAVIARY_CONTROLLER_STORE` | The full path of another folder for the shared copies, or `off` to share nothing |
| `UAVIARY_REBUILD_CONTROLLER=1` | Compile PX4 again from the beginning, for this checkout only |
| `UAVIARY_CONTROLLER_SYMBOLS=keep` | Keep PX4's debugging information. The default is `strip`. |

[Shared flight controllers](docs/shared-controllers.md) says where the folder is, how to
see where a controller came from, and what to do when something is wrong.

## Build it into another project

```sh
moon run uaviary:runtime-development
moon run uaviary:runtime-shipping
```

Each one leaves an Unreal plugin, the flight controller, shared settings and
notices in `out/runtime/<config>`, with a receipt that lists every file.

## When something fails

- **`uv` or `moon` "is not recognized" (Windows) or "command not found" (Linux):**
  install it as described under [Prerequisites](#prerequisites) and open a new terminal.
- **`Invalid moon version`:** install moon 2.6.10. If the message stays,
  another moon comes first on your PATH.
- **Another tool is missing:** run `moon run uaviary:prereqs`.
- **A source folder is empty or at the wrong commit:** run
  `git submodule update --init --recursive`.
- **"The source has changed since this build":** the message names the files. Undo the
  change, or run `moon run uaviary:sample` again. If it names a new file of yours,
  [keep it in a folder of its own](docs/pilot.md#where-to-keep-your-files).
- **A flight does not start:** Uaviary gives up after 15 minutes on Windows or 3 on
  Linux, and says what it was still waiting for.
- **A flight fails:** read `reason` in `result.json`, then `simulator.log` beside it.

## Terms

Uaviary is available under the [Apache License 2.0](LICENSE). The simulator is a
[fork of Cosys-AirSim](https://github.com/martysaxton/uaviary-airsim) and the
flight controller a [fork of PX4](https://github.com/martysaxton/uaviary-px4).
Both keep their own licenses, listed in
[notices/THIRD_PARTY.md](notices/THIRD_PARTY.md). Unreal Engine is not included
and has its own license from Epic Games.

To help, read [CONTRIBUTING.md](CONTRIBUTING.md).
