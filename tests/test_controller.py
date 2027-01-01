"""The private copy PX4 is built from follows the checkout without disturbing what is already compiled."""

import os
import subprocess

import pytest

from build_fixtures import git, put, sources
from test_reuse import TOOLS, Compiler


def test_snapshot_follows_edits_and_keeps_unchanged_files(tmp_path, monkeypatch):
    from uaviary import controller, inputs

    tree = sources(tmp_path, monkeypatch)
    px4, copy = tree.root / "deps/px4", tmp_path / "copy"
    before = git(tree.nested, "status", "--porcelain")

    def refresh():
        controller.snapshot(px4, copy, inputs.inventory(px4, {"build"}))

    refresh()
    makefile, sensor = copy / "Makefile", copy / "lib/driver/sensor.c"
    assert sensor.read_bytes() == (tree.nested / "sensor.c").read_bytes()
    assert git(copy, "rev-parse", "--verify", "HEAD") == tree.px4
    assert git(copy / "lib/driver", "rev-parse", "--verify", "HEAD") == tree.driver
    put(copy, "build/object.o", "compiled")
    kept = makefile.stat().st_mtime_ns

    put(tree.nested, "sensor.c", "int m;\n")
    added = put(tree.nested, "new.c", "int added;\n")
    refresh()
    assert sensor.read_text() == "int m;\n" and (copy / "lib/driver/new.c").is_file()
    assert makefile.stat().st_mtime_ns == kept
    assert (copy / "build/object.o").is_file()

    added.unlink()
    makefile.write_text("changed by a build")
    git(tree.nested, "restore", "sensor.c")
    refresh()
    assert not (copy / "lib/driver/new.c").exists()
    assert makefile.read_text() == "all:\n" and sensor.read_text() == "int n;\n"
    assert git(tree.nested, "status", "--porcelain") == before


def test_counts_only_compiler_runs(tmp_path):
    from uaviary import controller

    log = tmp_path / "compiles.txt"
    script = put(tmp_path, "gcc", controller.COMPILER.format(shell="/bin/sh", name="true"))
    for arguments in (["-c", "a.c"], ["a.o", "-o", "a"], ["-O2", "-c", "b.c"]):
        done = subprocess.run(["sh", str(script), *arguments], env=os.environ | {"UAVIARY_COMPILES": log.as_posix()})
        assert done.returncode == 0
    assert len(log.read_text().splitlines()) == 2

    # Through ccache, only a compiler that is called directly is counted here. The others count themselves.
    ccache = put(tmp_path, "ccache", controller.CCACHE.format(shell="/bin/sh"))
    for arguments in (["/usr/bin/true", "-c", "a.c"], ["/usr/bin/true", "a.o"], ["true", "-c", "a.c"]):
        subprocess.run(["sh", str(ccache), *arguments], check=True, env=os.environ | {"UAVIARY_COMPILES": log.as_posix()})
    assert len(log.read_text().splitlines()) == 3


def test_a_tool_that_does_not_answer_has_no_version(tmp_path, monkeypatch):
    from uaviary import controller, prereqs

    if os.name == "nt" and not prereqs.cygwin_root():
        pytest.skip("Needs Cygwin")
    known = controller.tools(tmp_path)
    assert all(known.values())
    monkeypatch.setattr(controller, "TOOLS", "cmake() { echo broken; return 1; }\n" + controller.TOOLS)
    assert controller.tools(tmp_path) == known | {"cmake": ""}
    monkeypatch.setattr(controller, "TOOLS", "python3() { return 127; }\n" + controller.TOOLS)
    assert controller.tools(tmp_path)["python"] == ""


@pytest.fixture
def workshop(tmp_path, monkeypatch):
    """A checkout, a stand-in for the compiler and a function that builds."""
    from uaviary import controller

    tree, compiler = sources(tmp_path, monkeypatch), Compiler()
    compiler.install(monkeypatch)
    return tree, compiler, lambda: controller.build(tree.root, "development")


def test_a_build_uses_the_source_its_key_was_made_from(workshop, monkeypatch):
    from uaviary import inputs

    tree, compiler, build = workshop
    real, looks = inputs.inventory, []

    def inventory(*arguments):
        found = real(*arguments)
        looks.append(found)
        if len(looks) == 1:
            put(tree.nested, "sensor.c", "int passing;\n")
        return found

    monkeypatch.setattr(inputs, "inventory", inventory)
    compiler.meanwhile = lambda: put(tree.nested, "sensor.c", "int n;\n")      # undone before the last look
    with pytest.raises(RuntimeError, match="sensor.c changed"):
        build()
    assert not (tree.root / "out/controller/development/payload").exists()


@pytest.mark.parametrize("late", ["source", "tool", "link"])
def test_what_was_built_from_changed_inputs_is_thrown_away(workshop, late):
    tree, compiler, build = workshop
    work = tree.root / "out/controller/development"

    def change():
        if late == "source":
            put(tree.nested, "sensor.c", "int later;\n")
        elif late == "tool":
            compiler.tools["compiler"] = "gcc 15.1"
        else:
            (tree.nested / ".git").rename(tree.nested / "git")      # The inputs cannot even be read any more.

    compiler.meanwhile = change
    with pytest.raises(RuntimeError):
        build()
    assert not (work / "staged").exists() and not (work / "payload").exists()

    # Object files stay useful after an edit, but not when some may come from another compiler.
    if late != "link":
        compiled = put(work, "source/build/old.o", "compiled")
        compiler.tools = dict(TOOLS)
        build()
        assert compiled.exists() == (late == "source")


def test_nothing_compiled_is_kept_when_a_file_is_new_or_gone(workshop):
    """PX4's build lists some folders only the first time."""
    tree, _, build = workshop
    build()
    for change in (lambda: put(tree.nested, "new.yaml", "gain: 2\n"), lambda: (tree.nested / "new.yaml").unlink()):
        compiled = put(tree.root, "out/controller/development/source/build/old.o", "compiled")
        build()
        assert compiled.exists()
        change()
        build()
        assert not compiled.exists()


def test_nothing_compiled_is_kept_while_a_tool_is_unknown(workshop):
    tree, compiler, build = workshop
    compiler.tools["compiler"] = ""
    build()
    compiled = put(tree.root, "out/controller/development/source/build/old.o", "compiled")
    build()
    assert not compiled.exists()
