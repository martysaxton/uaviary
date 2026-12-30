"""Only effective controller inputs belong in the reuse key."""

import hashlib
import json

import pytest

from build_fixtures import commit, git, put, sources


TOOLS = {
    "moon": "2.6.10", "compiler": "g++ 14", "linker": "ld 2.4", "cmake": "3.31",
    "ninja": "1.12", "sdk": "1.0", "abi": "x86_64", "runtime": "3.6",
}


def checkout_and_key(tmp_path, monkeypatch):
    from uaviary import inputs

    def key(root, **changes):
        options = dict(config="development", platform="windows-x86_64", flags=["-O2"], tools=TOOLS.copy(), env={})
        record = inputs.capture(root, **(options | changes))
        assert record["schema"] == 1
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        assert root.resolve().as_posix() not in encoded.decode().replace("\\\\", "/")
        digest = inputs.controller_key(record)
        assert digest == hashlib.sha256(encoded).hexdigest()
        return digest

    return sources(tmp_path, monkeypatch), key


def test_equivalent_checkouts_and_output_locations_share_one_key(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    original = key(tree.root)
    for name, args in [("clone", ["clone", "--no-local", "."]), ("linked", ["worktree", "add", "--detach"])]:
        other = tmp_path / f"{name} elsewhere"
        git(tree.root, *args, str(other))
        git(other, "submodule", "update", "--init", "--recursive")
        assert key(other) == original
    for name in ("runs/session.log", "out/sample/receipt.json", ".moon/cache/state", ".venv/mutable"):
        put(tree.root, name, "output")
    assert key(tree.root, env={"UAVIARY_CONTROLLER_STORE": str(tmp_path / "store"),
                               "UAVIARY_REBUILD_CONTROLLER": "1"}) == original
    assert key(tree.root, env={"UAVIARY_CONTROLLER_STORE": "off", "UAVIARY_CONTROLLER_SYMBOLS": "strip"}) == original


def test_nested_git_and_working_tree_inputs_can_be_reverted(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    original = key(tree.root)
    nested = tree.nested
    for name in ("new.c", "calibration.inc"):
        path = put(nested, name, "unsigned x;\n")
        assert key(tree.root) != original
        path.unlink()
        assert key(tree.root) == original
    sensor = nested / "sensor.c"
    data = sensor.read_bytes()
    sensor.write_bytes(b"int m;\n")
    assert key(tree.root) != original
    git(nested, "add", "sensor.c")
    assert key(tree.root) != original
    git(nested, "restore", "--staged", "sensor.c")
    sensor.unlink()
    assert key(tree.root) != original
    sensor.write_bytes(data)
    assert key(tree.root) == original
    commit(nested, "New revision with identical source bytes")
    assert key(tree.root) != original
    git(nested, "switch", "--detach", tree.driver)
    assert key(tree.root) == original


def test_recipe_and_host_changes_are_distinguished(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    root = tree.root
    original = key(root)
    put(root, "unreal/Range/Range.uproject", '{"FileVersion":3}')
    put(root, "deps/airsim/host.cpp", "int host;\n")
    recipe = root / "moon.yml"
    data = recipe.read_bytes()
    recipe.write_bytes(data.replace(b"uaviary sample", b"uaviary sample --verbose"))
    assert key(root) == original
    recipe.write_bytes(data.replace(b"px4 development", b"px4 development --debug"))
    assert key(root) != original
    recipe.write_bytes(data)
    put(root, "uaviary/controller.py", "# Changed build flags\n")
    assert key(root) != original


def test_platform_toolchain_flags_and_environment_change_identity(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    root = tree.root
    original = key(root)
    for tool in TOOLS:
        assert key(root, tools=TOOLS | {tool: "different"}) != original, tool
    for change in (
        dict(config="shipping"), dict(platform="linux-x86_64"), dict(flags=["-O3"]),
        dict(env={"CXXFLAGS": "-DNEW_INPUT=1"}), dict(env={"UAVIARY_CONTROLLER_SYMBOLS": "keep"}),
    ):
        assert key(root, **change) != original, change
    with pytest.raises(ValueError):
        key(root, env={"UAVIARY_CONTROLLER_SYMBOLS": "unknown"})
