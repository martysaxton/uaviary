"""Fetch the simulator and flight controller at the commits this checkout pins.

Sources come only from the addresses in each ``.gitmodules``. A dependency that is
already checked out is never moved or reset, so local work in it survives.
"""

import os
from pathlib import Path
import subprocess
import sys

UPSTREAM = {
    "deps/airsim": "https://github.com/Cosys-Lab/Cosys-AirSim",
    "deps/px4": "https://github.com/PX4/PX4-Autopilot",
}
NOTICES = ("LICENSE*", "LICENCE*", "NOTICE*", "COPYING*")
# Set inside Git hooks. They would point every command here at the wrong repository.
INHERITED = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR"}


def run_git(root, *arguments):
    env = {name: value for name, value in os.environ.items() if name not in INHERITED}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(["git", "-C", str(root), *arguments], env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def git(root, *arguments):
    result = run_git(root, *arguments)
    if result.returncode:
        raise RuntimeError(f"git {arguments[0]} failed in {root}: {result.stderr.strip()}")
    return result.stdout


def declared(root):
    """{path: (address, pinned commit)} for the dependencies one repository asks for."""
    pins = {}
    for entry in git(root, "ls-files", "--stage", "-z").split("\0"):
        if entry.startswith("160000 "):
            details, path = entry.split("\t", 1)
            pins[path] = details.split()[1]
    if not pins:
        return {}
    modules = {}
    listing = run_git(root, "config", "--file", ".gitmodules", "--null", "--list").stdout
    for item in listing.split("\0"):
        key, _, value = item.partition("\n")
        if key.startswith("submodule.") and key.count(".") > 1:
            name, field = key.removeprefix("submodule.").rsplit(".", 1)
            modules.setdefault(name, {})[field] = value
    by_path = {module["path"]: module for module in modules.values() if "path" in module}
    found = {}
    for path, pin in pins.items():
        module = by_path.get(path, {})
        if module.get("update") == "none":      # The owner says not to fetch this one.
            continue
        if not module.get("url"):
            raise RuntimeError(f"{path} is pinned at {pin}, but .gitmodules in {root} gives no address for it")
        found[path] = module["url"], pin
    return found


def checked_out(folder):
    """Whether a dependency has its files. A download that was cut short has a repository but no index."""
    if not (folder / ".git").exists():
        return False
    index = Path(git(folder, "rev-parse", "--git-path", "index").strip())
    return (index if index.is_absolute() else folder / index).is_file()


def resolve(root, prefix=""):
    """Fetch what is missing at every level and return a record of each dependency."""
    root = Path(root)
    wanted = declared(root)
    missing = [path for path in wanted if not checked_out(root / path)]
    if missing:
        # One commit of history each. Forced because Git skips the files of a download that was cut short after
        # reaching the right commit. Only dependencies without any files are named, so no edits can be lost.
        fetched = run_git(root, "submodule", "update", "--init", "--checkout", "--force", "--depth", "1", "--jobs", "8",
                          "--", *missing)
        failed = [path for path in missing if not checked_out(root / path)]
        if fetched.returncode or failed:
            failed = failed or missing
            raise RuntimeError("Could not fetch " + ", ".join(
                f"{prefix}{path} at {wanted[path][1]} from {wanted[path][0]}" for path in failed)
                + f". Check that the address and commit are available, then retry.\n{fetched.stderr.strip()}")
    records = []
    for path, (url, pin) in sorted(wanted.items()):
        folder, name = root / path, prefix + path
        revision = git(folder, "rev-parse", "HEAD").strip()
        if revision != pin:
            print(f"{name} is at {revision}, but this checkout pins {pin}. Leaving it as it is. "
                  f"For the pinned commit, run: git -C {folder.as_posix()} checkout {pin}", file=sys.stderr)
        nested = resolve(folder, name + "/")
        records.append(dict(
            owner=prefix.rstrip("/") or "uaviary", path=name, url=url, pin=pin, revision=revision,
            edited=revision != pin or bool(git(folder, "status", "--porcelain").strip()),
            original=UPSTREAM.get(name, url), nested=nested,
            notices=sorted({item.name for pattern in NOTICES for item in folder.glob(pattern)})))
    return records
