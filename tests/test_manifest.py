"""A controller payload can be activated only after every member has been checked."""

import hashlib
import json
from pathlib import PurePosixPath

import pytest

from build_fixtures import put


KEY = "f" * 64
FILES = {
    "bin/px4.exe": b"MZ-controller",
    "bin/cygwin1.dll": b"MZ-runtime",
    "bin/sh.exe": b"MZ-shell",
    "rootfs/etc/init.d-posix/rcS": b". px4-rc.mavlink\n",
    "rootfs/etc/init.d-posix/px4-rc.mavlink": b"mavlink start -n lo\n",
    "LICENSES/NOTICE": b"Example redistribution notice\n",
}


def payload(root):
    from uaviary import manifest

    for name, body in FILES.items():
        put(root, name, body)
    digest = manifest.create(root, KEY)
    assert digest == hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    return manifest, digest


def test_round_trip_has_exact_portable_inventory_including_startup_and_licenses(tmp_path):
    manifest, digest = payload(tmp_path)
    assert manifest.verify(tmp_path, KEY) == digest
    record = json.loads((tmp_path / "manifest.json").read_bytes())
    assert record["schema"] == 1
    assert record["controller_key"] == KEY
    assert sorted(item["path"] for item in record["files"]) == sorted(FILES)
    for item in record["files"]:
        path = PurePosixPath(item["path"])
        assert not path.is_absolute() and ".." not in path.parts
        data = FILES[item["path"]]
        assert item["size"] == len(data)
        assert item["kind"] == "file" and item["mode"]
        assert item["sha256"] == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("fault", ["missing", "equal-size change"])
def test_rejects_changed_bytes_in_any_payload_member(tmp_path, name, fault):
    manifest, _ = payload(tmp_path)
    path = tmp_path / name
    if fault == "missing":
        path.unlink()
    else:
        data = path.read_bytes()
        path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    with pytest.raises(ValueError) as exc:
        manifest.verify(tmp_path, KEY)
    assert name in str(exc.value).replace("\\", "/")


def test_rejects_extra_member_wrong_key_and_missing_manifest(tmp_path):
    manifest, _ = payload(tmp_path)
    with pytest.raises(ValueError):
        manifest.verify(tmp_path, "a" * 64)
    extra = put(tmp_path, "bin/unlisted", "extra")
    with pytest.raises(ValueError, match="unlisted"):
        manifest.verify(tmp_path, KEY)
    extra.unlink()
    (tmp_path / "manifest.json").unlink()
    with pytest.raises(ValueError, match="manifest"):
        manifest.verify(tmp_path, KEY)


@pytest.mark.parametrize("fault", [
    "truncated", "wrong schema", "duplicate key", "duplicate member", "case collision", "escape", "size", "mode",
    "kind is a list", "endless nesting",
])
def test_rejects_malformed_inventory(tmp_path, fault):
    manifest, _ = payload(tmp_path)
    path = tmp_path / "manifest.json"
    record = json.loads(path.read_bytes())
    first = record["files"][0]
    match fault:
        case "wrong schema":
            record["schema"] = 2
        case "duplicate member":
            record["files"].append(first.copy())
        case "case collision":
            record["files"].append(dict(first, path=first["path"].swapcase()))
        case "escape":
            first["path"] = "../outside"
        case "size":
            first["size"] += 1
        case "mode":
            first["mode"] = "invalid"
        case "kind is a list":
            first["kind"] = ["file"]
    data = json.dumps(record)
    if fault == "truncated":
        data = data[:-1]
    elif fault == "endless nesting":
        data = "[" * 200_000
    elif fault == "duplicate key":
        data = '{"schema": 1, ' + data[1:]
    path.write_bytes(data.encode())
    with pytest.raises(ValueError):
        manifest.verify(tmp_path, KEY)
