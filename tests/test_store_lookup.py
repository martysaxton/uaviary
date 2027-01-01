"""An earlier flight controller is used only when it is complete and right, and always from a copy of its own."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest

from build_fixtures import put


KEY, OTHER = "f" * 64, "a" * 64
STARTUP = "rootfs/etc/init.d-posix/rcS"
# Stops at the write with a given number, by dying or with a full disk. Any write to the store ends it with status 7.
INTERRUPTED = """
import errno, os, sys
from pathlib import Path
from uaviary import store

root, folder, how, last = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
WRITES = {"os.mkdir": 1, "os.rename": 2, "os.remove": 1, "os.rmdir": 1, "os.symlink": 2, "os.link": 2, "os.chmod": 1}
count = 0

def watch(event, args):
    global count
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
        paths = args[:1]
    elif event in WRITES:
        paths = args[:WRITES[event]]
    else:
        return
    if any(isinstance(path, (str, os.PathLike)) and Path(path).is_relative_to(folder) for path in paths):
        os._exit(7)
    count += 1
    if count == last:
        if how == "die":
            os._exit(9)
        raise OSError(errno.ENOSPC, "No space left")

sys.addaudithook(watch)
made, why = store.lookup(root, "development", "f" * 64, folder)
assert made or why
print("finished" if count < last else "stopped")
"""


def controller(folder, key=KEY, program=b"MZ-one"):
    """A small finished controller."""
    from uaviary import manifest

    name = "px4.exe" if os.name == "nt" else "px4"
    put(folder, f"bin/{name}", program).chmod(0o755)
    put(folder, STARTUP, b"mavlink start from " + program)
    put(folder, "LICENSES/NOTICE", "Notice\n")
    if os.name != "nt":
        (folder / "bin/px4-commander").symlink_to("px4")
    manifest.create(folder, key)
    return folder


def files(folder):
    """{path: contents or link target, permissions and time of the last change} of everything in a folder."""
    return {path.relative_to(folder).as_posix(): (
        os.readlink(path) if path.is_symlink() else path.is_file() and path.read_bytes(), path.lstat().st_mode,
        path.lstat().st_mtime_ns) for path in folder.rglob("*")}


def contents(folder):
    return {name: (data, mode) for name, (data, mode, _) in files(folder).items() if data is not False}


def rewrite(folder, change):
    listing = folder / "manifest.json"
    record = json.loads(listing.read_bytes())
    change(record)
    listing.write_text(json.dumps(record))


class Place:
    """A checkout and a store with one controller."""

    def __init__(self, folder):
        self.root, self.store = folder / "checkout", folder / "store"
        self.payload = self.root / "out/controller/development/payload"
        self.payload.parent.mkdir(parents=True)
        self.entry = controller(self.store / "v1" / KEY)

    def lookup(self, store=True):
        from uaviary import store as module

        return module.lookup(self.root, "development", KEY, self.store if store is True else store)

    def leftovers(self):
        return [path.name for path in self.payload.parent.iterdir() if path != self.payload]


@pytest.fixture
def place(tmp_path):
    return Place(tmp_path)


def test_the_store_is_in_the_folder_for_caches_unless_chosen(tmp_path, monkeypatch):
    from uaviary import store

    home, other = tmp_path / "home", tmp_path / "other"
    monkeypatch.setenv("USERPROFILE" if os.name == "nt" else "HOME", str(home))
    name, usual = ("LOCALAPPDATA", home / "AppData/Local") if os.name == "nt" else ("XDG_CACHE_HOME", home / ".cache")
    for env, cache in (({}, usual), ({name: ""}, usual), ({name: str(other)}, other)):
        for unset in ({}, {"UAVIARY_CONTROLLER_STORE": ""}):
            assert store.location(env | unset) == cache / "uaviary/controllers"
        assert store.location(env | {"UAVIARY_CONTROLLER_STORE": "off"}) is None
        assert store.location(env | {"UAVIARY_CONTROLLER_STORE": str(tmp_path / "mine")}) == tmp_path / "mine"
    if os.name != "nt":
        assert store.location({name: "relative"}) == usual / "uaviary/controllers"
    assert not list(tmp_path.iterdir())


def test_a_good_local_controller_comes_first(place):
    from uaviary import manifest

    controller(place.payload, program=b"MZ-two")
    before = files(place.payload)
    (place.entry / STARTUP).unlink()
    for store in (place.store, None):
        made, why = place.lookup(store)
        assert made == dict(key=KEY, manifest_sha256=manifest.verify(place.payload, KEY), origin="local", compile_count=0,
                            reason=made["reason"])
        assert made["reason"] and not why
    assert files(place.payload) == before


@pytest.mark.parametrize("local", ["none", "other inputs", "damaged"])
def test_a_shared_controller_is_copied_when_there_is_no_good_local_one(place, local):
    from uaviary import manifest

    if local != "none":
        controller(place.payload, OTHER if local == "other inputs" else KEY, b"MZ-two")
        put(place.payload, "bin/old.dll", "left by the old one")
    before = files(place.store)
    made, why = place.lookup()
    assert made == dict(key=KEY, manifest_sha256=manifest.verify(place.payload, KEY), origin="shared", compile_count=0,
                        reason=made["reason"])
    assert not why
    assert {"none": "missing", "other inputs": "different", "damaged": "old.dll"}[local] in made["reason"]
    assert contents(place.payload) == contents(place.entry)
    assert files(place.store) == before and not place.leftovers()
    assert place.lookup()[0]["origin"] == "local"


def test_without_a_store_only_the_local_controller_counts(place):
    made, why = place.lookup(None)
    assert made is None and "payload is missing" in why
    assert not place.payload.exists()


@pytest.mark.parametrize("fault, named", {
    "nothing there": "is missing", "missing file": "rcS", "extra file": "unlisted", "equal-size change": "NOTICE",
    "no manifest": "manifest.json", "cut-off manifest": "manifest.json", "other inputs": "different",
    "manifest is a folder": "manifest.json", "manifest is a list": "manifest.json", "strange kind": "NOTICE",
    "strange mode": "NOTICE", "endless nesting": "manifest.json", "entry is a file": KEY, "v1 is a file": "v1",
    "store is a file": "store", "store is below a file": "store", "no store": "store",
}.items())
def test_any_other_shared_controller_is_a_miss_that_says_why(place, fault, named):
    from uaviary import manifest

    entry, listing, notice = place.entry, place.entry / "manifest.json", place.entry / "LICENSES/NOTICE"
    store = place.store
    match fault:
        case "nothing there":
            shutil.rmtree(entry)
        case "missing file":
            (entry / STARTUP).unlink()
        case "extra file":
            put(entry, "logs/unlisted", "extra")
        case "equal-size change":
            notice.write_bytes(b"n" + notice.read_bytes()[1:])
        case "no manifest":
            listing.unlink()
        case "cut-off manifest":
            listing.write_bytes(listing.read_bytes()[:-20])
        case "other inputs":
            listing.unlink()
            manifest.create(entry, OTHER)
        case "manifest is a folder":
            listing.unlink()
            listing.mkdir()
        case "manifest is a list":
            listing.write_text("[]")
        case "strange kind" | "strange mode":
            rewrite(entry, lambda record: record["files"][0].update({fault.split()[1]: ["file"]}))
        case "endless nesting":
            listing.write_text("[" * 200_000)
        case "entry is a file" | "v1 is a file" | "store is a file":
            path = {"entry": entry, "v1": entry.parent, "store": store}[fault.split()[0]]
            shutil.rmtree(path)
            path.write_text("not a folder")
        case "store is below a file":
            store = put(place.root, "file", "not a folder") / "store"
        case "no store":
            shutil.rmtree(store)
    controller(place.payload, OTHER, b"MZ-two")
    before, local = files(place.root.parent), files(place.payload)
    made, why = place.lookup(store)
    assert made is None
    assert "payload was built from different source" in why and named in why.split("; ", 1)[1]
    assert files(place.payload) == local and not place.leftovers()
    assert {name for name in files(place.root.parent)} == before.keys()


@pytest.mark.parametrize("where", ["store", "entry", "file"])
def test_a_store_that_may_not_be_read_is_a_miss(place, monkeypatch, where):
    closed = {"store": place.store, "entry": place.entry, "file": place.entry / STARTUP}[where]

    def guard(name):
        real = getattr(Path, name)

        def guarded(self, *arguments, **options):
            if self.is_relative_to(closed):
                raise PermissionError(13, "Permission denied", str(self))
            return real(self, *arguments, **options)
        monkeypatch.setattr(Path, name, guarded)

    for name in ("read_bytes", "stat", "open"):
        guard(name)
    made, why = place.lookup()
    assert made is None and "Permission denied" in why
    assert not place.payload.exists() and not place.leftovers()


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="Needs permissions that hold")
def test_closed_folders_are_a_miss(place):
    place.store.chmod(0)
    try:
        made, why = place.lookup()
    finally:
        place.store.chmod(0o755)
    assert made is None and "Permission denied" in why


@pytest.mark.parametrize("change", ["files", "file goes", "all goes", "another build", "manifest"])
def test_a_shared_controller_that_changes_during_the_copy_is_not_used(place, monkeypatch, change):
    controller(place.payload, OTHER, b"MZ-old")
    local = files(place.payload)
    real, real_read, changed = Path.write_bytes, Path.read_bytes, []

    def now():
        changed.append(True)
        with monkeypatch.context() as calm:
            calm.setattr(Path, "write_bytes", real)
            calm.setattr(Path, "read_bytes", real_read)
            match change:
                case "files":
                    for path in place.entry.rglob("*"):
                        if path.is_file() and not path.is_symlink() and path.name != "manifest.json":
                            path.write_bytes(b"x" * path.stat().st_size)
                case "file goes":
                    (place.entry / STARTUP).unlink()
                case "all goes":
                    shutil.rmtree(place.entry)
                case "another build" | "manifest":
                    shutil.rmtree(place.entry)
                    controller(place.entry, OTHER if change == "manifest" else KEY, b"MZ-two")

    def write(self, data):
        if not changed and "incoming" in self.parts and change != "manifest":
            now()
        return real(self, data)

    seen = []

    def read(self):
        if self == place.entry / "manifest.json" and change == "manifest":
            seen.append(self)
            if len(seen) == 2:      # after the check and before the copy
                now()
        return real_read(self)

    monkeypatch.setattr(Path, "write_bytes", write)
    monkeypatch.setattr(Path, "read_bytes", read)
    made, why = place.lookup()
    assert changed, "Nothing was copied"
    assert made is None and KEY in why
    assert change != "manifest" or "changed while it was being copied" in why       # before any of it was used
    assert files(place.payload) == local and not place.leftovers()


@pytest.mark.parametrize("how", ["die", "fail"])
def test_stopping_at_any_point_leaves_the_old_controller_the_new_one_or_none(tmp_path, how):
    script = put(tmp_path, "interrupted.py", INTERRUPTED)
    env = os.environ | dict(PYTHONPATH=str(Path(__file__).resolve().parents[1]))

    def attempt(last):
        place = Place(tmp_path / str(last))
        controller(place.payload, OTHER, b"MZ-old")
        old, new, before = contents(place.payload), contents(place.entry), files(place.store)
        done = subprocess.run([sys.executable, str(script), str(place.root), str(place.store), how, str(last)], env=env,
                              cwd=tmp_path, capture_output=True, text=True)
        assert done.returncode == (9 if how == "die" and "finished" not in done.stdout else 0), done.stderr
        assert files(place.store) == before
        state = contents(place.payload) if place.payload.exists() else None
        assert state in ((old, new, None) if how == "die" else (old, new)), f"Wrong controller after write {last}"
        made, _ = place.lookup()
        assert made and contents(place.payload) == new
        assert made["origin"] == "local" or not place.leftovers()
        return "finished" in done.stdout, "old" if state == old else "new" if state else "none"

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, range(1, 41)))
    assert {"old", "new"} <= {state for _, state in results}
    assert results[-1] == (True, "new"), "Some writes were never interrupted"


def test_the_copy_is_independent_and_writable_even_from_a_read_only_store(place):
    folders = [place.store, *(path for path in place.store.rglob("*") if path.is_dir())]
    for path in place.entry.rglob("*"):
        if path.is_file() and not path.is_symlink():
            path.chmod(stat.S_IREAD | (stat.S_IXUSR if path.parent.name == "bin" else 0))
    for path in folders:
        path.chmod(0o555)
    try:
        before = files(place.store)
        made, why = place.lookup()
        assert made and made["origin"] == "shared", why
        for path in place.payload.rglob("*"):
            assert path.is_symlink() or os.access(path, os.W_OK)
            assert path.is_dir() or path.lstat().st_nlink == 1
            assert path.resolve().is_relative_to(place.payload.resolve())
            if path.is_file() and not path.is_symlink():
                if os.name != "nt":
                    assert bool(path.stat().st_mode & 0o100) == (path.parent.name == "bin")
                path.write_bytes(b"used")
        put(place.payload, "rootfs/log", "a working file")
        assert files(place.store) == before
        assert place.lookup()[0]["origin"] == "shared"      # the used copy could be replaced
    finally:
        for path in folders:
            path.chmod(0o755)
        for path in place.entry.rglob("*"):
            if not path.is_symlink():
                path.chmod(0o755)


@pytest.mark.skipif(os.name == "nt", reason="Controllers have links only on Linux")
def test_a_link_into_the_store_is_refused(place):
    from uaviary import manifest

    link = place.entry / "bin/px4-commander"
    link.unlink()
    link.symlink_to(place.entry / "bin/px4")
    (place.entry / "manifest.json").unlink()
    manifest.create(place.entry, KEY)
    manifest.verify(place.entry, KEY)       # In the store itself, this link is good.
    made, why = place.lookup()
    assert made is None and "px4-commander" in why
    assert not place.payload.exists() and not place.leftovers()


@pytest.mark.skipif(os.name != "nt", reason="Only Windows protects files that are in use")
def test_a_local_controller_in_use_is_left_alone(place):
    controller(place.payload, OTHER, b"MZ-old")
    before = files(place.payload)
    with (place.payload / STARTUP).open("rb"), pytest.raises(RuntimeError, match="in use"):
        place.lookup()
    assert files(place.payload) == before and not place.leftovers()
