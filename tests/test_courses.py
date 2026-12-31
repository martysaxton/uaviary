"""Sphere courses: the same seed and settings always give the same course, and every course can be flown."""

from dataclasses import asdict, fields, replace
import inspect
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys

import pytest

SEEDS = range(20)
ENDS_CLEAR_M = 2.0      # the least free length at either end: the X650 is 1.03 m across with its propellers

# Generate one course and list every file that was opened for it, apart from Python code.
GENERATE = """
import json, sys
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" else None)
from uaviary import courses
course = courses.generate(7, courses.Settings(**json.loads(sys.argv[1])))
print(json.dumps([course, [name for name in opened if not name.endswith((".py", ".pyc"))]]))
"""


@pytest.fixture
def courses():
    from uaviary import courses
    return courses


@pytest.fixture
def settings(courses):
    return courses.Settings(length_m=50, width_m=16, height_m=8, spheres=30, smallest_radius_m=0.4, largest_radius_m=1.2)


def test_the_same_seed_and_settings_give_the_same_course(courses, settings):
    first = courses.generate(7, settings)
    random.seed(1)
    assert courses.generate(7, settings) == first
    assert first["spheres"] and first["seed"] == 7 and first["settings"] == asdict(settings)
    # What the course says about itself is enough to make it again.
    assert courses.generate(first["seed"], courses.Settings(**first["settings"])) == first


def test_a_course_comes_only_from_its_seed_and_settings(courses, settings):
    """No layout is read from anywhere, and every run of Python gives the same course."""
    assert list(inspect.signature(courses.generate).parameters) == ["seed", "settings"]
    assert {field.name for field in fields(settings)} == {
        "length_m", "width_m", "height_m", "spheres", "smallest_radius_m", "largest_radius_m"}
    for salt in ("1", "2"):
        done = subprocess.run([sys.executable, "-B", "-c", GENERATE, json.dumps(asdict(settings))], capture_output=True, text=True,
                              cwd=Path(__file__).parents[1], env=os.environ | {"PYTHONHASHSEED": salt}, timeout=60)
        assert done.returncode == 0, done.stderr
        course, opened = json.loads(done.stdout)
        assert opened == []
        assert course == courses.generate(7, settings)


def test_another_seed_gives_other_spheres(courses, settings):
    """Two seeds share no sphere, so their courses are not picked or thinned from one stored layout."""
    places = [tuple(sphere["position_ned_m"]) for seed in SEEDS for sphere in courses.generate(seed, settings)["spheres"]]
    assert len(places) == len(set(places)) == len(SEEDS) * settings.spheres


@pytest.mark.parametrize("change", [dict(length_m=51), dict(width_m=17), dict(height_m=9), dict(spheres=29),
                                    dict(smallest_radius_m=0.5), dict(largest_radius_m=1.1)])
def test_another_setting_gives_another_course(courses, settings, change):
    assert courses.generate(7, replace(settings, **change))["spheres"] != courses.generate(7, settings)["spheres"]


@pytest.mark.parametrize("change", [{}, dict(length_m=80, width_m=24, height_m=6, spheres=12, largest_radius_m=1.5)])
def test_spheres_are_inside_the_bounds_and_leave_the_start_and_finish_clear(courses, settings, change):
    settings = replace(settings, **change)
    assert min(courses.START_CLEAR_M, courses.FINISH_CLEAR_M) >= ENDS_CLEAR_M
    for seed in SEEDS:
        course = courses.generate(seed, settings)
        assert course["schema"] == 1 and len(course["spheres"]) == settings.spheres
        for sphere in course["spheres"]:
            (north, east, down), radius = sphere["position_ned_m"], sphere["radius_m"]
            assert settings.smallest_radius_m <= radius <= settings.largest_radius_m
            assert -settings.width_m / 2 <= east - radius and east + radius <= settings.width_m / 2
            assert 0 <= -down - radius and -down + radius <= settings.height_m
            assert courses.START_CLEAR_M <= north - radius and north + radius <= settings.length_m - courses.FINISH_CLEAR_M


def test_spheres_do_not_overlap_and_leave_room_for_the_drone(courses, settings):
    assert courses.GAP_M > 1.05
    for seed in SEEDS:
        spheres = courses.generate(seed, settings)["spheres"]
        for i, a in enumerate(spheres):
            for b in spheres[:i]:
                gap = math.dist(a["position_ned_m"], b["position_ned_m"]) - a["radius_m"] - b["radius_m"]
                assert gap >= courses.GAP_M - 1e-9


@pytest.mark.parametrize("change", [dict(length_m=0), dict(spheres=-1), dict(spheres=2.5), dict(width_m=math.nan),
                                    dict(smallest_radius_m=2), dict(largest_radius_m=5), dict(spheres=100_000)])
def test_settings_that_cannot_make_a_course_are_refused(courses, settings, change):
    with pytest.raises(ValueError):
        courses.generate(1, replace(settings, **change))


def test_a_course_survives_being_written_and_read(tmp_path, courses, settings):
    course = courses.generate(3, settings)
    courses.write(tmp_path / "course.json", course)
    assert courses.read(tmp_path / "course.json") == course


@pytest.mark.parametrize("damage", [
    lambda c: c.update(schema=2), lambda c: c.pop("spheres"), lambda c: c["spheres"][0].update(radius_m=0),
    lambda c: c["spheres"][0].update(position_ned_m=[1, 2]), lambda c: c["settings"].update(length_m="long")])
def test_a_damaged_course_is_refused_by_name(tmp_path, courses, settings, damage):
    course = courses.generate(3, settings)
    damage(course)
    (tmp_path / "bad.json").write_text(json.dumps(course), encoding="utf-8")
    with pytest.raises(ValueError, match="bad.json"):
        courses.read(tmp_path / "bad.json")


def test_every_sample_course_can_be_generated_by_name(courses):
    assert len(courses.SAMPLES) >= 3
    for name, (seed, settings) in courses.SAMPLES.items():
        assert courses.named(name) == courses.generate(seed, settings) | {"name": name}
    with pytest.raises(ValueError, match=", ".join(courses.SAMPLES)):
        courses.named("no such course")
