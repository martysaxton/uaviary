"""Scripted flights in which simulated time stands still between steps, so that each measurement belongs to one moment.

PX4 connects to a relay here, and the relay to the simulator. The simulator never moves on before PX4 has answered, so
holding back PX4's answer stops time, and letting N answers through advances exactly N ticks.
"""

from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
import json
import math
import select
import socket
import struct
import threading
import time

import numpy as np

from uaviary import aircraft, flight, observer, session

STEP_TICKS = 11         # 33 ms of simulated time
OFFBOARD_AT, ARM_AT = 40, 60
EAST = math.pi / 2      # the vehicle starts facing east
# Commanded velocity from each step onward: north, east, down in m/s.
RESPONSE = [(0, 0, 0, 0), (90, 0, 0, -1), (250, 0, 0, 0), (427, 2, 0, 0), (545, 0, 0, 0), (663, 0, 0, -1), (722, 0, 0, 0),
            (810, 0, 0, 0.5), (900, 0, 0, 0)]
STEADY, FITTED = range(310, 425), range(250, 810)
CAMERA = [(0, 0, 0, 0), (90, 0, 0, -1), (250, 0, 0, 0), (290, 1.5, 0, 0), (380, 0, 1, -0.3), (440, 0, 0, 0), (500, 0, 0, 0.5),
          (560, 0, 0, 0)]
FAULTS = ("irregular_steps", "not_awaited", "wrong_time", "duplicate", "replies_while_held", "without_lockstep_flag")
SENSOR, ACTUATORS = 107, 93     # HIL_SENSOR and HIL_ACTUATOR_CONTROLS


class Relay:
    """Passes everything between the simulator and PX4 unchanged, checks every tick and can hold time."""

    def __init__(self, port):
        self.server = socket.create_server((session.HOST, port))
        self.changed, self.faults, self.motors = threading.Condition(), Counter(), []
        self.clock_us, self.ticks, self.answered, self.delivered = None, 0, True, True
        self.credits, self.withheld = None, None        # credits: answers to let through, or None while time runs freely
        self.closing, self.error = False, None

    def connect(self, port, timeout_s):
        end = time.monotonic() + timeout_s
        while True:
            try:
                self.simulator = socket.create_connection((session.HOST, port), 1)
                break
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)
        self.server.settimeout(max(1, end - time.monotonic()))
        self.px4 = self.server.accept()[0]
        for link in (self.simulator, self.px4):
            link.settimeout(None)
            link.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        links = {self.simulator: (bytearray(), self.from_simulator), self.px4: (bytearray(), self.from_px4)}
        try:
            while not self.closing:
                for link in select.select(list(links), [], [], 0.5)[0]:
                    data = link.recv(65536)
                    if not data:
                        raise ConnectionError("the simulator or PX4 closed the connection")
                    buffer, handle = links[link]
                    buffer += data
                    with self.changed:
                        for message in messages(buffer):
                            handle(*message)
        except (OSError, ValueError) as error:
            with self.changed:
                self.error = self.error or error
                self.changed.notify_all()

    def from_simulator(self, kind, payload, raw):
        if kind == SENSOR and payload[64] == 0:         # PX4 takes its time from the first sensor
            stamp = int.from_bytes(payload[:8], "little")
            if self.clock_us is not None:
                self.faults["irregular_steps"] += stamp - self.clock_us != session.TICK_NS // 1000
                self.faults["not_awaited"] += not self.delivered
            self.clock_us, self.answered, self.delivered = stamp, False, False
            self.ticks += 1
            self.changed.notify_all()
        self.px4.sendall(raw)

    def from_px4(self, kind, payload, raw):
        if kind != ACTUATORS:
            self.simulator.sendall(raw)
            return
        stamp, flags = struct.unpack_from("<QQ", payload)
        self.faults["without_lockstep_flag"] += not flags & 1
        self.faults["wrong_time"] += stamp != self.clock_us
        self.faults["duplicate"] += stamp == self.clock_us and self.answered
        self.motors.append((stamp, sum(struct.unpack_from("<4f", payload, 16)) / 4))
        self.answered = True
        if self.withheld:
            self.faults["replies_while_held"] += 1
        elif self.credits == 0:
            self.withheld = raw
            self.changed.notify_all()
        else:
            self.credits = None if self.credits is None else self.credits - 1
            self.simulator.sendall(raw)
            self.delivered = True

    def held(self, timeout_s=60):
        if not self.changed.wait_for(lambda: self.error or self.withheld, timeout_s) or self.error:
            raise RuntimeError(f"time did not stop at a tick: {self.error or 'timed out'}")
        return self.clock_us

    def hold(self):
        """Stop time at the next tick and return it in microseconds."""
        with self.changed:
            self.credits = 0
            return self.held()

    def step(self, ticks):
        """Advance exactly this many ticks and stop again."""
        with self.changed:
            start, count = self.held(), self.ticks
            raw, self.withheld, self.credits, self.delivered = self.withheld, None, ticks - 1, True
            self.simulator.sendall(raw)
            stamp = self.held()
            if self.ticks != count + ticks or stamp != start + ticks * session.TICK_NS // 1000:
                raise RuntimeError(f"{ticks} ticks from {start} us ended at {stamp} us")
            return stamp

    def close(self):
        self.closing = True
        for link in (self.server, getattr(self, "simulator", None), getattr(self, "px4", None)):
            if link:
                link.close()


def messages(buffer):
    """Take each complete MAVLink message from a buffer as its number, its payload with zeros restored, and its bytes."""
    while len(buffer) >= 3:
        if buffer[0] not in (0xFD, 0xFE):
            raise ValueError("the simulator link carried something other than MAVLink")
        second = buffer[0] == 0xFD
        header = 10 if second else 6
        total = header + buffer[1] + 2 + (13 if second and buffer[2] & 1 else 0)
        if len(buffer) < total:
            return
        raw = bytes(buffer[:total])
        del buffer[:total]
        yield int.from_bytes(raw[7:10], "little") if second else raw[5], raw[header:header + raw[1]].ljust(96, b"\0"), raw


class Ground:
    """The program that commands PX4, over its camera link. PX4 answers it even while time stands still."""

    def __init__(self, port):
        from pymavlink import mavutil

        self.mavlink = mavutil.mavlink
        self.link = mavutil.mavlink_connection(f"udpin:{session.HOST}:{port}", source_system=245, source_component=190)
        self.system, self.armed, self.offboard, self.pings, self.sequence, self.beat = None, False, False, set(), 0, 0
        self.texts = []

    def poll(self):
        while message := self.link.recv_msg():
            kind = message.get_type()
            if kind == "HEARTBEAT" and message.autopilot == self.mavlink.MAV_AUTOPILOT_PX4:
                self.system = message.get_srcSystem(), message.get_srcComponent()
                self.armed = bool(message.base_mode & self.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
                self.offboard = message.custom_mode >> 16 & 0xFF == 6
            elif kind == "PING" and message.target_system == 245:
                self.pings.add(message.seq)
            elif kind == "STATUSTEXT":
                self.texts.append(message.text)
        if self.system and time.monotonic() - self.beat > 0.5:
            self.link.mav.heartbeat_send(self.mavlink.MAV_TYPE_GCS, self.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
            self.beat = time.monotonic()

    def until(self, condition, what, timeout_s=20):
        end = time.monotonic() + timeout_s
        while not condition():
            if time.monotonic() > end:
                raise TimeoutError(f"PX4 did not {what}. It said: {self.texts[-8:]}")
            self.poll()
            time.sleep(0.0002)

    def velocity(self, north, east, down):
        """Command a velocity and wait until PX4 has it. PX4 reads the ping behind it in the same order."""
        mask = 0b100111000111       # use the velocity and yaw only
        self.link.mav.set_position_target_local_ned_send(0, *self.system, self.mavlink.MAV_FRAME_LOCAL_NED, mask, 0, 0, 0,
                                                         north, east, down, 0, 0, 0, EAST, 0)
        self.sequence += 1
        self.link.mav.ping_send(0, self.sequence, 0, 0)
        self.until(lambda: self.sequence in self.pings, "answer a ping")

    def command(self, number, first, second=0):
        self.link.mav.command_long_send(*self.system, number, 0, first, second, 0, 0, 0, 0, 0)


class HeldFlight:
    """One session whose PX4 goes through the relay."""

    def __init__(self, simulator, relay, ground, client):
        self.simulator, self.relay, self.ground, self.client = simulator, relay, ground, client

    def state(self):
        truth = self.client.simGetGroundTruthKinematics(vehicle_name=aircraft.DEFAULT)
        turn = truth.orientation
        return dict(position=np.array(observer.vector(truth.position)), velocity=np.array(observer.vector(truth.linear_velocity)),
                    turn=np.array([turn.w_val, turn.x_val, turn.y_val, turn.z_val]))

    def fly(self, profile, steps):
        """Command each step and yield its number, its command, when it was given, and the new time and state."""
        for index in range(steps):
            command = next(velocity for start, *velocity in reversed(profile) if index >= start)
            given = self.relay.clock_us
            self.ground.velocity(*command)
            if index == OFFBOARD_AT:
                self.ground.command(self.ground.mavlink.MAV_CMD_DO_SET_MODE, 1, 6)
            if index == ARM_AT:
                self.ground.command(self.ground.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            if index in (OFFBOARD_AT, ARM_AT):
                time.sleep(0.05)        # these commands have no ping behind them
            now = self.relay.step(STEP_TICKS)
            self.ground.poll()
            state = self.state()
            state["armed"] = self.ground.armed and self.ground.offboard
            yield index, command, given, now, state


@contextmanager
def held_flight(root, out, result):
    """A session at rest with time held. Fills in what the relay saw and whether everything was closed."""
    from cosysairsim import MultirotorClient

    out.mkdir(parents=True)
    with session.reserve(root, out.name) as lease:
        simulator, relay, ground = session.Simulator(root), None, None
        try:
            relay = Relay(lease.ports["simulator"][1])
            with socket.create_server((session.HOST, 0)) as spare:
                port = spare.getsockname()[1]
            lease = replace(lease, ports=lease.ports | {"simulator": ("tcp", port)})
            ground = Ground(lease.ports["camera"][1])
            simulator.start(lease, tick_ns=session.TICK_NS)
            relay.connect(port, 900)
            end = time.monotonic() + 900
            while not simulator.ready():
                ground.poll()
                if relay.error or time.monotonic() > end:
                    raise RuntimeError(f"not ready: {relay.error or simulator.waiting}")
            simulator.observer.stop(30)
            ground.until(lambda: ground.system, "send a heartbeat")
            client = MultirotorClient(ip=lease.host, port=lease.api_port, timeout_value=60)
            relay.hold()
            before = Counter(relay.faults)      # the first ticks come before both programs have agreed on lockstep
            yield HeldFlight(simulator, relay, ground, client)
            result.update(relay_faults={name: relay.faults[name] - before[name] for name in FAULTS},
                          tick_ns=session.TICK_NS, vehicle=aircraft.DEFAULT)
            result["relay_clean"] = not any(result["relay_faults"].values()) and relay.error is None
            result["lockstep"] = result["relay_clean"]
        finally:
            for link in filter(None, (relay, ground and ground.link)):
                link.close()
            result["cleanup"] = simulator.stop(timeout_s=30)
            for log in lease.work_dir.rglob("*.log"):
                (out / log.name).write_bytes(log.read_bytes())
            (out / "result.json").write_text(json.dumps(result, indent=1, default=float) + "\n", encoding="utf-8")


class Metered(session.Simulator):
    """The usual simulator with a relay before PX4, which notes the motor commands and never holds time."""

    def start(self, lease, *, tick_ns):
        self.relay = Relay(lease.ports["simulator"][1])
        with socket.create_server((session.HOST, 0)) as spare:
            port = spare.getsockname()[1]
        super().start(replace(lease, ports=lease.ports | {"simulator": ("tcp", port)}), tick_ns=tick_ns)
        self.relay.connect(port, 900)

    def stop(self, *, timeout_s):
        self.relay.close()
        return super().stop(timeout_s=timeout_s)


def run_sample_hover(root, out, name):
    """Fly the example pilot with one aircraft. Adds the throttle and attitude in the hover to the flight's result."""
    simulator = Metered(root, craft=aircraft.named(name))
    flight.fly(root, "examples/flight.py", out, runtime=simulator, aircraft=name)
    folder = root / out
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    begin, end = (next(e["sim_ns"] for e in events if e.get("command") == command and e["phase"] == phase)
                  for command, phase in (("hoverAsync", "result"), ("landAsync", "request")))
    turns = np.array([e["orientation_wxyz"] for e in events if e.get("kind") == "state" and begin <= e["sim_ns"] <= end])
    w, x, y, z = turns.T
    heading = np.unwrap(np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))
    motors = [motor for at, motor in simulator.relay.motors if begin <= at * 1000 <= end]
    result.update(hover_throttle=float(np.mean(motors)), motor_commands=len(motors),
                  largest_tilt_deg=float(np.degrees(np.arccos(np.clip(1 - 2 * (x * x + y * y), -1, 1)).max())),
                  largest_turn_deg=float(np.degrees(np.abs(heading - heading[0]).max())))
    (folder / "hover.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def run_position_check(root, out, name, notes):
    """Weave with one aircraft and compare the position the pilot was told with the true one.

    The two start from different points, so only their movements are compared. The age is the delay of the true path
    that fits best. Whatever that delay cannot explain is the error.
    """
    code = flight.fly(root, "tests/position_pilot.py", out, aircraft=name)
    result = json.loads((root / out / "result.json").read_text(encoding="utf-8"))
    read = json.loads(notes.read_text(encoding="utf-8"))
    times, after = (np.array([note[key] for note in read]) / 1e9 for key in ("sim_ns", "after_ns"))
    told, true = (np.array([note[key] for note in read]) for key in ("told_ned_m", "true_ned_m"))
    moving, best = times > times[0] + 1, (math.inf,)
    for age in np.arange(0, 0.8, 0.001):
        path = np.stack([np.interp(times[moving] - age, (times + after) / 2, axis) for axis in true.T], axis=1)
        gap = told[moving] - path
        best = min(best, (float(np.sqrt(np.mean((gap - gap.mean(axis=0)) ** 2))), float(age)))
    renewed = np.diff(times[1:][(told[1:] != told[:-1]).any(axis=1)])
    result.update(code=code, readings=len(read), estimate_error_m=best[0], estimate_age_s=best[1],
                  renewed_every_s=float(np.median(renewed)), renewed_95_percent_within_s=float(np.percentile(renewed, 95)),
                  longest_without_renewal_s=float(renewed.max()))
    (root / out / "position.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def follow(times, observed, given, commands, delays, lags):
    """How far the vehicle was from the best delayed and smoothed copy of its commands: (rms, delay, lag, differences)."""
    best = (math.inf,)
    steps = np.diff(times)
    for delay in delays:
        wanted = commands[np.clip(np.searchsorted(given, times - delay, side="right") - 1, 0, len(given) - 1)]
        for lag in lags:
            expected, error = observed[0], []
            for keep, target, seen in zip(np.exp(-steps / lag), wanted[1:], observed[1:]):
                expected = target + (expected - target) * keep
                error.append(expected - seen)
            rms = float(np.sqrt(np.mean(np.square(error))))
            if rms < best[0]:
                best = rms, float(delay), float(lag), np.ravel(error).tolist()
    return best


def run_x650_response(root, out):
    """Hover, then step the velocity north and up. Measures the motors in hover and how closely the vehicle follows."""
    result, rows = {}, []
    with held_flight(root, out, result) as flight:
        for index, command, given, now, state in flight.fly(RESPONSE, 900):
            rows.append(dict(state, command=command, given=given, now=now))
        motors = flight.relay.motors
    armed = next((i for i, row in enumerate(rows) if row["armed"]), len(rows))
    steady, fitted = ([rows[i] for i in period] for period in (STEADY, FITTED))
    heights = [row["position"][2] for row in steady]
    result.update(armed_throughout=armed <= ARM_AT + 30 and all(row["armed"] for row in rows[armed:]),
                  hover_motor_command=float(np.mean([m for at, m in motors if steady[0]["now"] <= at <= steady[-1]["now"]])),
                  hover_height_spread_m=float(max(heights) - min(heights)))
    times, given = (np.array([row[name] for row in fitted]) / 1e6 for name in ("now", "given"))
    observed, commands = (np.array([row[name] for row in fitted], float) for name in ("velocity", "command"))
    for axis, columns, delays, lags in (("horizontal", [0, 1], np.arange(0, 0.501, 0.02), np.arange(0.06, 1.001, 0.02)),
                                        ("vertical", [2], np.arange(0, 0.201, 0.01), np.arange(0.01, 0.201, 0.01))):
        rms, delay, lag, residuals = follow(times, observed[:, columns], given, commands[:, columns], delays, lags)
        result.update({f"{axis}_velocity_error_m_s": rms, f"{axis}_delay_s": delay, f"{axis}_lag_s": lag,
                       f"{axis}_velocity_residuals_m_s": residuals})
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


HALF_VIEW = dict(d455=math.radians(87) / 2, d455_color=math.radians(90) / 2)
NEAREST_M, FARTHEST_M = 0.52, 8      # what the D455 can measure
PAD_M = 2.5                          # everything farther from the start than this stands on flat ground
SETTLE_S = 0.25
SETTLED_FRAMES = 8
PENDING = ("nanite_pages", "level_pieces", "levels", "packages", "shaders")     # what AirSim reports with each picture


def compose(a, b):
    """The turn b followed by the turn a, as w, x, y, z."""
    return np.array([a[0] * b[0] - a[1:] @ b[1:], *(a[0] * b[1:] + b[0] * a[1:] + np.cross(a[1:], b[1:]))])


def inverse(turn):
    return turn * [1, -1, -1, -1]


def rotate(turn, vector):
    return compose(compose(turn, np.array([0, *vector])), inverse(turn))[1:]


class Cameras:
    """Pictures from both lenses, each with the place it was drawn from."""

    def __init__(self, flight):
        from cosysairsim import ImageRequest, ImageType

        self.client = flight.client
        self.requests = [ImageRequest("d455", ImageType.DepthPlanar, True, False), ImageRequest("d455_color", ImageType.Scene, False, False),
                         ImageRequest("d455_color", ImageType.DepthPlanar, True, False)]
        state, pictures = flight.state(), self.take()
        self.start = state["position"]
        # Where each lens sits on the vehicle.
        self.mounts = {name: (rotate(inverse(state["turn"]), picture["position"] - state["position"]),
                              compose(inverse(state["turn"]), picture["turn"])) for name, picture in pictures.items()}
        self.ground = {name: self.floor(name, pictures[name], state) for name in pictures}

    def take(self):
        depth, color, through = self.client.simGetImages(self.requests, vehicle_name=aircraft.DEFAULT)
        pictures = {}
        for name, image, measured in (("d455", depth, depth), ("d455_color", color, through)):
            place, turn = image.camera_position, image.camera_orientation
            loading = {part: int(count) for part, count in (item.split("=") for item in image.message.split()[1:])}
            pictures[name] = dict(time_stamp=image.time_stamp, loading=loading, valid=observer.valid_frame(name, image),
                                  position=np.array(observer.vector(place)),
                                  turn=np.array([turn.w_val, turn.x_val, turn.y_val, turn.z_val]),
                                  depth=np.array(measured.image_data_float, np.float32).reshape(measured.height, measured.width))
        return pictures

    def lens(self, name, state):
        offset, turn = self.mounts[name]
        return state["position"] + rotate(state["turn"], offset), compose(state["turn"], turn)

    def held(self, name, picture, state):
        """Whether a picture was drawn from where the held vehicle has this lens."""
        position, turn = self.lens(name, state)
        between = compose(inverse(turn), picture["turn"])
        # AirSim sends positions as 32-bit numbers, so allow a few of their steps.
        close = 2e-6 + 4 * float(np.spacing(np.float32(np.abs(position).max())))
        return bool(np.linalg.norm(picture["position"] - position) <= close
                    and 2 * math.atan2(np.linalg.norm(between[1:]), abs(between[0])) <= 1e-5)

    def capture(self, state):
        """Pictures drawn from the held moment, once Unreal has nothing left to load for it.

        The first may still be from a frame earlier. Unreal also takes a few frames to draw what the move uncovered.
        """
        since, end = None, time.monotonic() + 60
        while time.monotonic() < end:
            pictures = self.take()
            if all(self.held(name, picture, state) for name, picture in pictures.items()):
                loading = pictures["d455"]["loading"]
                since = loading["frame"] if since is None else since
                if loading["frame"] - since >= SETTLED_FRAMES and not any(loading[name] for name in PENDING):
                    break
        return pictures

    def floor(self, name, picture, state):
        """How far down the flat ground lies, from the picture's pixels and the place the held state gives the lens."""
        position, turn = self.lens(name, state)
        depth = picture["depth"]
        height, width = depth.shape
        focal = width / 2 / math.tan(HALF_VIEW[name])
        right, below = np.meshgrid((np.arange(width) + 0.5 - width / 2) / focal, (np.arange(height) + 0.5 - height / 2) / focal)
        north, east, down = (np.stack([np.ones_like(right), right, below], axis=-1) @ np.array([rotate(turn, axis) for axis in np.eye(3)])
                             * depth[..., None] + position).transpose(2, 0, 1)
        seen = (depth >= NEAREST_M) & (depth < FARTHEST_M) & (np.hypot(north - self.start[0], east - self.start[1]) > PAD_M)
        middle = getattr(self, "ground", {}).get(name)
        middle = np.median(down[seen]) if middle is None else middle
        return float(np.median(down[seen & (np.abs(down - middle) < 0.05)]))


def differing(a, b):
    """How many pixels differ in depth, leaving out the vehicle's own turning rotors."""
    return int(np.count_nonzero((a["depth"] != b["depth"]) & (a["depth"] >= NEAREST_M) & (b["depth"] >= NEAREST_M)))


def run_camera_check(root, out):
    """Compare a picture taken at once in every second held step with two taken after the scene has settled."""
    result = dict(captures=[], stale_not_flagged=0, settled_depth_pixels_differing=0)
    motion = []
    with held_flight(root, out, result) as flight:
        cameras = Cameras(flight)
        for index, *_, state in flight.fly(CAMERA, 560):
            if index % 2:
                continue
            first = cameras.capture(state)
            time.sleep(SETTLE_S)
            second, third = cameras.take(), cameras.take()
            pair = {}
            for name, picture in first.items():
                held = cameras.held(name, picture, state)
                changed = differing(picture, second[name])
                result["stale_not_flagged"] += bool(changed and held)
                result["settled_depth_pixels_differing"] += differing(second[name], third[name])
                pair[name] = dict(time_stamp=picture["time_stamp"], valid=picture["valid"], held_pose=held, changed_pixels=changed,
                                  floor_error_m=cameras.floor(name, picture, state) - cameras.ground[name])
            result["captures"].append(pair)
            motion.append((cameras.start[2] - state["position"][2], state["velocity"][2]))
        result["pictures"] = len(result["captures"])
        # A late picture puts the ground off by the sinking speed times the delay. A wrong depth scale does so by height.
        height, sinking = np.array(motion).T
        design = np.stack([np.ones(len(motion)), height, sinking], axis=1)
        result["floor_lag_ms"] = {name: float(np.linalg.lstsq(design, np.array([pair[name]["floor_error_m"] for pair in result["captures"]]),
                                                              rcond=None)[0][2] * 1000) for name in cameras.mounts}
    result["passed"] = result["relay_clean"] and result["cleanup"] and not result["stale_not_flagged"] \
        and not result["settled_depth_pixels_differing"]
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result
