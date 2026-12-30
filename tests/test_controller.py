"""The private copy PX4 is built from follows the checkout without disturbing what is already compiled."""

import os
import subprocess

from build_fixtures import git, put, sources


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
