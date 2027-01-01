"""One checkout's finished controller reaches the others completely or not at all, and never at the cost of a build."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from build_fixtures import put
from test_store_lookup import KEY, OTHER, STARTUP, contents, controller, files


LIMIT = 60
# A publisher as a process of its own. It says what it is doing by creating files in its folder, and can be told to stop at a
# moment, or at the write to the store with a given number.
PUBLISHER = """
import errno, json, os, sys, time
from pathlib import Path
from uaviary import manifest, publication, store

shelf, payload, key, notes, fault = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]), sys.argv[5]
how, _, when = fault.partition(" ")
WRITES = {"os.mkdir": 1, "os.rename": 2, "os.remove": 1, "os.rmdir": 1, "os.symlink": 2, "os.link": 2, "os.chmod": 1}
count, watching = 0, True

def reach():
    (notes / "reached").touch()
    if how == "die":
        os._exit(9)
    if how == "fail":
        raise OSError(errno.ENOSPC, "No space left")
    limit = time.monotonic() + 100
    while not (notes / "continue").exists() and time.monotonic() < limit:
        time.sleep(0.01)

def watch(event, args):
    global count
    if not watching:
        return
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
        paths = args[:1]
    elif event in WRITES:
        paths = args[:WRITES[event]]
    else:
        return
    paths = [Path(path) for path in paths if isinstance(path, (str, os.PathLike))]
    if any(path.is_relative_to(payload) for path in paths):
        os._exit(7)
    if not any(path.is_relative_to(shelf) for path in paths):
        return
    count += 1
    if when == str(count) or when == "publishing" and event == "os.rename" and paths[1] == shelf / "v1" / key:
        reach()

def pause(seconds, sleep=time.sleep):
    (notes / "waiting").touch()
    sleep(seconds)

(notes / "ready").touch()
if how == "start":
    reach()
sys.addaudithook(watch)
publication.time.sleep = pause
state, note = publication.publish(shelf, payload, key)
watching = False
if state == "found":
    store.activate(shelf / "v1" / key, payload, key)
(notes / "result.json").write_text(json.dumps([state, note]))
"""


@pytest.fixture
def shelf(tmp_path):
    return tmp_path / "store"


@pytest.fixture
def payload(tmp_path):
    return controller(tmp_path / "checkout/out/payload")


def publish(*arguments):
    from uaviary import publication

    return publication.publish(*arguments)


def names(shelf):
    """What is in the store besides lock files, which are empty."""
    found = {path.name for path in (shelf / "v1").iterdir()}
    locks = {name for name in found if name.endswith(".lock")}
    assert all((shelf / "v1" / name).stat().st_size == 0 for name in locks)
    return found - locks


class Publisher:
    """A checkout that publishes from another process."""

    def __init__(self, folder, shelf, program=b"MZ-other", key=KEY, fault=""):
        self.folder = folder
        self.payload = controller(folder / "out/payload", key, program)
        self.built = contents(self.payload)
        script = put(folder, "publisher.py", PUBLISHER)
        with (folder / "output.txt").open("wb") as output:
            self.process = subprocess.Popen(
                [sys.executable, str(script), str(shelf), str(self.payload), key, str(folder), fault], cwd=folder,
                env=os.environ | dict(PYTHONPATH=str(Path(__file__).resolve().parents[1])), stdout=output, stderr=output)

    def wait_for(self, name):
        limit = time.monotonic() + LIMIT
        while not (self.folder / name).exists():
            assert self.process.poll() is None, f"It ended without {name}: {(self.folder / 'output.txt').read_text()}"
            assert time.monotonic() < limit, f"This never happened: {name}"
            time.sleep(0.01)

    def go_on(self):
        (self.folder / "continue").touch()

    def result(self):
        status = self.process.wait(LIMIT)
        assert status == 0, (self.folder / "output.txt").read_text()
        return json.loads((self.folder / "result.json").read_text())


@contextmanager
def publisher(*arguments, **options):
    made = Publisher(*arguments, **options)
    try:
        yield made
    finally:
        made.process.kill()
        made.process.wait(LIMIT)


@contextmanager
def held(folder, shelf, moment="publishing", **options):
    """A publisher that stops at a moment, holding the lock."""
    with publisher(folder, shelf, fault=f"wait {moment}", **options) as made:
        made.wait_for("reached")
        yield made


def test_a_controller_is_published_whole_and_on_its_own(tmp_path, shelf, payload):
    from uaviary import store

    before = files(payload)
    state, note = publish(shelf, payload, KEY)
    assert state == "published" and note
    entry = shelf / "v1" / KEY
    assert contents(entry) == contents(payload) and files(payload) == before
    assert names(shelf) == {KEY}
    assert not entry.is_symlink() and not entry.is_junction()
    for path in entry.rglob("*"):
        assert path.is_dir() or path.lstat().st_nlink == 1
        assert path.resolve().is_relative_to(entry.resolve())
    shutil.rmtree(payload)
    assert store.lookup(tmp_path / "second", "development", KEY, shelf)[0]["origin"] == "shared"


def test_a_good_controller_that_was_there_first_is_kept_and_can_be_taken(tmp_path, shelf, payload):
    from uaviary import store

    entry = controller(shelf / "v1" / KEY, program=b"MZ-first")
    before, own = files(entry), files(payload)
    state, note = publish(shelf, payload, KEY)
    assert state == "found" and note
    assert files(entry) == before and files(payload) == own and names(shelf) == {KEY}
    store.activate(entry, payload, KEY)
    assert contents(payload) == contents(entry) != own


def spoil(entry, fault):
    match fault:
        case "missing file":
            (entry / STARTUP).unlink()
        case "extra file":
            put(entry, "bin/unlisted", "extra")
        case "equal-size change":
            (entry / "LICENSES/NOTICE").write_text("notice\n")
        case "no manifest":
            (entry / "manifest.json").unlink()
        case "cut-off manifest":
            (entry / "manifest.json").write_bytes((entry / "manifest.json").read_bytes()[:-20])
        case "other inputs":
            shutil.rmtree(entry)
            controller(entry, OTHER)
        case "read-only":
            (entry / "LICENSES/NOTICE").write_text("notice\n")
            for path in entry.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    path.chmod(0o555)
        case _:
            shutil.rmtree(entry)
            if fault == "empty folder":
                entry.mkdir()
            elif fault == "a file":
                entry.write_text("not a folder")
            elif os.name == "nt":
                import _winapi

                (entry.parent / "gone").mkdir()
                _winapi.CreateJunction(str(entry.parent / "gone"), str(entry))
                (entry.parent / "gone").rmdir()
            else:
                entry.symlink_to("gone")


@pytest.mark.parametrize("fault, named", {
    "missing file": "rcS", "extra file": "unlisted", "equal-size change": "NOTICE", "no manifest": "manifest.json",
    "cut-off manifest": "manifest.json", "other inputs": "different", "read-only": "NOTICE", "empty folder": "manifest.json",
    "a file": KEY, "a link to nothing": KEY,
}.items())
def test_a_damaged_controller_is_replaced(shelf, payload, fault, named):
    entry = controller(shelf / "v1" / KEY, program=b"MZ-first")
    spoil(entry, fault)
    state, note = publish(shelf, payload, KEY)
    assert state == "published" and "damaged" in note and named in note
    assert contents(entry) == contents(payload) and names(shelf) == {KEY}


def test_a_controller_that_cannot_be_read_now_is_not_called_damaged(shelf, payload, monkeypatch):
    entry = controller(shelf / "v1" / KEY, program=b"MZ-first")
    before, real = files(entry), Path.read_bytes

    def read(self):
        if self == entry / STARTUP:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    state, note = publish(shelf, payload, KEY)
    monkeypatch.undo()
    assert state == "kept" and "Permission denied" in note
    assert files(entry) == before and names(shelf) == {KEY}


@pytest.mark.parametrize("fault", ["missing file", "equal-size change"])
def test_a_damaged_build_is_never_published(shelf, payload, fault):
    spoil(payload, fault)
    state, note = publish(shelf, payload, KEY)
    assert state == "kept" and {"missing file": "rcS", "equal-size change": "NOTICE"}[fault] in note
    assert names(shelf) == set()
    controller(shelf / "v1" / OTHER, OTHER)
    assert publish(shelf, payload, KEY)[0] == "kept" and names(shelf) == {OTHER}


def test_a_copy_that_went_wrong_is_never_published(shelf, payload, monkeypatch):
    real = Path.write_bytes
    monkeypatch.setattr(Path, "write_bytes", lambda self, data: real(self, data[:-1] if self.name == "NOTICE" else data))
    state, note = publish(shelf, payload, KEY)
    assert state == "kept" and "NOTICE" in note
    assert names(shelf) == set()


@pytest.mark.parametrize("problem", ["store is a file", "store is below a file", "v1 is a file", "no writing"])
def test_an_unusable_store_changes_nothing(tmp_path, shelf, payload, monkeypatch, problem):
    match problem:
        case "store is a file":
            shelf.write_text("not a folder")
        case "store is below a file":
            shelf = put(tmp_path, "file", "not a folder") / "store"
        case "v1 is a file":
            put(shelf, "v1", "not a folder")
        case "no writing":
            shelf.mkdir()

            def mkdir(self, *_, **__):
                raise PermissionError(13, "Permission denied", str(self))
            monkeypatch.setattr(Path, "mkdir", mkdir)
    before = files(tmp_path)
    state, note = publish(shelf, payload, KEY)
    assert state == "kept" and note
    assert files(tmp_path) == before


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="Needs permissions that hold")
def test_a_store_without_write_permission_changes_nothing(shelf, payload):
    controller(shelf / "v1" / OTHER, OTHER)
    before = files(shelf)
    (shelf / "v1").chmod(0o555)
    try:
        state, note = publish(shelf, payload, KEY)
    finally:
        (shelf / "v1").chmod(0o755)
    assert state == "kept" and "Permission denied" in note
    assert files(shelf).keys() == before.keys()


def test_a_drive_without_locks_is_not_used(shelf, payload, monkeypatch):
    from uaviary import publication

    def lock(file, take):
        raise OSError(22, "Invalid argument")
    monkeypatch.setattr(publication, "lock", lock)
    state, note = publish(shelf, payload, KEY)
    assert state == "kept" and str(shelf) in note and "without file locks" in note
    assert names(shelf) == set()


# Several processes

def test_a_publisher_that_hangs_costs_a_short_wait_and_no_other_key(tmp_path, shelf, payload, monkeypatch):
    from uaviary import publication

    assert 5 <= publication.WAIT <= 20      # longer than any copy takes, and far below the limit of a request
    monkeypatch.setattr(publication, "WAIT", 0.3)
    with held(tmp_path / "other", shelf) as other:
        before, own = names(shelf), files(payload)
        state, note = publish(shelf, payload, KEY)
        assert state == "kept" and "another" in note
        assert names(shelf) == before and KEY not in before and files(payload) == own
        assert publish(shelf, controller(tmp_path / "third", OTHER), OTHER)[0] == "published"
        assert names(shelf) == before | {OTHER}, "The copy of a publisher that still runs was touched"
        other.go_on()
        assert other.result()[0] == "published"
    assert contents(shelf / "v1" / KEY) == other.built


def test_a_publisher_that_is_killed_leaves_nothing_locked(tmp_path, shelf, payload, monkeypatch):
    from uaviary import publication

    monkeypatch.setattr(publication, "WAIT", 5)
    with held(tmp_path / "other", shelf) as other:
        assert len(names(shelf)) == 1 and KEY not in names(shelf)
        other.process.kill()
        other.process.wait(LIMIT)
        assert publish(shelf, payload, KEY)[0] == "published"
    assert contents(shelf / "v1" / KEY) == contents(payload) and names(shelf) == {KEY}


def test_whoever_waits_takes_the_controller_that_was_published_meanwhile(tmp_path, shelf):
    with held(tmp_path / "first", shelf, program=b"MZ-first") as first, publisher(tmp_path / "second", shelf) as second:
        second.wait_for("waiting")
        first.go_on()
        assert first.result()[0] == "published"
        assert second.result()[0] == "found"
    assert contents(shelf / "v1" / KEY) == first.built == contents(second.payload) != second.built
    assert names(shelf) == {KEY}


@pytest.mark.parametrize("start", ["empty", "damaged"])
def test_checkouts_that_publish_at_once_all_end_with_the_same_controller(tmp_path, shelf, start):
    from uaviary import store

    if start == "damaged":
        spoil(controller(shelf / "v1" / KEY), "equal-size change")
    racers = [Publisher(tmp_path / str(number), shelf, b"MZ-%d" % number, fault="start") for number in range(6)]
    try:
        for racer in racers:
            racer.wait_for("reached")
        for racer in racers:
            racer.go_on()
        seen, reader = set(), tmp_path / "reader"
        while any(racer.process.poll() is None for racer in racers):
            made, _ = store.lookup(reader, "development", KEY, shelf)       # verifies what it returns
            if made:
                seen.add(made["manifest_sha256"])
                shutil.rmtree(reader)
        states = [racer.result()[0] for racer in racers]
    finally:
        for racer in racers:
            racer.process.kill()
            racer.process.wait(LIMIT)
    assert sorted(states) == ["found"] * 5 + ["published"]
    final = contents(shelf / "v1" / KEY)
    assert final == racers[states.index("published")].built
    assert all(contents(racer.payload) == final for racer in racers)
    assert len(seen) <= 1 and names(shelf) == {KEY}


@pytest.mark.parametrize("how", ["die", "fail"])
@pytest.mark.parametrize("start", ["empty", "damaged"])
def test_stopping_at_any_write_never_shows_a_partial_controller(tmp_path, how, start):
    from uaviary import manifest

    def attempt(last):
        folder = tmp_path / str(last)
        shelf, entry = folder / "store", folder / "store/v1" / KEY
        if start == "damaged":
            spoil(controller(entry), "extra file")
        damaged = contents(entry)
        with publisher(folder / "first", shelf, fault=f"{how} {last}") as first:
            status = first.process.wait(LIMIT)
        stopped = (first.folder / "reached").exists()
        assert status == (9 if stopped and how == "die" else 0), (first.folder / "output.txt").read_text()
        assert contents(first.payload) == first.built
        if entry.exists() and contents(entry) != damaged:
            manifest.verify(entry, KEY)
            assert contents(entry) == first.built
            shown = "new"
        else:
            shown = "old" if entry.exists() else "none"
        if status == 0:
            state, note = first.result()
            assert state == ("published" if shown == "new" else "kept")
            assert state == "published" or "No space left" in note
        second = controller(folder / "second")
        assert publish(shelf, second, KEY)[0] == ("found" if shown == "new" else "published")
        manifest.verify(entry, KEY)
        assert names(shelf) == {KEY}
        return stopped, shown

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, range(1, 41)))
    assert {shown for stopped, shown in results if stopped} >= {"new", "none" if start == "empty" else "old"}
    assert results[-1] == (False, "new"), "Some writes were never interrupted"


# Readers and leftovers

def test_a_copy_taken_while_the_controller_is_replaced_is_whole_or_refused(tmp_path, shelf, payload, monkeypatch):
    """The replacement comes after each file that is copied in turn."""
    from uaviary import manifest, store

    real, outcomes = Path.write_bytes, set()
    for moment in range(1, 5):
        root = tmp_path / f"reader {moment}"
        entry = shelf / "v1" / KEY
        shutil.rmtree(entry, ignore_errors=True)
        controller(entry, program=b"MZ-first")
        copied = []

        def write(self, data):
            done = real(self, data)
            if "incoming" in self.parts:
                copied.append(self)
                if len(copied) == moment:
                    spoil(entry, "extra file")
                    assert publish(shelf, payload, KEY)[0] == "published"
            return done

        monkeypatch.setattr(Path, "write_bytes", write)
        made, why = store.lookup(root, "development", KEY, shelf)
        monkeypatch.undo()
        assert len(copied) >= moment
        if made:
            manifest.verify(root / "out/controller/development/payload", KEY)
        else:
            assert why and not (root / "out/controller/development/payload").exists()
        outcomes.add(bool(made))
        assert contents(entry) == contents(payload)
    assert outcomes == {True, False}


def test_only_what_stopped_publishers_left_is_deleted(tmp_path, shelf, payload):
    theirs = {"notes.txt", f"{OTHER}.copy", "backup.new-1"}
    for name in theirs:
        put(shelf, f"v1/{name}/file", "the user's own")
    with held(tmp_path / "running", shelf, key="e" * 64):
        running = names(shelf) - theirs
        assert len(running) == 1
        with publisher(tmp_path / "stopped", shelf, key=OTHER, fault="die publishing") as stopped:
            assert stopped.process.wait(LIMIT) == 9
        assert len(names(shelf)) == len(theirs | running) + 1
        assert publish(shelf, payload, KEY)[0] == "published"
        assert names(shelf) == theirs | running | {KEY}


@pytest.mark.skipif(os.name != "nt", reason="Only Windows protects files that are in use")
def test_an_open_file_delays_a_replacement_or_prevents_it(shelf, payload, monkeypatch):
    from uaviary import publication

    entry = controller(shelf / "v1" / KEY, program=b"MZ-first")
    spoil(entry, "extra file")
    before = files(entry)
    with monkeypatch.context() as patch, (entry / STARTUP).open("rb"):
        patch.setattr(publication, "BUSY", 0.2)
        state, note = publish(shelf, payload, KEY)
        assert state == "kept" and note
        assert files(entry) == before and names(shelf) == {KEY}
    reader = (entry / STARTUP).open("rb")
    monkeypatch.setattr(publication.time, "sleep", lambda _: reader.close())
    assert publish(shelf, payload, KEY)[0] == "published"
    assert reader.closed and contents(entry) == contents(payload) and names(shelf) == {KEY}


@pytest.mark.skipif(os.name != "nt", reason="Only Windows protects files that are in use")
def test_a_leftover_that_is_still_open_is_deleted_later(shelf, payload, tmp_path):
    left = controller(shelf / "v1" / f"{OTHER}.damaged-1", OTHER)
    with (left / STARTUP).open("rb"):
        assert publish(shelf, payload, KEY)[0] == "published"
        assert left.exists()
    assert publish(shelf, controller(tmp_path / "third", OTHER), OTHER)[0] == "published"
    assert names(shelf) == {KEY, OTHER}
