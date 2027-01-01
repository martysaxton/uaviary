"""Find an earlier flight controller, first in this checkout and then in the store that checkouts share.

The store holds each controller at ``v1/<key>/``: its files and their manifest.json, nothing else. It is only read here, and
a flight never runs from it. A shared controller is copied into the checkout and checked before and after.
"""

from contextlib import suppress
import hashlib
import os
from pathlib import Path

from . import controller, manifest


def location(env):
    """The store that these settings choose, or None if nothing is to be shared."""
    chosen = env.get("UAVIARY_CONTROLLER_STORE")
    if chosen == "off":
        return None
    if chosen:
        if not Path(chosen).is_absolute():
            raise ValueError(f"UAVIARY_CONTROLLER_STORE is {chosen!r}. Use the full path of a folder, or off.")
        return Path(chosen)
    if os.name == "nt":
        cache = Path(env.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        cache = Path(env.get("XDG_CACHE_HOME", ""))
        if not cache.is_absolute():
            cache = Path.home() / ".cache"
    return cache / "uaviary/controllers"


def copy(source, target, key):
    """Copy a controller into a new folder, checking both. Returns the manifest's SHA-256.

    The files are new ones with ordinary permissions, whatever they are in ``source``.
    """
    source, target = Path(source), Path(target)
    digest = manifest.verify(source, key)
    listing = (source / manifest.NAME).read_bytes()
    if hashlib.sha256(listing).hexdigest() != digest:
        raise ValueError(f"{source} changed while it was being copied")
    target.mkdir(parents=True)
    for item in manifest.read(listing)[1].values():
        file = target / item["path"]
        file.parent.mkdir(parents=True, exist_ok=True)
        if item["kind"] == "link":
            file.symlink_to(item["target"])
        else:
            file.write_bytes((source / item["path"]).read_bytes())
            if item["mode"] == "100755" and os.name != "nt":
                file.chmod(0o755)
    (target / manifest.NAME).write_bytes(listing)
    try:
        return manifest.verify(target, key)
    except ValueError as error:
        raise ValueError(f"{source} could not be copied exactly: {error}") from None


def activate(source, payload, key):
    """Put a checked copy of a controller in the place of a checkout's own. Returns the manifest's SHA-256.

    If this is interrupted, the checkout has its old controller or none, but never a mixture.
    """
    payload = Path(payload)
    incoming, previous = payload.with_name("incoming"), payload.with_name("previous")
    for folder in (incoming, previous):
        controller.remove(folder)
    try:
        digest = copy(source, incoming, key)
        if payload.exists():
            try:
                payload.rename(previous)
            except PermissionError as error:
                raise RuntimeError(f"{payload} is in use. Stop the flight that is using it, then prepare again.") from error
        try:
            incoming.rename(payload)
        except OSError:
            if previous.exists():
                previous.rename(payload)
            raise
        return digest
    finally:
        for folder in (incoming, previous):
            with suppress(OSError):
                controller.remove(folder)


def lookup(root, config, key, store=None):
    """Find the controller with this key. ``store`` is the shared folder, if there is one.

    Returns the receipt's controller record and an empty text, or None and why neither place had a usable controller.
    """
    payload = Path(root) / "out/controller" / config / "payload"
    found = dict(key=key, compile_count=0)
    try:
        return found | dict(manifest_sha256=manifest.verify(payload, key), origin="local", reason="inputs unchanged"), ""
    except (OSError, ValueError) as error:
        why = str(error)
    if store is None:
        return None, why
    try:
        digest = activate(Path(store) / "v1" / key, payload, key)
        return found | dict(manifest_sha256=digest, origin="shared", reason=f"found in the store; {why}"), ""
    except (OSError, ValueError) as error:
        return None, f"{why}; {error}"
