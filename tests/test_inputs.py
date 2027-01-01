"""Only effective controller inputs belong in the reuse key."""

import hashlib
import json
import os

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
    put(root, "uaviary/licenses/part.txt", "Terms that go with the controller\n")
    assert key(root) != original
    (root / "uaviary/licenses/part.txt").unlink()
    assert key(root) == original
    put(root, "uaviary/controller.py", "# Changed build flags\n")
    assert key(root) != original


def test_the_task_is_the_one_moon_runs_in_the_active_workspace(tmp_path, monkeypatch):
    """moon merges a workspace's shared tasks into the project's own. A host project brings its own workspace."""
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    original = key(tree.root)
    recipe = tree.root / "moon.yml"
    recipe.write_text("# A remark\n" + recipe.read_text().replace("command: python -m uaviary px4 development",
                                                                 'command: "python -m uaviary px4 development"'))
    assert key(tree.root) == original

    host = tmp_path / "host"
    put(host, "moon.yml", "tasks:\n  game:\n    command: git --version\n    deps: ['uaviary:px4-development']\n")
    put(host, ".moon/workspace.yml", "projects:\n  game: .\n  uaviary: deps/uaviary\n")
    git(host, "init", "-q")
    (host / "deps").mkdir()
    nested = tree.root.rename(host / "deps/uaviary")
    for active in (nested, host):
        monkeypatch.setenv("MOON_WORKSPACE_ROOT", str(active))      # as moon does for the steps it runs
        assert key(nested) == original
        shared = active / ".moon/tasks/all.yml"
        put(active, ".moon/tasks/all.yml", "tasks:\n  other:\n    command: git --version\n    env:\n      CXXFLAGS: -O3\n")
        assert key(nested) == original
        for change in ("env:\n  CXXFLAGS: -O3\n", "tasks:\n  px4-development:\n    args: --debug\n"):
            shared.write_text(change)
            assert key(nested) != original, change
        if active == nested:        # Only the active workspace counts.
            monkeypatch.setenv("MOON_WORKSPACE_ROOT", str(host))
            assert key(nested) == original
        shared.unlink()


def test_a_build_with_something_unknown_in_it_is_recognized(tmp_path, monkeypatch):
    from uaviary import inputs

    tree = sources(tmp_path, monkeypatch)

    def unknown(tools=TOOLS, env={}):
        return inputs.unknown(inputs.capture(tree.root, config="development", platform="test", flags=[], tools=tools, env=env))

    assert unknown(env={"CXXFLAGS": "-O2 -DNEW=1", "CMAKE_BUILD_TYPE": "Debug", "EDITOR": "/usr/bin/vi"}) == []
    assert unknown(TOOLS | {"compiler": ""}) == ["compiler"]
    assert unknown(TOOLS | {"linker": " ", "sdk": "none"}) == ["linker", "sdk"]
    # The key covers where these point, not what is there.
    for name, value in (("CPATH", "/opt/include"), ("EXTERNAL_MODULES_LOCATION", "C:\\modules"), ("CXXFLAGS", "@flags.txt")):
        assert unknown(env={name: value}) == [name]
    with monkeypatch.context() as patch:
        patch.setenv("PATH", str(tmp_path / "nothing"))
        patch.setattr(inputs, "inventory", lambda *_: dict(commits={}, files=[]))       # needs Git
        assert unknown() == ["moon task px4-development"]
    put(tree.root, "moon.yml", "tasks: [")
    assert unknown() == ["moon task px4-development"]


def test_a_missing_source_tree_is_an_error(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    px4 = (tree.root / "deps/px4").rename(tmp_path / "away")
    (tree.root / "deps/px4").mkdir()        # Git leaves an empty folder here and answers for the repository around it.
    with pytest.raises(RuntimeError, match="px4 is missing"):
        key(tree.root)
    (tree.root / "deps/px4").rmdir()
    px4.rename(tree.root / "deps/px4")
    key(tree.root)


def test_links_must_mean_the_same_in_every_checkout(tmp_path, monkeypatch):
    tree, key = checkout_and_key(tmp_path, monkeypatch)
    alias = tree.nested / "alias"
    try:
        (tree.nested / "up").symlink_to("../..")
    except OSError:
        pytest.skip("This account may not make links")
    for target, allowed in (
        ("sensor.c", True), ("../../Makefile", True),
        (str(tree.nested / "sensor.c"), False), ("../../../airsim/LICENSE", False),
        ("../../../px4/Makefile", False),       # leaves and comes back by a name that a copy does not have
        ("up/../airsim/LICENSE", False),        # leaves through another link
    ):
        alias.symlink_to(target)
        if allowed:
            key(tree.root)
        else:
            with pytest.raises(ValueError, match="lib/driver/alias.*relative"):
                key(tree.root)
        alias.unlink()


@pytest.mark.skipif(os.name != "nt", reason="Only Windows has junctions")
def test_a_junction_is_refused_because_it_is_never_relative(tmp_path, monkeypatch):
    import _winapi

    tree, key = checkout_and_key(tmp_path, monkeypatch)
    put(tree.nested, "folder/part.c", "int part;\n")
    _winapi.CreateJunction(str(tree.nested / "folder"), str(tree.nested / "alias"))
    with pytest.raises(ValueError, match="lib/driver/alias.*relative"):
        key(tree.root)
