# Contributing to Uaviary

Describe the behavior you want to change, and add a test that fails without your
change.

## Where changes go

| Change | Repository |
| --- | --- |
| Flights, scoring, builds, the range, the example | This one |
| Drone physics, cameras, the Python client | [uaviary-airsim](https://github.com/martysaxton/uaviary-airsim) |
| The flight controller | [uaviary-px4](https://github.com/martysaxton/uaviary-px4) |

Offer fixes that every user of AirSim or PX4 would want to those projects too.
PX4 has its own [rules for contributions](https://docs.px4.io/main/en/contribute/),
including how to mention help from AI tools.

If a change needs a new commit in one of the forks, publish that commit first.
Then update the submodule here.

## Check a change

```sh
uv sync --locked
uv run --locked python -m pytest --ignore tests/test_baseline.py
```

If you changed how the drone flies or what its cameras show, also prepare the
sample and run the flight checks. They take about 15 minutes on Windows and 5 on
Linux. Only Windows checks the cameras and courses.

```sh
moon run uaviary:sample
uv run --locked python -m pytest tests/test_baseline.py
```

Say which system you used and what the results were.

## What to include

Contribute only what you may share under the [project license](LICENSE). Do not
add Marketplace assets, recordings or code whose terms forbid commercial use.
If you add something made by others, list it in
[notices/THIRD_PARTY.md](notices/THIRD_PARTY.md). Leave out builds, flights
and personal settings.
