"""The aircraft that can be flown, by name. Unreal reads the same file. README.md lists where its numbers come from."""

from dataclasses import dataclass
import json
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "unreal/Uaviary/Resources/aircraft.json"
DEFAULT = "x650"


@dataclass(frozen=True)
class Aircraft:
    name: str
    title: str
    mass_kg: float
    wheelbase_m: float          # from one motor to the one diagonally opposite
    propeller_m: float
    body_height_m: float        # from the ground to the middle of the body, standing on level ground
    hover_throttle: float       # 0 to 1, what PX4 asks of each motor
    settings: dict              # how its vehicle differs from the one in x650.json

    def fit(self, chosen):
        """Turn AirSim's settings for the X650 into settings for this aircraft."""
        vehicle = chosen["Vehicles"].pop(DEFAULT)
        merge(vehicle, self.settings)
        chosen["Vehicles"][self.name] = vehicle


def merge(target, changes):
    for name, value in changes.items():
        if isinstance(value, dict) and isinstance(target.get(name), dict):
            merge(target[name], value)
        else:
            target[name] = value


AIRCRAFT = {item["name"]: Aircraft(**item) for item in json.loads(FILE.read_text(encoding="utf-8"))["aircraft"]}


def named(name):
    if name not in AIRCRAFT:
        raise ValueError(f"there is no aircraft {name!r}. Choose one of: {', '.join(AIRCRAFT)}")
    return AIRCRAFT[name]
