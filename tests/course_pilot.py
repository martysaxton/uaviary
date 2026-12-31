"""Fly the easy sample course for tests/test_baseline.py. This pilot knows where the spheres are.

COURSE_AIM=sphere makes it fly into the nearest one instead.
"""

import array
import base64
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from cosysairsim import DrivetrainType, ImageRequest, ImageType, YawMode      # noqa: E402
from flight import Pilot, main                                                 # noqa: E402
import flight                                                                  # noqa: E402
from uaviary import courses                                                    # noqa: E402

SPEED, STEP_NS = 3.0, 400_000_000


def clearest_lane(spheres, width, height):
    """The straight line north, as east and height, that stays farthest from every sphere."""
    choices = [(east / 2, up / 2) for east in range(-int(width) + 3, int(width) - 2) for up in range(3, int(2 * height) - 2)]
    return max(choices, key=lambda lane: min(math.dist(lane, (s["position_ned_m"][1], -s["position_ned_m"][2])) - s["radius_m"]
                                             for s in spheres))


class CoursePilot(Pilot):
    def picture(self):
        """A small copy of the depth picture, in millimetres."""
        view, = self.client.simGetImages([ImageRequest("d455", ImageType.DepthPlanar, True, False)], vehicle_name=self.vehicle)
        rows, columns = range(0, view.height, 14), range(0, view.width, 14)
        near = [view.image_data_float[r * view.width + c] for r in rows for c in columns]
        pixels = array.array("H", (round(1000 * d) if 0 < d < 60 else 0 for d in near))
        return dict(width=len(columns), height=len(rows), depth_mm=base64.b64encode(pixels.tobytes()).decode())

    def hover(self, ground_down):
        """Fly the course where the example pilot would hover."""
        course = courses.named("easy")
        settings, spheres = course["settings"], course["spheres"]
        if os.environ.get("COURSE_AIM") == "sphere":
            north, east, down = min((s["position_ned_m"] for s in spheres), key=lambda place: place[0])
            lane, end = (east, -down), north
        else:
            lane, end = clearest_lane(spheres, settings["width_m"], settings["height_m"]), settings["length_m"] + 3
        start, settled = self.read_state().kinematics_estimated.position, False
        while True:
            # Take the picture first. It is slow, and the drone moves on meanwhile.
            picture = self.picture()
            moving = self.read_state().kinematics_estimated
            place, speed = moving.position, moving.linear_velocity
            north, east, up = place.x_val - start.x_val, place.y_val - start.y_val, ground_down - place.z_val
            if north >= end:
                break
            if self.client.simGetCollisionInfo(self.vehicle).object_name.startswith("Sphere"):
                break       # land normally, so that only Uaviary's own observer can fail the flight
            side, rise = lane[0] - east, lane[1] - up
            # Settle in the lane before the spheres begin, then stay in it.
            settled = settled or (math.hypot(side, rise) < 0.2 and speed.get_length() < 0.2)
            velocity = [SPEED if settled else 0.0, max(-1.5, min(1.5, side / 2)), -max(-1.0, min(1.0, rise / 2))]
            print(flight.json.dumps(dict(schema=1, phase="decision", sim_ns=self.sim_ns, velocity_ned_m_s=velocity,
                                         depth=picture)), flush=True)
            self.client.moveByVelocityAsync(*velocity, 5, DrivetrainType.MaxDegreeOfFreedom, YawMode(False, 0), vehicle_name=self.vehicle)
            decided = self.sim_ns
            while self.read_state().timestamp - decided < STEP_NS:
                pass


if __name__ == "__main__":
    flight.Pilot = CoursePilot
    main()
