# Sphere courses

A course is a stretch of the range filled with solid spheres. Your pilot takes
off, flies north between them without touching one, and lands beyond the finish.
Courses need the rendered range, so they only work on Windows.

## Fly one

Prepare the sample once with `moon run uaviary:sample`. Then:

```text
uv run --locked python -m uaviary fly --pilot tests/course_pilot.py --course easy --out runs/easy
```

[tests/course_pilot.py](../tests/course_pilot.py) is a simple pilot that knows
where the spheres of `easy` are. It flies as if every course were `easy`, so use it
for that one only. Yours should find the spheres with its cameras.

| Course | Length | Spheres | What it takes |
| --- | --- | --- | --- |
| `easy` | 60 m | 12 | There is plenty of room on a straight line north. |
| `medium` | 60 m | 35 | A straight line north still fits, if you choose it well. |
| `hard` | 80 m | 120 | No straight line north leaves more than 25 cm beside the propellers, so expect to turn. |

All three are 20 m wide and 8 m high. They are generated from the seeds and
settings in [uaviary/courses.py](../uaviary/courses.py) each time you fly.

## The rules

The drone starts on the pad, facing north. The course is centred on it and begins
there. A flight passes when the drone:

- touches no sphere,
- crosses the finish, which is the full length north of the start,
- stays within the width and height until then,
- lands and comes to rest.

The width, height and length are measured to the middle of the drone, from where
it stood. Only its body can touch a sphere. The propellers pass through.

[Report the same commands](pilot.md#report-each-command) as on any flight, but
leave out `hoverAsync`, which a course does not need. Do not report the calls that
steer, such as `moveByVelocityAsync`. The limits on hovering do not apply, and the
hover and landing measurements in `result.json` stay `null`. As always, the
script has 180 seconds of real time.

## Make your own

```python
from uaviary import courses

settings = courses.Settings(length_m=100, width_m=30, height_m=10, spheres=60)
courses.write("my-course.json", courses.generate(7, settings))
```

Run this from the checkout with `uv run --locked python`, then fly your own pilot with
`--course my-course.json`. The first number is the seed, any whole number. The same
seed and settings always give the same course. Another seed gives another course.

| Setting | Default | Meaning |
| --- | --- | --- |
| `length_m` | 60 | From the start to the finish |
| `width_m` | 20 | Half of it on each side of the start |
| `height_m` | 8 | Above the ground |
| `spheres` | 30 | How many |
| `smallest_radius_m` | 0.4 | Each sphere's radius is chosen between these two |
| `largest_radius_m` | 1.5 | |

At 3 m/s the default length takes 20 seconds, which leaves time to take off and
land even on a slow computer. The spheres are large enough to see from far away
and small enough to fly around.

Every course keeps some room:

- No sphere is in the first 8 m, where the drone climbs, or in the last 4 m.
- Spheres are at least 1.6 m apart. The drone is 1.03 m across with its
  propellers, so it fits between any two.
- Every sphere is whole and inside the course. None is sunk into the ground.

Settings that cannot give such a course are refused, with the reason. The range has
room for courses up to 190 m long and 50 m wide.

## The file

A course file is JSON:

```json
{
 "schema": 1,
 "seed": 7,
 "settings": {
  "length_m": 100, "width_m": 30, "height_m": 10, "spheres": 60,
  "smallest_radius_m": 0.4, "largest_radius_m": 1.5
 },
 "spheres": [
  {"position_ned_m": [41.2, -3.5, -2.8], "radius_m": 0.9}
 ]
}
```

| Field | Meaning |
| --- | --- |
| `schema` | Always 1 |
| `name` | The name of a sample course. Left out for others. |
| `seed`, `settings` | What the course was made from |
| `spheres` | One entry for each sphere. The example shows only the first. |
| `position_ned_m` | Its centre: metres north, east and **down** from the ground under the start. Above the ground, down is negative. |
| `radius_m` | Its radius in metres |

In the simulator the spheres are called `Sphere0`, `Sphere1` and so on, in the
order of the file. A failed flight names the one that was touched.
