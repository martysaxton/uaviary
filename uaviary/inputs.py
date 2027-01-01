"""Work out what a flight controller build depends on, so an earlier result is reused only when nothing changed.

The identity covers PX4's files as they are on disk (edited, untracked and ignored ones too), the build steps,
tools and settings. It leaves out where the checkout is and everything that only affects the simulator.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from . import dependencies

PX4 = "deps/px4"
# Files in this package that decide what the controller contains.
RECIPE = ("uaviary/controller.py", "uaviary/notices.py", "uaviary/licenses/*")
# Written by builds, relative to each source tree. Everything else in the tree is an input.
GENERATED = {
    PX4: {"build"},
    "deps/airsim": {"PythonClient/build", "PythonClient/cosysairsim.egg-info"},
}
SYMBOLS = ("strip", "keep")
# Variables PX4's build reads. The build gets these and no other settings from the caller.
BUILD_VARIABLES = {"CPPFLAGS", "CFLAGS", "CXXFLAGS", "LDFLAGS", "LIBS", "CPATH",
                   "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "EXTERNAL_MODULES_LOCATION", "SOURCE_DATE_EPOCH"}
BUILD_PREFIXES = ("PX4_", "CMAKE_")
# Parts of moon's description of a task that do not reach its command: moon's own cache, which is off, and remarks.
# Some of them name the project's folder in the workspace.
NOT_IN_TASK = {"description", "inputs", "inputFiles", "inputGlobs", "state"}


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(record):
    return hashlib.sha256(canonical(record)).hexdigest()


def symbols(env):
    choice = env.get("UAVIARY_CONTROLLER_SYMBOLS") or "strip"
    if choice not in SYMBOLS:
        raise ValueError(f"UAVIARY_CONTROLLER_SYMBOLS is {choice!r}. Use strip or keep.")
    return choice


def build_environment(env):
    return {name: value for name, value in sorted(env.items())
            if name in BUILD_VARIABLES or name.startswith(BUILD_PREFIXES)}


def repositories(folder, prefix=""):
    """{path: folder} for a checkout and every dependency nested in it. A required one that is missing is an error."""
    folder = Path(folder)
    found = {prefix: folder}
    for path, (url, pin) in dependencies.declared(folder).items():
        name = f"{prefix}/{path}" if prefix else path
        if not dependencies.checked_out(folder / path):
            raise RuntimeError(f"{name} is missing. This checkout needs it at {pin} from {url}. Run: moon run uaviary:verify")
        found |= repositories(folder / path, name)
    return found


def walk(folder, generated):
    """Every file and link under a source tree, with paths relative to it."""
    pending = [""]
    while pending:
        parent = pending.pop()
        with os.scandir(folder / parent) as entries:
            for entry in entries:
                path = f"{parent}/{entry.name}" if parent else entry.name
                if entry.name in (".git", "__pycache__") or path in generated:
                    continue
                if entry.is_symlink() or entry.is_junction() or entry.is_file():
                    yield path
                elif entry.is_dir():
                    pending.append(path)
                else:
                    raise ValueError(f"{path} in {folder} is not a file, folder or link")


def git_state(item):
    """A repository's commit and the executable flags Git tracks, which Windows files cannot carry."""
    prefix, folder = item
    modes = {}
    for entry in dependencies.git(folder, "ls-files", "--stage", "-z").split("\0"):
        if entry:
            details, path = entry.split("\t", 1)
            modes[f"{prefix}/{path}" if prefix else path] = details.split()[0]
    return prefix, dependencies.git(folder, "rev-parse", "HEAD").strip(), modes


def member(folder, path, modes):
    file = folder / path
    if file.is_symlink() or file.is_junction():
        target = os.readlink(file)
        # PX4 is built from a copy, where any other link would lead somewhere else or back to this checkout.
        place = Path(os.path.normpath(os.path.join(os.path.dirname(path), target)))
        if place.is_absolute() or ".." in place.parts or not file.resolve().is_relative_to(folder.resolve()):
            raise ValueError(f"{path} in {folder} links to {target}. Only relative links that stay in that folder can be built.")
        return dict(path=path, kind="link", target=target.replace("\\", "/"))
    if os.name == "nt":
        executable = modes.get(path) == "100755"
    else:
        executable = bool(file.stat().st_mode & 0o100)
    with file.open("rb") as data:
        content = hashlib.file_digest(data, "sha256").hexdigest()
    return dict(path=path, kind="file", mode="100755" if executable else "100644", sha256=content)


def inventory(folder, generated=frozenset()):
    """The commits and exact contents of a source tree and everything nested in it."""
    folder = Path(folder)
    if not dependencies.checked_out(folder):        # Git would answer for the repository around it.
        raise RuntimeError(f"{folder} is missing. Run: moon run uaviary:verify")
    with ThreadPoolExecutor(min(32, 2 * (os.cpu_count() or 4))) as pool:
        states = list(pool.map(git_state, repositories(folder).items()))
        modes = {path: mode for _, _, tracked in states for path, mode in tracked.items()}
        files = list(pool.map(lambda path: member(folder, path, modes), sorted(walk(folder, generated)), chunksize=64))
    return dict(commits={prefix: commit for prefix, commit, _ in states}, files=files)


def task(root, name):
    """What moon runs for a task, once it has merged every file that has a say in it. None if moon cannot tell.

    In a step that moon started, this is the workspace it was started from, which can belong to a host project.
    """
    moon = shutil.which("moon")
    if not moon:
        return None
    found = subprocess.run([moon, "task", f"uaviary:{name}", "--json"], cwd=root, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    if found.returncode:
        return None
    return {field: value for field, value in json.loads(found.stdout).items() if field not in NOT_IN_TASK}


def capture(root, *, config, platform, flags, tools, env=None, source=None):
    """Everything a controller build depends on. ``source`` is PX4's inventory, when the caller already has it."""
    root = Path(root)
    env = os.environ if env is None else env
    source = source or inventory(root / PX4, GENERATED[PX4])
    recipe = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for name in RECIPE for path in root.glob(name)}
    return dict(schema=1, config=config, platform=platform, flags=list(flags), tools=dict(tools), symbols=symbols(env),
                environment=build_environment(env), commits=source["commits"], files_sha256=digest(source["files"]),
                recipe=recipe, moon=task(root, f"px4-{config}"))


def controller_key(record):
    return digest(record)


def unknown(record):
    """The names of a build's inputs that could not be identified.

    If there are any, two builds with the same key can still differ. Such a controller is always built from source, and
    is neither taken from an earlier build nor offered to a later one.
    """
    found = [name for name, version in record["tools"].items() if version.strip() in ("", "none")]
    if record["moon"] is None:
        found.append(f"moon task px4-{record['config']}")
    # A setting that names a file or folder. What is in it is not part of the record.
    return found + [name for name, value in record["environment"].items() if re.search(r"[/\\@]", value)]
