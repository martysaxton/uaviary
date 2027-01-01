"""Checkouts share finished flight controllers through a store, and never use one that is partial, damaged or stale.

Every request runs the project's real tasks and code through moon in a small checkout. Only the slow or installed parts
are replaced: PX4's compiler, AirSim, Unreal and the search for tools. The compiler still runs as a program of its own
and writes down each run, so a receipt's count can be compared with what really happened.

One request takes seconds, so a few tests run at a time. Each has its own checkouts, store and home folder.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

import pytest

from build_fixtures import commit, git, put, sources


PROJECT = Path(__file__).resolve().parents[1]
PROGRAM = "bin/px4.exe" if os.name == "nt" else "bin/px4"
STARTUP = "rootfs/etc/init.d-posix/rcS"
COMPILED = 2            # compiler runs in one build
LIMIT = 90              # seconds for one request, including any wait for another one's lock
AT_ONCE = 4

PREREQS = """
MOON, UNREAL = "2.6.10", "5.9"

def locate(name):
    return name, MOON
"""

COMPILER = """
import os, pathlib, sys, uuid

for log in (os.environ["UAVIARY_COMPILES"], os.path.join(os.environ["TEST_REQUEST"], "compiles.txt")):
    with open(log, "a") as file:
        file.write("compiled\\n")
source, target = map(pathlib.Path, sys.argv[1:])
target.write_bytes(source.read_bytes() + uuid.uuid4().bytes)       # No two builds are equal, so a copy shows where it came from.
"""

# Becomes the checkout's uaviary/__init__.py, which Python runs before any step. TEST_FAULT names what goes wrong and when.
# Python reports each file operation to an audit hook before doing it. That finds the moment without knowing the code.
STAND_INS = r'''
import errno, json, os, pathlib, re, subprocess, sys, threading, time

STEP, REQUEST = os.environ["MOON_TASK_ID"], pathlib.Path(os.environ["TEST_REQUEST"])
FAULT = os.environ["TEST_FAULT"] if STEP.startswith("px4-") else ""
STORE = os.path.normcase(os.path.abspath(os.environ["TEST_STORE"]))
OUT = os.path.normcase(os.path.abspath("out"))
WRITES = {"os.mkdir": [0], "os.rename": [0, 1], "os.remove": [0], "os.rmdir": [0], "os.link": [1], "os.symlink": [1],
          "os.chmod": [0], "os.utime": [0], "os.truncate": [0], "shutil.copyfile": [1], "_winapi.CopyFile2": [1]}
READS = {"open", "os.scandir", "os.listdir"}
inner, copied, compiling = threading.local(), set(), False
(REQUEST / f"{STEP}.step").touch()


def reach(moment):
    if FAULT not in (f"die {moment}", f"wait {moment}"):
        return
    (REQUEST / "reached").touch()
    if FAULT.startswith("die"):
        os._exit(9)
    limit = time.monotonic() + 100
    while not (REQUEST / "continue").exists():
        if time.monotonic() > limit:
            os._exit(9)
        time.sleep(0.02)


def below(folder, path):
    """The parts of a path below a folder, or None when it is elsewhere."""
    if not isinstance(path, (str, os.PathLike)):
        return None
    path = os.path.normcase(os.path.abspath(str(path).removeprefix("\\\\?\\")))
    return pathlib.Path(path).relative_to(folder).parts if pathlib.Path(path).is_relative_to(folder) else None


def member(parts):
    return bool(parts) and not {"bin", "rootfs", "licenses"}.isdisjoint(part.lower() for part in parts[:-1])


def watch(event, args):
    if event not in WRITES and event not in READS or getattr(inner, "busy", False):
        return
    inner.busy = True
    try:
        if event == "open":
            writes = args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
            paths = [args[0]]
        else:
            writes, paths = event in WRITES, [args[place] for place in WRITES.get(event, [0])]
        stored = [parts for parts in (below(STORE, path) for path in paths) if parts is not None]
        if stored and (FAULT == "no access" or FAULT == "no writing" and writes):
            raise PermissionError(errno.EACCES, "The store is not available", str(paths[0]))
        if not writes:
            return
        if any(map(member, stored)) and event != "os.rename":
            copied.add(stored[0])
            if len(copied) == 2:        # One file is there and the next is not.
                reach("copying")
        if event == "os.rename" and (parts := below(STORE, args[1])) and len(parts) == 2 and parts[0] == "v1" \
                and re.fullmatch("[0-9a-f]{64}", parts[1]):
            (REQUEST / "rename.json").write_text(json.dumps([os.path.abspath(path) for path in args[:2]]))
            reach("publishing")
        if FAULT == "damage while copying" and not compiling and not (REQUEST / "reached").exists() \
                and any(member(below(OUT, path)) for path in paths):
            for file in pathlib.Path(os.environ["TEST_STORE"]).glob("v1/*/**/*"):
                if file.is_file() and not file.is_symlink():
                    file.chmod(0o755)
                    data = file.read_bytes()
                    file.write_bytes(bytes([data[0] ^ 1]) + data[1:])
            (REQUEST / "reached").touch()
    finally:
        inner.busy = False


def compile(work, *_, **__):
    global compiling
    compiling = True
    build, staged, log = work / "source/build", work / "staged", work / "compiles.txt"
    (REQUEST / "clean").write_text(str(not build.exists()))
    reach("compiling")
    build.mkdir(exist_ok=True)
    (build / "version.c").write_text("int version;\n")
    log.write_bytes(b"")
    for file in sorted((work / "source").rglob("*.c")):
        subprocess.run([sys.executable, os.environ["TEST_COMPILER"], str(file), str(build / f"{file.stem}.o")], check=True,
                       env=os.environ | {"UAVIARY_COMPILES": str(log)})
    controller.remove(staged)
    program = staged / "bin" / ("px4.exe" if os.name == "nt" else "px4")
    for file, data in {program: b"MZ" + b"".join(file.read_bytes() for file in sorted(build.glob("*.o"))),
                       staged / "rootfs/etc/init.d-posix/rcS": b"mavlink start -n lo\n",
                       staged / "LICENSES/README.txt": b"Licences of the test controller\n"}.items():
        file.parent.mkdir(parents=True)
        file.write_bytes(data)
    if os.name != "nt":
        program.chmod(0o755)
        (staged / "bin/px4-commander").symlink_to("px4")
    return staged, len(log.read_text().splitlines())


def tools(folder):
    pathlib.Path(folder).mkdir(parents=True, exist_ok=True)
    return dict(compiler="test compiler", moon="2.6.10")


def airsim(root, config):
    work = pathlib.Path(root).resolve() / "out/airsim"
    plugin = [f"{prepare.PLUGIN}/{name}" for name in ("AirSim.uplugin", "Source/a", "Config/a", "Content/a", "Resources/a")]
    for name in ("headless/uaviary-headless", *(f"source/{name}" for name in ("LICENSE", "THIRD_PARTY_LICENSES.md", *plugin))):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text("test simulator")
    found = inputs.inventory(pathlib.Path(root) / prepare.AIRSIM, inputs.GENERATED[prepare.AIRSIM])
    (work / f"{config}.json").write_text(json.dumps(dict(digest=inputs.digest(found["files"]))))


def unreal_range(root, plugins, out):
    out.mkdir(parents=True)
    (out / "Range.uproject").write_text("{}")
    return out


if STEP != "prereqs":
    from . import controller, inputs, prepare

    controller.compile, controller.tools = compile, tools
    prepare.airsim, prepare.unreal_range, prepare.engine = airsim, unreal_range, lambda: (pathlib.Path("engine"), "5.9.0-1")
    sys.addaudithook(watch)
'''


def homes(folder):
    """Every setting that leads to the user's own folders. The user's real store must stay out of reach."""
    places = dict(HOME="", USERPROFILE="", LOCALAPPDATA="AppData/Local", APPDATA="AppData/Roaming", XDG_CACHE_HOME=".cache")
    for place in places.values():
        (folder / place).mkdir(parents=True, exist_ok=True)
    return {name: str(folder / place) for name, place in places.items()}


@dataclass(frozen=True)
class Setup:
    first: Path             # two checkouts of the same commit
    second: Path
    finished: Path          # the first one's out folder after an ordinary build
    key: str
    env: dict
    folder: Path

    @property
    def payload(self):
        return self.finished / "controller/development/payload"

    def seed(self, store):
        """Put a good controller in a store."""
        entry = store / "v1" / self.key
        shutil.copytree(self.payload, entry, symlinks=True)
        return entry

    def copy(self, folder):
        """Two checkouts without any build, and a home folder. moon's own records of earlier runs come along."""
        for name in ("first", "second"):
            shutil.copytree(getattr(self, name), folder / name, symlinks=True, ignore=shutil.ignore_patterns("out"))
        shutil.copytree(self.folder / "home", folder / "home")
        return replace(self, first=folder / "first", second=folder / "second", env=self.env | homes(folder / "home"), folder=folder)

    def restore(self):
        """Give the first checkout its finished build back."""
        shutil.copytree(self.finished, self.first / "out", symlinks=True)
        return self.first / "out/controller/development/payload"


@dataclass(frozen=True)
class Request:
    process: subprocess.Popen
    checkout: Path
    target: str
    folder: Path
    before: int             # when the receipt that was already there was written
    fault: str


@dataclass(frozen=True)
class Outcome:
    origin: str
    count: int
    reason: str
    manifest: str
    private: Path           # the copy that will fly
    output: str
    folder: Path

    @property
    def result(self):
        return self.origin, self.count


def receipt_of(checkout, target):
    return checkout / ("out/sample" if target == "sample" else "out/runtime/development") / "receipt.json"


def begin(setup, checkout, store, *, target="runtime-development", fault="", **settings):
    """Start a request. ``store`` is a folder, "off", or None to leave it unset."""
    folder = Path(tempfile.mkdtemp(prefix="request-", dir=setup.folder))
    env = setup.env | settings | dict(TEST_REQUEST=str(folder), TEST_FAULT=fault, TEST_STORE=str(store or folder / "none"))
    if store is not None:
        env["UAVIARY_CONTROLLER_STORE"] = str(store)
    path = receipt_of(checkout, target)
    before = path.stat().st_mtime_ns if path.is_file() else 0
    with (folder / "output.txt").open("wb") as output:
        process = subprocess.Popen(["moon", "run", f"uaviary:{target}"], cwd=checkout, env=env, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT)
    return Request(process, checkout, target, folder, before, fault)


def ended(request):
    """Wait for the end. Returns the exit status and everything that was printed."""
    status = request.process.wait(LIMIT)
    return status, (request.folder / "output.txt").read_text(encoding="utf-8", errors="replace")


def finish(setup, request):
    """Check what must hold for every successful request, however it got its controller."""
    from uaviary import manifest

    status, output = ended(request)
    assert status == 0, output
    ran = {path.stem for path in request.folder.glob("*.step")}
    assert ran == {"prereqs", "verify", "px4-development", "airsim-development", "runtime-development", request.target}
    path = receipt_of(request.checkout, request.target)
    assert path.stat().st_mtime_ns > request.before, "The receipt is an old one"
    record = json.loads(path.read_bytes())["controller"]
    private = path.parent / "controller"
    assert record["key"] == setup.key
    assert manifest.verify(private, setup.key) == record["manifest_sha256"]
    log = request.folder / "compiles.txt"
    assert record["compile_count"] == (len(log.read_text().splitlines()) if log.is_file() else 0)
    assert record["origin"] in ("built", "local", "shared") and record["reason"].strip()
    assert (record["origin"] == "built") == (record["compile_count"] > 0)
    line, = (line for line in output.splitlines() if "Flight controller: " in line)
    assert dict(built=f"built from source, {COMPILED} files compiled", local="reused from this checkout, nothing compiled",
                shared="copied from the store in ")[record["origin"]] in line
    return Outcome(record["origin"], record["compile_count"], record["reason"], record["manifest_sha256"], private, output,
                   request.folder)


def run(setup, checkout, store, **options):
    return finish(setup, begin(setup, checkout, store, **options))


def fail(setup, checkout, store, **options):
    status, output = ended(begin(setup, checkout, store, **options))
    assert status != 0, output
    assert not receipt_of(checkout, "runtime-development").exists()
    return output


def wait_until_reached(request):
    """Wait until a request has come to the moment that its fault names."""
    limit = time.monotonic() + LIMIT
    while not (request.folder / "reached").exists():
        assert request.process.poll() is None, f"It ended before this happened: {request.fault}\n{ended(request)[1]}"
        assert time.monotonic() < limit, f"This never happened: {request.fault}"
        time.sleep(0.02)


def files(folder):
    """{path: contents or link target} of everything in a folder."""
    return {path.relative_to(folder).as_posix(): os.readlink(path) if path.is_symlink() else path.read_bytes()
            for path in folder.rglob("*") if path.is_symlink() or not path.is_dir()}


def published(setup, store):
    """The store's controller, which must be complete, independent of any checkout and the only one offered."""
    from uaviary import manifest

    entry = store / "v1" / setup.key
    assert entry.is_dir(), "No controller was published"
    manifest.verify(entry, setup.key)
    assert files(entry).keys() == files(setup.payload).keys()
    assert not entry.is_symlink() and not entry.is_junction()
    for name in files(entry):
        assert (entry / name).lstat().st_nlink == 1, f"{name} is also a file somewhere else"
    assert [path.name for path in entry.parent.iterdir() if re.fullmatch("[0-9a-f]{64}", path.name)] == [setup.key]
    return entry


def flip(path):
    data = path.read_bytes()
    path.write_bytes(bytes([data[0] ^ 1]) + data[1:])


def damage(folder, fault):
    """Spoil a controller. Returns what a message about it should name."""
    from uaviary import manifest

    listing = folder / "manifest.json"
    match fault:
        case "missing startup file":
            (folder / STARTUP).unlink()
            return "rcS"
        case "extra file":
            put(folder, "bin/unlisted", "extra")
            return "unlisted"
        case "equal-size program":
            flip(folder / PROGRAM)
            return Path(PROGRAM).name
        case "no manifest":
            listing.unlink()
            return "manifest.json"
        case "cut-off manifest":
            listing.write_bytes(listing.read_bytes()[:-20])
            return "manifest.json"
        case "other inputs":
            listing.unlink()
            manifest.create(folder, "a" * 64)
            return "different"


@pytest.fixture(scope="module")
def checkouts(tmp_path_factory):
    folder = tmp_path_factory.mktemp("store")
    with pytest.MonkeyPatch.context() as patch:
        tree = sources(folder, patch)
        first, second = tree.root, folder / "second"
        for path in (*(PROJECT / "uaviary").glob("*.py"), *(PROJECT / "unreal/Uaviary/Resources").glob("*.json"),
                     PROJECT / "moon.yml", PROJECT / ".moon/workspace.yml", PROJECT / ".gitignore"):
            put(first, path.relative_to(PROJECT).as_posix(), path.read_bytes())
        put(first, "samples/samples.json", '{"schema": 1, "runs": []}')
        put(first, "LICENSE", "Test licence\n")
        put(first, "uaviary/__init__.py", STAND_INS)
        put(first, "uaviary/prereqs.py", PREREQS)
        put(first, "pyproject.toml", '[project]\nname="uaviary"\nversion="0.0.0"\nrequires-python="==3.12.*"\n')
        env = {name: value for name, value in os.environ.items() if not name.startswith(("MOON_", "UV_", "UAVIARY_", "PX4_", "CMAKE_"))
               and name not in {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"}}
        packages = {str(Path(module.__file__).parents[1]) for module in map(__import__, ("numpy", "yaml"))}
        env |= homes(folder / "home")
        env.update(MOON_OFFLINE="true", MOON_COLOR="0", MOON_VERSION_CHECK="false", UV_OFFLINE="1", UV_PYTHON=sys.executable,
                   UV_PYTHON_DOWNLOADS="never", UV_CACHE_DIR=str(folder / "uv"), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONPATH=os.pathsep.join(packages), TEST_COMPILER=str(put(folder, "compiler.py", COMPILER)),
                   PATH=os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]]))
        subprocess.run(["uv", "lock", "--offline"], cwd=first, env=env, check=True, capture_output=True, timeout=60)
        commit(first, "The project")
        git(folder, "clone", "--quiet", str(first), str(second))
        git(second, "submodule", "update", "--init", "--recursive")
        for checkout in (first, second):        # The second only so that it has run before, too.
            status, output = ended(begin(Setup(first, second, folder, "", env, folder), checkout, "off"))
            assert status == 0, output
        key = json.loads(receipt_of(first, "runtime-development").read_bytes())["controller"]["key"]
        shutil.copytree(first / "out", folder / "finished", symlinks=True)
        yield Setup(first, second, folder / "finished", key, env, folder)


@pytest.fixture(scope="module")
def results(request, checkouts, tmp_path_factory):
    """Start every selected test of this file. {(check, case): its future result}"""
    def start(check, case):
        folder = tmp_path_factory.mktemp("case")
        return check(checkouts.copy(folder), folder / "store", *case)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        wanted = [(item.function.check, tuple(item.callspec.params.values()) if hasattr(item, "callspec") else ())
                  for item in request.session.items if hasattr(getattr(item, "function", None), "check")]
        yield {key: pool.submit(start, *key) for key in wanted}
        pool.shutdown(cancel_futures=True)


def beside_others(*cases):
    """Make a test of a function that takes a setup, the place for a store and, if there are any, one of the cases."""
    def decorate(check):
        if cases:
            @pytest.mark.parametrize("case", cases)
            def test(results, case):
                results[check, (case,)].result()
        else:
            def test(results):
                results[check, ()].result()
        test.check, test.__name__ = check, check.__name__
        return test
    return decorate


@contextmanager
def held(setup, checkout, store, moment):
    """A request that stops at a moment until it is let go."""
    request = begin(setup, checkout, store, fault=f"wait {moment}")
    try:
        wait_until_reached(request)
        yield request
    finally:
        release(request)
        request.process.wait(LIMIT)


def release(request):
    (request.folder / "continue").touch()


@beside_others()
def test_a_build_is_published_then_reused_by_the_other_checkout_and_locally(setup, store):
    built = run(setup, setup.first, store)
    assert built.result == ("built", COMPILED)
    entry = published(setup, store)
    before = files(entry)
    assert before == files(built.private)
    shared = run(setup, setup.second, store)
    assert shared.result == ("shared", 0)
    assert shared.manifest == built.manifest and files(shared.private) == before
    local = run(setup, setup.second, store)
    assert local.result == ("local", 0) and local.manifest == built.manifest
    assert len({built.reason, shared.reason, local.reason}) == 3
    assert files(published(setup, store)) == before


@beside_others()
def test_the_sample_uses_the_shared_controller_too(setup, store):
    entry = setup.seed(store)
    outcome = run(setup, setup.second, store, target="sample")
    assert outcome.result == ("shared", 0)
    assert files(outcome.private) == files(entry)


@beside_others()
def test_the_sample_tells_how_its_own_request_got_the_controller(setup, store):
    assert run(setup, setup.first, store, target="sample").result == ("built", COMPILED)
    assert run(setup, setup.first, store, target="sample").result == ("local", 0)
    forced = run(setup, setup.first, store, target="sample", UAVIARY_REBUILD_CONTROLLER="1")
    assert forced.result == ("built", COMPILED) and "rebuild" in forced.reason


@beside_others()
def test_the_store_can_have_a_long_name_with_any_letters(setup, store):
    store = store.joinpath("Größe und 倉庫", *["long" * 15] * 4)
    built = run(setup, setup.first, store)
    assert built.result == ("built", COMPILED)
    entry = published(setup, store)
    shared = run(setup, setup.second, store)
    assert shared.result == ("shared", 0) and files(shared.private) == files(entry)


@beside_others("in the task", "removed by the task", "in the task and by the caller", "in a file of the task")
def test_settings_of_the_px4_task_alone_reach_the_assembly_or_are_explained(setup, store, where):
    task = {"in the task": "env:\n      CXXFLAGS: -DTASK=1\n      UAVIARY_CONTROLLER_SYMBOLS: keep",
            "removed by the task": "env:\n      CXXFLAGS: null",
            "in the task and by the caller": "env:\n      CXXFLAGS: -DTASK=1",
            "in a file of the task": "options:\n      envFile: px4.env"}[where]
    before = (setup.first / "moon.yml").read_text(encoding="utf-8")
    command = "command: uv run --locked python -m uaviary px4 development\n"
    assert command in before
    put(setup.first, "moon.yml", before.replace(command, f"{command}    {task}\n"))
    put(setup.first, "px4.env", "CXXFLAGS=-DFILE=1\n")
    caller = {} if where in ("in the task", "in a file of the task") else {"CXXFLAGS": "-DCALLER=1"}
    status, output = ended(begin(setup, setup.first, store, **caller))
    if where == "in a file of the task":
        assert status != 0 and "settings that the step px4-development has" in output
        return
    assert status == 0, output
    record = json.loads(receipt_of(setup.first, "runtime-development").read_bytes())["controller"]
    assert record["origin"] == "built" and record["key"] != setup.key


@beside_others("missing startup file", "extra file", "equal-size program", "no manifest", "cut-off manifest", "other inputs")
def test_a_damaged_shared_controller_is_refused_and_replaced(setup, store, fault):
    named = damage(setup.seed(store), fault)
    outcome = run(setup, setup.second, store)
    assert outcome.result == ("built", COMPILED)
    assert files(published(setup, store)) == files(outcome.private)
    assert named in outcome.reason + outcome.output


@beside_others("missing startup file", "extra file", "equal-size program", "cut-off manifest")
def test_a_damaged_local_controller_is_replaced_from_the_store(setup, store, fault):
    entry = setup.seed(store)
    damage(setup.restore(), fault)
    outcome = run(setup, setup.first, store)
    assert outcome.result == ("shared", 0)
    assert files(outcome.private) == files(entry)


@beside_others()
def test_a_damaged_local_controller_is_built_again_without_a_store(setup, store):
    damage(setup.restore(), "equal-size program")
    assert run(setup, setup.first, "off").result == ("built", COMPILED)


@beside_others()
def test_a_shared_controller_that_changes_while_it_is_copied_is_not_used(setup, store):
    setup.seed(store)
    # finish() checks that the private copy is intact.
    outcome = run(setup, setup.second, store, fault="damage while copying")
    assert (outcome.folder / "reached").exists(), "Nothing was copied from the store"
    if outcome.origin == "built":
        published(setup, store)


@beside_others()
def test_the_store_is_in_the_users_cache_unless_chosen(setup, store):
    assert run(setup, setup.first, None).result == ("built", COMPILED)
    entries = list(Path(setup.env["HOME"]).rglob(f"v1/{setup.key}"))
    assert len(entries) == 1, "No controller was published for this user"
    before = files(published(setup, entries[0].parents[1]))
    assert run(setup, setup.second, None).result == ("shared", 0)
    shutil.rmtree(setup.second / "out")
    assert run(setup, setup.second, "off").result == ("built", COMPILED)
    assert files(entries[0]) == before


@beside_others()
def test_off_neither_shares_nor_loses_the_local_result(setup, store):
    assert run(setup, setup.second, "off").result == ("built", COMPILED)
    assert not list(Path(setup.env["HOME"]).rglob(f"*{setup.key}*"))
    assert not (setup.second / "off").exists()
    assert run(setup, setup.second, "off").result == ("local", 0)


@beside_others()
def test_a_store_that_is_not_an_absolute_path_is_refused(setup, store):
    output = fail(setup, setup.first, "some/store")
    assert "UAVIARY_CONTROLLER_STORE" in output
    assert not (setup.first / "some").exists() and not (setup.first / "out/controller").exists()


@beside_others()
def test_a_forced_rebuild_ignores_good_results_and_leaves_them_alone(setup, store):
    entry = setup.seed(store)
    before = files(entry)
    setup.restore()
    forced = run(setup, setup.first, store, UAVIARY_REBUILD_CONTROLLER="1")
    assert forced.result == ("built", COMPILED)
    assert "rebuild" in forced.reason
    assert (forced.folder / "clean").read_text() == "True"
    assert files(entry) == before
    assert run(setup, setup.first, store).count == 0
    assert files(entry) == before


@beside_others("below a file", "v1 is a file", "no access", "no writing")
def test_an_unavailable_store_costs_one_local_build(setup, store, problem):
    around, fault = store.with_name("around"), ""
    store = around / "store"
    match problem:
        case "below a file":
            store = put(around, "file", "not a folder") / "store"
        case "v1 is a file":
            put(store, "v1", "not a folder")
        case "no access":
            setup.seed(store)
            fault = problem
        case "no writing":
            store.mkdir(parents=True)
            fault = problem
    before = files(around)
    outcome = run(setup, setup.second, store, fault=fault)
    assert outcome.result == ("built", COMPILED)
    assert "the store was not used: " in outcome.reason and "was not used, so other checkouts" in outcome.output
    assert run(setup, setup.second, store, fault=fault).result == ("local", 0)
    assert files(around) == before


@beside_others()
def test_a_store_that_cannot_be_written_can_still_be_read(setup, store):
    entry = setup.seed(store)
    outcome = run(setup, setup.second, store, fault="no writing")
    assert outcome.result == ("shared", 0)
    assert files(outcome.private) == files(entry)


@beside_others("compiling", "copying", "publishing")
def test_an_interrupted_build_leaves_nothing_that_others_can_use(setup, store, moment):
    request = begin(setup, setup.first, store, fault=f"die {moment}")
    status, output = ended(request)
    wait_until_reached(request)
    assert status != 0 and not receipt_of(setup.first, "runtime-development").exists(), output
    assert not (store / "v1" / setup.key).exists()
    other = run(setup, setup.second, store)
    assert other.result == ("built", COMPILED)
    assert files(published(setup, store)) == files(other.private)
    assert run(setup, setup.first, store).count == 0


@beside_others()
def test_the_later_of_two_builds_uses_the_controller_that_was_published_first(setup, store):
    # Both have looked in the empty store before either has anything to publish.
    with held(setup, setup.first, store, "compiling") as winner, held(setup, setup.second, store, "compiling") as loser:
        release(winner)
        won = finish(setup, winner)
        before = files(published(setup, store))
        release(loser)
        lost = finish(setup, loser)
    assert lost.count == COMPILED
    assert files(published(setup, store)) == before == files(won.private)
    assert lost.manifest == won.manifest and files(lost.private) == before


@beside_others()
def test_a_damaged_controller_published_during_a_build_is_not_used(setup, store):
    with held(setup, setup.first, store, "compiling") as request:
        damage(setup.seed(store), "equal-size program")
        release(request)
        outcome = finish(setup, request)
    assert outcome.result == ("built", COMPILED)
    assert files(published(setup, store)) == files(outcome.private)


@beside_others()
def test_an_unfinished_publication_is_invisible_and_blocks_nobody(setup, store):
    from uaviary import manifest

    with held(setup, setup.first, store, "publishing") as writer:
        staged, entry = map(Path, json.loads((writer.folder / "rename.json").read_text()))
        assert staged.parent == entry.parent and not entry.exists()
        manifest.verify(staged, setup.key)
        other = run(setup, setup.second, store)
        assert other.result == ("built", COMPILED)
        release(writer)
        outcome = finish(setup, writer)
    assert outcome.result == ("built", COMPILED)
    assert files(published(setup, store)) in (files(outcome.private), files(other.private))
