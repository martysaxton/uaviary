"""Fly a simulated drone through takeoff, hover and landing.

Commands are reported as JSON lines on standard output. Everything meant for
people goes to standard error.
"""

import argparse
import json
import math
import os
import sys
import threading
import time

from cosysairsim import ImageRequest, ImageType, LandedState, MultirotorClient

# Takeoff is reported done at about 2.5 m, while the drone still climbs to 3 m.
SETTLE_SIM_SECONDS = 2
HOVER_SIM_SECONDS = 8
MINIMUM_RISE_M = 1.0

# Limits in real seconds. The simulator can run slower than real time, so
# hovering must end early enough to leave time for landing.
CALL_TIMEOUT = 60
RECOVERY_CALL_TIMEOUT = 45
HOVER_DEADLINE = 110
RUN_LIMIT = 165

# The simulator runs on this same computer, and only on Windows does it render
# camera images.
HAS_CAMERAS = sys.platform == "win32"


def log(message):
    print(message, file=sys.stderr, flush=True)


def stop_overdue_run():
    log(f"Flight failed: still running after {RUN_LIMIT} seconds, giving up")
    os._exit(1)


class Pilot:
    def __init__(self, host, port, vehicle):
        self.host = host
        self.port = port
        self.vehicle = vehicle
        self.hover_deadline = time.monotonic() + HOVER_DEADLINE
        self.may_have_control = False
        self.may_be_armed = False
        self.may_be_flying = False

    def connect(self, call_timeout):
        self.client = MultirotorClient(
            ip=self.host, port=self.port, timeout_value=call_timeout
        )
        # confirmConnection() would print to standard output, so use ping().
        if self.client.ping() is not True:
            raise RuntimeError("the simulator did not answer ping")

    def read_state(self):
        state = self.client.getMultirotorState(vehicle_name=self.vehicle)
        self.sim_ns = state.timestamp
        return state

    def report(self, command, phase, **details):
        event = {"schema": 1, "command": command, "phase": phase}
        print(json.dumps({**event, "sim_ns": self.sim_ns, **details}), flush=True)

    def command(self, name, **args):
        """Run one command and raise an error unless it succeeds."""
        args["vehicle_name"] = self.vehicle
        self.read_state()
        self.report(name, "request", args=args)
        ok = False
        try:
            result = getattr(self.client, name)(**args)
            if name.endswith("Async"):
                # get() raises errors from the simulator. join() ignores them.
                result = result.get()
            elif name == "enableApiControl":
                # This call returns nothing, so ask whether it took effect.
                enabled = self.client.isApiControlEnabled(vehicle_name=self.vehicle)
                result = enabled is args["is_enabled"]
            ok = result is True
            self.read_state()
        except Exception as error:
            raise RuntimeError(f"{name} failed: {error}") from error
        finally:
            self.report(name, "result", ok=ok)
        if not ok:
            raise RuntimeError(f"{name} was refused")

    def check_cameras(self):
        if not HAS_CAMERAS:
            return
        depth, color = self.client.simGetImages(
            [
                ImageRequest("d455", ImageType.DepthPlanar, pixels_as_float=True, compress=False),
                ImageRequest("d455_color", ImageType.Scene, pixels_as_float=False, compress=False),
            ],
            vehicle_name=self.vehicle,
        )

        depth_pixels = depth.width * depth.height
        distances = depth.image_data_float
        if depth_pixels <= 0 or len(distances) != depth_pixels:
            raise RuntimeError(f"d455 sent an incomplete image {depth.message}")
        if not any(math.isfinite(metres) and metres > 2 for metres in distances):
            raise RuntimeError("d455 sees nothing beyond 2 m")

        color_pixels = color.width * color.height
        rgb = color.image_data_uint8
        if color_pixels <= 0 or len(rgb) != 3 * color_pixels:
            raise RuntimeError(f"d455_color sent an incomplete image {color.message}")
        if rgb == rgb[:3] * color_pixels:
            raise RuntimeError("d455_color sent a blank image")

        log(f"Cameras: depth {depth.width}x{depth.height}, color {color.width}x{color.height}")

    def settle(self):
        """Let the drone finish its climb, so that the hover starts level."""
        settled_ns = self.sim_ns + SETTLE_SIM_SECONDS * 1_000_000_000
        while self.read_state().timestamp < settled_ns:
            time.sleep(0.05)

    def hover(self, ground_down):
        self.command("hoverAsync")
        hover_end_ns = self.sim_ns + HOVER_SIM_SECONDS * 1_000_000_000
        self.check_cameras()
        while self.sim_ns < hover_end_ns:
            previous_ns = self.sim_ns
            state = self.read_state()
            if state.timestamp < previous_ns:
                raise RuntimeError("simulated time went backwards")
            # Positions are north, east, down, so climbing makes "down" smaller.
            rise = ground_down - state.kinematics_estimated.position.z_val
            if state.landed_state != LandedState.Flying or not rise >= MINIMUM_RISE_M:
                raise RuntimeError(f"not hovering: {rise:.2f} m above the start")
            if time.monotonic() > self.hover_deadline:
                raise RuntimeError("the simulator is too slow to finish the hover")
            time.sleep(0.1)

    def land(self):
        if not self.may_be_flying:
            return
        self.command("landAsync", timeout_sec=60)
        if self.read_state().landed_state != LandedState.Landed:
            raise RuntimeError("the drone is not on the ground after landing")
        self.may_be_flying = False

    def disarm(self):
        if not self.may_be_armed:
            return
        if self.read_state().landed_state != LandedState.Landed:
            raise RuntimeError("not disarming, because the drone is in the air")
        self.command("armDisarm", arm=False)
        self.may_be_armed = False

    def release_control(self):
        if not self.may_have_control:
            return
        self.command("enableApiControl", is_enabled=False)
        self.may_have_control = False

    def fly(self):
        self.connect(CALL_TIMEOUT)
        state = self.read_state()
        ground_down = state.kinematics_estimated.position.z_val
        if state.landed_state != LandedState.Landed or not math.isfinite(ground_down):
            raise RuntimeError("the drone must start on the ground")
        if not HAS_CAMERAS:
            log("Skipping cameras: the simulator only has them on Windows")
        self.check_cameras()

        self.may_have_control = True
        self.command("enableApiControl", is_enabled=True)
        self.may_be_armed = True
        self.command("armDisarm", arm=True)

        log("Taking off")
        self.may_be_flying = True
        self.command("takeoffAsync", timeout_sec=45)
        self.settle()
        log("Hovering")
        self.hover(ground_down)
        log("Landing")
        self.land()
        self.disarm()
        self.release_control()
        log("Flight complete")

    def recover(self):
        """After a failure, land, disarm and release control where possible."""
        if not self.may_have_control:
            return
        log("Trying to leave the drone safe")
        try:
            # The old connection may be broken, so start a new one.
            self.connect(RECOVERY_CALL_TIMEOUT)
        except Exception as error:
            log(f"Could not reconnect: {error}")
            return
        for step in (self.land, self.disarm, self.release_control):
            try:
                step()
            except Exception as error:
                log(f"Recovery problem: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=41451)
    parser.add_argument("--vehicle", default="x650")
    args = parser.parse_args()

    run_limit = threading.Timer(RUN_LIMIT, stop_overdue_run)
    run_limit.daemon = True
    run_limit.start()

    pilot = Pilot(args.host, args.port, args.vehicle)
    try:
        pilot.fly()
    except BaseException as error:
        log(f"Flight failed: {str(error) or type(error).__name__}")
        pilot.recover()
        raise


if __name__ == "__main__":
    main()
