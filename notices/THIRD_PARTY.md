# Work by others

Uaviary's own files are under the [Apache License 2.0](../LICENSE). It also uses
the work below, which keeps its own terms.

## Included as source

| Work | License | Where |
| --- | --- | --- |
| [Cosys-AirSim](https://github.com/Cosys-Lab/Cosys-AirSim), based on Microsoft AirSim, with changes for Uaviary | MIT | `deps/airsim/LICENSE` |
| Parts included in Cosys-AirSim | Several | `deps/airsim/THIRD_PARTY_LICENSES.md` |
| [PX4 Autopilot](https://github.com/PX4/PX4-Autopilot), with changes for Uaviary | BSD 3-Clause | `deps/px4/LICENSE` |
| Parts included in PX4 | Several | Beside each part in `deps/px4` |

The commit history of both forks shows what was changed.

## Downloaded during a build

| Work | License | Used for |
| --- | --- | --- |
| [rpclib](https://github.com/rpclib/rpclib) 2.3.1, from [this copy](https://github.com/WouterJansen/rpclib/tree/v2.3.1) | MIT | Connections to the simulator |
| [Eigen](https://eigen.tuxfamily.org) 3.4.1, from [this copy](https://github.com/WouterJansen/eigen/tree/3.4.1r) | MPL 2.0, with parts under BSD and other terms | Calculations in the simulator |
| Python packages listed in `uv.lock` | Each package's own | Flights, builds and tests |

## Included in a finished build

A built flight controller has a `LICENSES` folder with the license of everything
inside it. On Windows that includes Cygwin's library and a few others under the
LGPL, with their source code. Keep that folder with the flight controller when
you pass it on. AirSim's notices are in the build's `notices` folder.

## Needed but not included

Unreal Engine is licensed by Epic Games under the
[Unreal Engine End User License Agreement](https://www.unrealengine.com/eula).
The range uses only Unreal's basic shapes and materials made for Uaviary.

The flight viewer uses the copy of [OpenSSL](https://www.openssl.org) 1.1.1 that
comes with Unreal, under the OpenSSL and SSLeay licenses. A program you package with
the viewer contains it.
