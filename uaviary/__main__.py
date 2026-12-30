"""The steps that moon runs. Each can also be run on its own from the project folder."""

import argparse
import os
from pathlib import Path
import sys

from . import dependencies, inputs, prepare


def parser():
    top = argparse.ArgumentParser(prog="uv run --locked python -m uaviary", description=__doc__)
    steps = top.add_subparsers(dest="step", required=True)
    steps.add_parser("verify", help="fetch missing sources and check their commits")
    for name, text in (("px4", "build the flight controller"), ("airsim", "build the simulator's libraries"),
                       ("runtime", "assemble the parts a host project uses")):
        steps.add_parser(name, help=text).add_argument("config", choices=prepare.CONFIGS)
    steps.add_parser("sample", help="build the public range")
    flight = steps.add_parser("fly", help="fly a pilot script on the prepared sample and score the flight")
    flight.add_argument("--pilot", required=True, metavar="SCRIPT", help="a Python program you trust")
    flight.add_argument("--out", required=True, metavar="FOLDER", help="a new folder in this checkout for the results")
    return top


def main(arguments=None):
    try:
        options = parser().parse_args(arguments)
    except SystemExit as stop:
        return stop.code
    root = Path.cwd()
    if not (root / "moon.yml").is_file():
        print(f"Run this from Uaviary's folder, not {root}", file=sys.stderr)
        return 2
    if options.step == "fly":
        from .flight import fly

        return fly(root, options.pilot, options.out)
    try:
        inputs.symbols(os.environ)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    try:
        match options.step:
            case "verify":
                for item in dependencies.resolve(root):
                    print(f"{item['path']}: {item['revision']}{' with local edits' if item['edited'] else ''}")
            case "px4":
                prepare.px4(root, options.config)
            case "airsim":
                prepare.airsim(root, options.config)
            case "runtime":
                prepare.runtime(root, options.config)
            case "sample":
                prepare.sample(root)
    except (RuntimeError, ValueError, OSError) as error:
        print(f"{options.step} failed: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
