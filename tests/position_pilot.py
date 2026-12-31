"""Fly the example flight with a weave before the hover, and note what a pilot is told about the position meanwhile.

tests/test_baseline.py compares the notes with where the drone really was. POSITION_NOTES names the file to write.
"""

import json
import os
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from cosysairsim import DrivetrainType, MultirotorClient, YawMode    # noqa: E402
import flight                                                        # noqa: E402

LEG_NS = 2_000_000_000
WEAVE = [(2, 0, -0.5), (0, 2, 0), (-2, 0, 0.5), (0, -2, 0)] * 2 + [(0, 0, 0)]      # north, east, down in m/s


def place(value):
    return [value.x_val, value.y_val, value.z_val]


class PositionPilot(flight.Pilot):
    def note(self):
        """Read as fast as the simulator answers. The true position carries no time, so read the clock on both sides."""
        client = MultirotorClient(ip=self.host, port=self.port, timeout_value=flight.CALL_TIMEOUT)
        while not self.noted.is_set():
            told = client.getMultirotorState(vehicle_name=self.vehicle)
            true = client.simGetGroundTruthKinematics(vehicle_name=self.vehicle)
            after = client.getMultirotorState(vehicle_name=self.vehicle)
            self.notes.append(dict(sim_ns=told.timestamp, told_ned_m=place(told.kinematics_estimated.position),
                                   after_ns=after.timestamp, true_ned_m=place(true.position)))

    def wait(self):
        begin = self.read_state().timestamp
        while self.read_state().timestamp - begin < LEG_NS:
            pass

    def hover(self, ground_down):
        # PX4 is about to change from its takeoff to holding. AirSim can take that for somebody else's command, and then
        # it stops passing on the pilot's.
        self.wait()
        self.notes, self.noted = [], threading.Event()
        reader = threading.Thread(target=self.note, daemon=True)
        reader.start()
        for velocity in WEAVE:
            self.client.moveByVelocityAsync(*velocity, 5, DrivetrainType.MaxDegreeOfFreedom, YawMode(False, 0),
                                            vehicle_name=self.vehicle)
            self.wait()
        self.noted.set()
        reader.join()
        Path(os.environ["POSITION_NOTES"]).write_text(json.dumps(self.notes), encoding="utf-8")
        super().hover(ground_down)


if __name__ == "__main__":
    flight.Pilot = PositionPilot
    flight.main()
