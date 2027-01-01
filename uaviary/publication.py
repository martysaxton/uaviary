"""Offer a finished flight controller to the user's other checkouts, through the store they share.

Everything happens in the store's ``v1`` folder. A reader only looks for ``<key>``, which appears complete in one step:

    <key>              a finished controller
    <key>.lock         an empty file that lets one publisher at a time work on this key
    <key>.new-*        a copy that is still being made
    <key>.damaged-*    a controller that failed its check and was moved out of the way
"""

from contextlib import contextmanager, nullcontext, suppress
import os
from pathlib import Path
import re
import time
import uuid

from . import controller, manifest
from .store import copy

# Seconds to wait for another publisher. One needs less than a second, and without the store a checkout still has its own build.
WAIT = 10
# Seconds to wait for a folder that Windows will not rename while a reader or a virus scanner has a file in it open.
BUSY = 2
LEFTOVER = re.compile(r"([0-9a-f]{64})\.(new|damaged)-[0-9a-f]+")


def patiently(action, wait):
    """Repeat something that is refused while somebody else is busy."""
    limit = time.monotonic() + wait
    while True:
        try:
            return action()
        except (BlockingIOError, PermissionError):
            if time.monotonic() >= limit:
                raise
        time.sleep(0.05)


def lock(file, take):
    """Take or give back an open file's lock, without waiting. The operating system gives it back if a program dies."""
    if os.name == "nt":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)


@contextmanager
def locked(folder, key, wait):
    """Let one publisher at a time work on a key."""
    with open(folder / f"{key}.lock", "ab") as file:
        try:
            patiently(lambda: lock(file, True), wait)
        except (BlockingIOError, PermissionError):
            raise TimeoutError(f"another checkout is still publishing {folder / key}") from None
        except OSError as error:
            raise OSError(f"{folder} is on a drive without file locks: {error}") from None
        try:
            yield
        finally:
            lock(file, False)


def discard(path):
    if path.is_dir() and not path.is_symlink() and not path.is_junction():
        controller.remove(path)
    else:
        path.unlink(missing_ok=True)


def tidy(folder, key):
    """Delete what publishers left behind when they were stopped. The caller holds the lock of ``key``.

    A publisher that still runs holds the lock of its own key, so nothing of it is touched.
    """
    for path in folder.iterdir():
        if found := LEFTOVER.fullmatch(path.name):
            with suppress(OSError), nullcontext() if found[1] == key else locked(folder, found[1], 0):
                discard(path)


def publish(store, payload, key):
    """Offer a checkout's own controller to the others. ``payload`` is only read.

    Returns what became of it, and a sentence about it:

        "published"    the store now has a copy
        "found"        a good one was there first. Take it with ``store.activate``, so that every checkout has the same one
        "kept"         the store could not be used, and the checkout's own controller is as good as before
    """
    folder = Path(store) / "v1"
    entry, unique = folder / key, uuid.uuid4().hex[:8]
    incoming, damaged = folder / f"{key}.new-{unique}", folder / f"{key}.damaged-{unique}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with locked(folder, key, WAIT):
            tidy(folder, key)
            try:
                manifest.verify(entry, key)
                return "found", "another checkout published this controller first"
            except (ValueError, FileNotFoundError, NotADirectoryError) as error:       # Any other error may pass.
                note = f"replaced a damaged one in the store: {error}" if os.path.lexists(entry) else "added to the store"
            try:
                copy(payload, incoming, key)
                if os.path.lexists(entry):
                    patiently(lambda: entry.rename(damaged), BUSY)
                patiently(lambda: incoming.rename(entry), BUSY)
            finally:
                for path in (incoming, damaged):
                    with suppress(OSError):
                        discard(path)
        return "published", note
    except (OSError, ValueError) as error:
        return "kept", str(error)
