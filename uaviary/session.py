"""One private simulator session: its ports and files, its programs, and the checks before a pilot may start."""

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import queue
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

from . import aircraft, observer, prereqs, receipt

HOST = "127.0.0.1"
TICK_NS = 3_000_000
REST_NS = 1_000_000_000
REST_M = 0.02
# Every port moves up by the session's number, 0 to 9. PX4's start-up script uses the same bases.
# AirSim commands PX4 over "control", PX4's offboard link. PX4 limits its camera link to 4,000 bytes a second, too few to
# send a pilot more than four positions a second.
PORTS = {
    "api": ("tcp", 41451), "simulator": ("tcp", 4560), "control": ("udp", 14540), "control-px4": ("udp", 14580),
    "camera": ("udp", 14030), "camera-px4": ("udp", 14280), "gimbal": ("udp", 13280), "gimbal-px4": ("udp", 13030),
    "ground-station": ("udp", 18570),
}
SESSIONS = 10
COURSE = "course.json"      # in the working folder when there is one
WINDOWS = sys.platform == "win32"
CAN_ARM = "Ready for takeoff!"      # PX4 prints this once its own checks allow arming


@dataclass(frozen=True)
class Lease:
    host: str
    number: int
    run_id: str
    ports: dict = field(repr=False)
    work_dir: Path
    lock_path: Path

    @property
    def api_port(self):
        return self.ports["api"][1]


def lock(file):
    """Take the operating system's lock on an open file. It goes away by itself if this program dies."""
    try:
        if WINDOWS:
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def port_free(kind, port):
    """Whether a program can open a port. Another can hold it on loopback alone or on every address, so try both.

    Linux also keeps a port for up to a minute after its last connection. AirSim cannot open it then, so it is not free.
    """
    for address in (HOST, ""):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if kind == "udp" else socket.SOCK_STREAM) as test:
            if WINDOWS:
                test.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                test.bind((address, port))
            except OSError:
                return False
    return True


def released(kind, port):
    """Whether no program uses a port any more, even if Linux still keeps it."""
    if port_free(kind, port):
        return True
    if kind == "udp" or WINDOWS:
        return False
    with socket.socket() as test:
        test.settimeout(1)
        return test.connect_ex((HOST, port)) != 0


@contextmanager
def reserve(root, run_id):
    """A free session number with its ports and an empty working folder. Everything is given back at the end."""
    base = Path(tempfile.gettempdir()).resolve()        # PX4 cannot use long paths, so not in the checkout.
    for number in range(SESSIONS):
        lock_path = base / f"uaviary-{number}.lock"
        try:
            file = open(lock_path, "a+b")
        except OSError:
            continue
        if not lock(file):
            file.close()
            continue
        ports = {name: (kind, start + number) for name, (kind, start) in PORTS.items()}
        if all(port_free(*port) for port in ports.values()):
            break
        file.close()
        lock_path.unlink(missing_ok=True)
    else:
        raise RuntimeError(f"All {SESSIONS} simulator sessions are in use. Close one and try again.")
    work = base / f"uaviary-{number}"
    try:
        if work.exists():       # left by a session that was cut off
            shutil.rmtree(work)
        work.mkdir()
        (work / "run.txt").write_text(f"{run_id}\n{Path(root).resolve()}\n", encoding="utf-8")
        yield Lease(HOST, number, run_id, ports, work, lock_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if WINDOWS:
            file.close()
            lock_path.unlink(missing_ok=True)
        else:
            lock_path.unlink(missing_ok=True)
            file.close()


def stop_owned(processes, timeout_s):
    """End programs this session started, and what they started. Returns whether all of them are gone."""
    end = time.monotonic() + timeout_s
    running = [process for process in processes if process.poll() is None]
    for force in (False, True):
        for process in running:
            if getattr(process, "owns_group", False):
                try:
                    os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
                except ProcessLookupError:
                    pass
            elif force:
                process.kill()
            else:
                process.terminate()
        limit = end if force else time.monotonic() + (end - time.monotonic()) / 2
        for process in running:
            try:
                process.wait(max(0.1, limit - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass
        running = [process for process in running if process.poll() is None]
    return not running


class Job:
    """On Windows, ends everything started inside it when closed, including PX4 if Unreal has crashed."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Limits(ctypes.Structure):     # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
                        ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("classes", wintypes.DWORD * 2),
                        ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]

        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.api.CreateJobObjectW(None, None)
        limits = Limits(flags=0x2000)       # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.handle or not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise ctypes.WinError(ctypes.get_last_error())

    def add(self, process):
        import ctypes

        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        self.api.CloseHandle(self.handle)


def settings(sample, lease, controller, craft):
    """AirSim's settings for one session, from the same files the Unreal plugin uses."""
    source = sample / ("range/Plugins/Uaviary/Resources" if WINDOWS else "simulator") / "x650.json"
    chosen = json.loads(source.read_text(encoding="utf-8"))
    craft.fit(chosen)
    chosen["ApiServerPort"] = lease.api_port
    chosen["Session"] = lease.run_id        # AirSim keeps this without using it
    vehicle = chosen["Vehicles"][craft.name]
    vehicle.update(TcpPort=lease.ports["simulator"][1], ControlPortLocal=lease.ports["control"][1],
                   ControlPortRemote=lease.ports["control-px4"][1])
    vehicle["Px4"].update(Launch=WINDOWS, Instance=lease.number, BundleDir=controller.as_posix(),
                          WorkDir=(lease.work_dir / "px4").as_posix())
    if not WINDOWS:
        vehicle["Cameras"] = {}
    return chosen


def ready(*, responsive, vehicles, home, events, rendered, vehicle=aircraft.DEFAULT):
    """Whether the vehicle has rested for one simulated second and every camera works."""
    if not responsive or vehicle not in vehicles or len(home) != 3 or not all(map(math.isfinite, home)):
        return False
    states = [event for event in events if event["kind"] == "state"]
    if len(states) < 2 or states[-1]["sim_ns"] - states[0]["sim_ns"] < REST_NS:
        return False
    if any(b["sim_ns"] <= a["sim_ns"] for a, b in zip(states, states[1:])) or not all(resting(states[0], s) for s in states):
        return False
    for camera in observer.CAMERAS if rendered else ():
        stamps = [event["time_stamp"] for event in events if event["kind"] == "frame" and event["camera"] == camera and event["valid"]]
        if len(stamps) < 2 or any(b <= a for a, b in zip(stamps, stamps[1:])):
            return False
    return True


def resting(first, state):
    return state["landed_state"] == "Landed" and observer.distance(first, state) <= REST_M


class Simulator:
    """The real programs behind a flight: Unreal with its own PX4 on Windows, or both programs separately on Linux."""

    platform = "windows-x64" if WINDOWS else "linux-x86_64"
    monotonic = staticmethod(time.monotonic)
    verify = staticmethod(receipt.verify)

    def __init__(self, root, extra=(), craft=aircraft.AIRCRAFT[aircraft.DEFAULT]):
        self.craft = craft
        self.sample = Path(root) / "out/sample"
        self.extra = list(extra)        # more options for Unreal
        self.processes, self.logs, self.window = [], [], []
        self.job = self.observer = self.pilot = self.pilot_done_ns = self.problem = None
        self.lines = queue.SimpleQueue()
        self.waiting = "the simulator has not answered yet"

    def launch(self, command, log, **options):
        output = open(log, "wb")
        self.logs.append(output)
        if WINDOWS:
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        process = subprocess.Popen([str(part) for part in command], stdout=output, stderr=subprocess.STDOUT,
                                   start_new_session=not WINDOWS, **options)
        process.owns_group = not WINDOWS
        self.processes.append(process)
        if self.job:
            self.job.add(process)
        return process

    def start(self, lease, *, tick_ns):
        self.lease, work = lease, lease.work_dir
        if tick_ns != TICK_NS:
            raise ValueError(f"AirSim steps {TICK_NS} ns at a time, not {tick_ns}")
        course = work / COURSE
        chosen = settings(self.sample, lease, self.sample / "controller", self.craft)
        vehicle = chosen["Vehicles"][self.craft.name]
        if course.exists():
            vehicle["Yaw"] = 0.0       # courses lead north
        file = work / "settings.json"
        file.write_text(json.dumps(chosen, indent=1), encoding="utf-8")
        if WINDOWS:
            self.job = Job()
            unreal = prereqs.unreal()
            if not unreal:
                raise RuntimeError("Unreal Engine was not found. Run: moon run uaviary:prereqs")
            self.launch([Path(unreal[0], "Engine/Binaries/Win64/UnrealEditor.exe"), self.sample / "range/Range.uproject",
                         "-game", f"-settings={file}", f"-UserDir={work / 'unreal'}", f"-abslog={work / 'simulator.log'}",
                         "-RenderOffscreen", "-ResX=640", "-ResY=360", "-windowed", "-unattended", "-nosplash", "-NoSound",
                         "-NoLiveCoding", "-NoTraceServer", "-NoMessaging",
                         "-Multiprocess",       # otherwise Unreal's build tool writes into the finished project
                         *([f"-UaviaryCourse={course}"] if course.exists() else []), *self.extra],
                        work / "console.log", stdin=subprocess.DEVNULL)
            return
        self.launch([self.sample / "simulator/uaviary-headless", file], work / "simulator.log", stdin=subprocess.PIPE)
        controller, folder = self.sample / "controller", work / "px4"
        folder.mkdir()
        env = {name: os.environ[name] for name in ("HOME", "USER", "LANG") if name in os.environ}
        env |= dict(PATH=f"{controller / 'bin'}:/usr/bin:/bin", PX4_SIM_MODEL="x650", PX4_SYS_AUTOSTART="4990")
        # AirSim passes these on where it starts PX4 itself.
        env |= {f"PX4_PARAM_{name}": str(value) for name, value in vehicle["Px4"].get("BootParameters", {}).items()}
        self.launch([controller / "bin/px4", "-d", "-i", lease.number, "-s", "etc/init.d-posix/rcS", "-w", folder,
                     controller / "rootfs/etc"], work / "px4.log", cwd=folder, env=env, stdin=subprocess.DEVNULL)

    def check_running(self):
        for process in self.processes:
            if process.poll() is not None:
                raise RuntimeError(f"{Path(process.args[0]).name} stopped with code {process.returncode}")

    def can_arm(self):
        """Whether PX4 would accept a pilot's request to arm. It needs a position first, a few simulated seconds after its start."""
        log = self.lease.work_dir / ("px4/px4.log" if WINDOWS else "px4.log")
        return log.exists() and CAN_ARM in log.read_text(encoding="utf-8", errors="replace")

    def ready(self):
        """The observations at rest once the simulator is ready for a pilot, or None for not yet."""
        self.check_running()
        time.sleep(0.25)
        if not self.observer:
            try:
                socket.create_connection((HOST, self.lease.api_port), 1).close()
                self.observer = observer.Observer(HOST, self.lease.api_port, WINDOWS, self.lease.run_id, self.craft.name)
            except observer.OtherSession:
                raise
            except Exception as error:      # still starting
                self.waiting = f"{type(error).__name__}: {error}"
                return None
        for event in self.observer.read():
            if event["kind"] == "frame" and event["valid"]:         # the first picture after launch is empty
                self.window.append(event)
            if event["kind"] != "state":
                continue
            first = next((e for e in self.window if e["kind"] == "state"), None)
            if first is None or not resting(first, event):
                self.window = []            # still settling
            if event["landed_state"] == "Landed":
                self.window.append(event)
        if ready(responsive=True, vehicles=self.observer.vehicles, home=self.observer.home, events=self.window, rendered=WINDOWS,
                 vehicle=self.craft.name):
            if self.can_arm():
                return self.window
            self.waiting = "the flight controller does not allow arming yet"
            return None
        states = [event for event in self.window if event["kind"] == "state"]
        if not all(map(math.isfinite, self.observer.home)):
            self.waiting = "the flight controller has not connected, or has no position yet. See simulator.log"
        elif not states or states[-1]["sim_ns"] - states[0]["sim_ns"] < REST_NS:
            self.waiting = "the vehicle has not come to rest"
        else:
            self.waiting = "a camera has not sent two good pictures"
        return None

    def launch_pilot(self, argv):
        env = {name: value for name, value in os.environ.items() if not name.startswith("PYTHON")} | {"PYTHONUTF8": "1"}
        self.pilot = subprocess.Popen([str(part) for part in argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, env=env,
                                      text=True, encoding="utf-8", errors="replace", start_new_session=not WINDOWS)
        self.pilot.owns_group = not WINDOWS
        if self.job:
            self.job.add(self.pilot)

        def listen():
            for line in self.pilot.stdout:
                self.lines.put(line)
        self.listener = threading.Thread(target=listen, daemon=True)
        self.listener.start()

    def poll(self):
        """What the observer and pilot have reported, and the pilot's exit code once the flight is over."""
        from .flight import parse_command

        if self.problem:
            raise self.problem
        self.check_running()
        time.sleep(0.02)
        code = self.pilot.poll()
        if code is not None:
            self.listener.join(5)
        messages = self.observer.read()
        while not (self.lines.empty() or self.problem):
            try:
                messages.append(dict(parse_command(self.lines.get()), source="pilot"))
            except ValueError as error:
                self.problem = error        # for the next call, so that what came before is kept
        if code is None or self.problem:
            return messages, None
        # Keep watching for a moment, so that the landing is seen even if the pilot leaves at once.
        self.pilot_done_ns = self.pilot_done_ns or self.observer.sim_ns
        return messages, code if self.observer.sim_ns - self.pilot_done_ns >= REST_NS else None

    def stop(self, *, timeout_s):
        end = time.monotonic() + timeout_s
        if self.observer:
            self.observer.stopping.set()
        stopped = stop_owned([process for process in (self.pilot, *reversed(self.processes)) if process], timeout_s / 2)
        if self.job:
            self.job.close()
        if self.observer:
            self.observer.stop(2)
        for log in self.logs:
            log.close()
        lease = getattr(self, "lease", None)
        # Ports are the proof that nothing is left, including programs that these ones started.
        while lease and not (free := all(released(*port) for port in lease.ports.values())) and time.monotonic() < end:
            time.sleep(0.2)
        return stopped and (not lease or free)
