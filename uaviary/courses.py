"""Sphere courses to fly through, generated from a seed and a few settings.

A course is a box in front of the drone. Positions are north, east, down in metres, from the ground under the drone's
start. The course leads north. The same seed and settings always give the same course, on every system.
"""

from dataclasses import asdict, dataclass, fields
import json
import math
from pathlib import Path
import random

from .manifest import unique

START_CLEAR_M, FINISH_CLEAR_M = 8, 4        # no spheres this close to either end
GAP_M = 1.6                                 # between any two spheres: the X650 with its propellers is 1.03 m across
ATTEMPTS = 2000


@dataclass(frozen=True)
class Settings:
    length_m: float = 60
    width_m: float = 20
    height_m: float = 8
    spheres: int = 30
    smallest_radius_m: float = 0.4
    largest_radius_m: float = 1.5


SAMPLES = {
    "easy": (1, Settings(spheres=12)),
    "medium": (2, Settings(spheres=35)),
    "hard": (3, Settings(length_m=80, spheres=120)),
}


def check(settings):
    for field in fields(Settings):
        value = getattr(settings, field.name)
        if type(value) not in ((int,) if field.name == "spheres" else (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{field.name} must be a positive number, not {value!r}")
    if settings.smallest_radius_m > settings.largest_radius_m:
        raise ValueError("smallest_radius_m is larger than largest_radius_m")
    if 2 * settings.largest_radius_m > min(settings.width_m, settings.height_m, settings.length_m - START_CLEAR_M - FINISH_CLEAR_M):
        raise ValueError("the largest sphere does not fit between the sides, or between the start and finish")
    if 2 * (settings.largest_radius_m + GAP_M) > max(settings.width_m, settings.height_m):
        raise ValueError("one sphere could block the way. Use smaller ones, or a wider or higher course.")


def generate(seed, settings):
    """Place spheres one at a time, each where it keeps a gap to all others."""
    check(settings)
    if type(seed) is not int:
        raise ValueError(f"the seed must be a whole number, not {seed!r}")
    # Python promises the same random() for the same text on every version.
    numbers = random.Random(json.dumps([seed, *(float(value) for value in asdict(settings).values())]))

    def between(low, high):
        return low + (high - low) * numbers.random()

    spheres = []
    for _ in range(settings.spheres):
        for _ in range(ATTEMPTS):
            radius = between(settings.smallest_radius_m, settings.largest_radius_m)
            side, top = settings.width_m / 2 - radius, settings.height_m - radius
            place = [between(START_CLEAR_M + radius, settings.length_m - FINISH_CLEAR_M - radius), between(-side, side), -between(radius, top)]
            if all(math.dist(place, other["position_ned_m"]) >= radius + other["radius_m"] + GAP_M for other in spheres):
                spheres.append(dict(position_ned_m=place, radius_m=radius))
                break
        else:
            raise ValueError(f"only {len(spheres)} of {settings.spheres} spheres fit. Use fewer or smaller ones, or a larger course.")
    return dict(schema=1, seed=seed, settings=asdict(settings), spheres=spheres)


def named(name):
    if name not in SAMPLES:
        raise ValueError(f"there is no sample course {name!r}. Choose one of: {', '.join(SAMPLES)}")
    return generate(*SAMPLES[name]) | {"name": name}


def valid(course):
    """Raise ValueError unless this is a complete course."""
    def numbers(values, count):
        return type(values) is list and len(values) == count and all(type(v) in (int, float) and math.isfinite(v) for v in values)

    if type(course) is not dict or course.get("schema") != 1:
        raise ValueError("it is not a version 1 course")
    if course.keys() - {"name"} != {"schema", "seed", "settings", "spheres"} or type(course["seed"]) is not int:
        raise ValueError("it has missing or unknown parts")
    if type(course.get("name", "")) is not str:
        raise ValueError("its name is not text")
    if type(course["settings"]) is not dict or course["settings"].keys() != {field.name for field in fields(Settings)}:
        raise ValueError("its settings are incomplete")
    check(Settings(**course["settings"]))
    if type(course["spheres"]) is not list:
        raise ValueError("it has no list of spheres")
    for number, sphere in enumerate(course["spheres"]):
        if type(sphere) is not dict or sphere.keys() != {"position_ned_m", "radius_m"} or not numbers(sphere["position_ned_m"], 3) \
                or not numbers([sphere["radius_m"]], 1) or sphere["radius_m"] <= 0:
            raise ValueError(f"sphere {number} is not valid")
    return course


def write(path, course):
    Path(path).write_text(json.dumps(valid(course), indent=1) + "\n", encoding="utf-8", newline="\n")


def read(path):
    try:
        return valid(json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique))
    except (OSError, ValueError) as error:
        raise ValueError(f"{Path(path).name} is not a usable course: {error}") from None
