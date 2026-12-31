"""Watch a flight through a connection of its own. The observer only reads, so what it records is independent of the pilot."""

import math
import queue
import threading
import time

from . import aircraft

# camera: (AirSim's image type, pixels as floating point)
CAMERAS = {"d455": ("DepthPlanar", True), "d455_color": ("Scene", False)}
STATE_INTERVAL_S = 0.04
FRAME_INTERVAL_S = 0.5


def valid_frame(camera, image):
    """Whether a picture is complete and shows something: depth beyond 2 m, or more than one color."""
    import numpy as np

    size = image.width * image.height
    if image.width <= 0 or image.height <= 0 or image.time_stamp <= 0:
        return False
    if camera == "d455":
        depth = np.asarray(image.image_data_float, dtype=float)
        return depth.size == size and bool((np.isfinite(depth) & (depth > 2)).any())
    pixels = np.frombuffer(bytes(image.image_data_uint8), np.uint8)
    return pixels.size == 3 * size and bool((pixels.reshape(-1, 3) != pixels[:3]).any())


def vector(value):
    return [value.x_val, value.y_val, value.z_val]


class OtherSession(RuntimeError):
    """The port answers, but with somebody else's simulator."""


class Observer:
    """Samples the vehicle and, when rendered, both cameras until stopped. ``read`` returns what is new."""

    vehicle = aircraft.DEFAULT

    def __init__(self, host, port, rendered, tag, vehicle):
        self.vehicle = vehicle
        self.address, self.rendered = dict(ip=host, port=port, timeout_value=30), rendered
        self.events, self.stopping, self.error = queue.SimpleQueue(), threading.Event(), None
        client = self.connect()
        # Windows and WSL can share ports without seeing each other's sessions.
        if tag not in client.getSettingsString():
            raise OtherSession(f"port {port} belongs to another simulator. Wait for it to finish, then fly again.")
        self.vehicles = client.listVehicles()
        if vehicle not in self.vehicles:
            raise RuntimeError(f"the simulator has {self.vehicles or 'no vehicles'}, not {vehicle}")
        self.home = [math.nan] * 3
        self.sim_ns = client.getMultirotorState(vehicle_name=vehicle).timestamp
        # Pictures take much longer than states, so each has its own connection.
        watchers = [self.states, self.frames] if rendered else [self.states]
        self.threads = [threading.Thread(target=self.guard, args=(watch,), daemon=True) for watch in watchers]
        for thread in self.threads:
            thread.start()

    def connect(self):
        from cosysairsim import MultirotorClient

        client = MultirotorClient(**self.address)
        if client.ping() is not True:
            raise RuntimeError("the simulator did not answer")
        return client

    def guard(self, watch):
        try:
            watch(self.connect())
        except Exception as error:
            if not self.stopping.is_set():
                self.error = error

    def add(self, **event):
        self.events.put(dict(schema=1, source="observer", vehicle=self.vehicle, **event))

    def states(self, client):
        from cosysairsim import LandedState

        touched = 0
        while not self.stopping.wait(STATE_INTERVAL_S):
            state = client.getMultirotorState(vehicle_name=self.vehicle)
            truth = client.simGetGroundTruthKinematics(vehicle_name=self.vehicle)
            if state.timestamp == self.sim_ns:
                continue
            self.sim_ns = state.timestamp
            if not all(map(math.isfinite, self.home)):      # PX4 has none until its GPS has a fix
                home = client.getHomeGeoPoint(vehicle_name=self.vehicle)
                self.home = [home.latitude, home.longitude, home.altitude]
            self.add(kind="state", sim_ns=state.timestamp,
                     landed_state="Landed" if state.landed_state == LandedState.Landed else "Flying",
                     position_ned_m=vector(truth.position), estimated_ned_m=vector(state.kinematics_estimated.position),
                     orientation_wxyz=[getattr(truth.orientation, f"{part}_val") for part in "wxyz"],
                     velocity_ned_m_s=vector(truth.linear_velocity))
            if self.rendered:       # without rendering there is nothing but the ground to touch
                touch = client.simGetCollisionInfo(vehicle_name=self.vehicle)
                # Not has_collided: the simulator clears it for everyone when the pilot asks first.
                if touch.time_stamp != touched:
                    touched = touch.time_stamp
                    self.add(kind="contact", sim_ns=touched, object=touch.object_name)

    def frames(self, client):
        from cosysairsim import ImageRequest, ImageType

        requests = [ImageRequest(name, getattr(ImageType, kind), floats, False) for name, (kind, floats) in CAMERAS.items()]
        while not self.stopping.wait(FRAME_INTERVAL_S):
            for camera, image in zip(CAMERAS, client.simGetImages(requests, vehicle_name=self.vehicle)):
                self.add(kind="frame", sim_ns=max(self.sim_ns, image.time_stamp), camera=camera, time_stamp=image.time_stamp,
                         width=image.width, height=image.height, valid=valid_frame(camera, image))

    def read(self):
        """Everything seen since the last call, in order. A lost simulator is reported once nothing is left."""
        found = []
        while not self.events.empty():
            found.append(self.events.get())
        if self.error and not found:
            raise RuntimeError(f"the observer lost the simulator: {self.error}")
        return found

    def stop(self, timeout_s):
        self.stopping.set()
        end = time.monotonic() + timeout_s
        for thread in self.threads:
            thread.join(max(0, end - time.monotonic()))


def distance(a, b):
    return math.dist(a["position_ned_m"], b["position_ned_m"])
