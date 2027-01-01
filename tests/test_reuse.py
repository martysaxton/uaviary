"""A finished flight controller is reused only while everything it was built from is the same.

Each test starts from a checkout that has built its controller with a shared store. A stand-in for PX4's compiler writes down
what it was given, so a controller that does not belong to the current source shows itself by its contents, not only its key.
"""

from contextlib import chdir
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil

import pytest

from build_fixtures import commit, git, put, sources


PROJECT = Path(__file__).resolve().parents[1]
PX4 = "deps/px4"
DRIVER = "deps/px4/lib/driver"
TOOLS = {"compiler": "gcc 14.2", "linker": "ld 2.44", "cmake": "3.31", "abi": "x86_64", "runtime": "3.6", "sdk": "10.0",
         "moon": "2.6.10"}
HITS = ("local", "shared")


def source_files(folder):
    """{path: contents} of a source tree as a compiler would find it."""
    found = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder)
        if ".git" in name.parts or name.parts[0] == "build":
            continue
        if path.is_symlink():
            found[name.as_posix()] = "link to " + os.readlink(path).replace("\\", "/")
        elif path.is_file():
            runs = os.name != "nt" and bool(path.stat().st_mode & 0o100)
            found[name.as_posix()] = f"{hashlib.sha256(path.read_bytes()).hexdigest()} {runs}"
    return found


class Compiler:
    """Takes the place of PX4's build. The program it makes is a description of what it was made from."""

    def __init__(self):
        self.tools, self.runs, self.meanwhile = dict(TOOLS), 0, None

    def identify(self, folder):
        return dict(self.tools)

    def compile(self, work, env, symbols):
        self.runs += 1
        made = self.describe(work / "source", env, symbols)
        if self.meanwhile:
            meanwhile, self.meanwhile = self.meanwhile, None
            meanwhile()
        staged = work / "staged"
        shutil.rmtree(staged, ignore_errors=True)
        put(staged, "bin/px4.exe", json.dumps(made)).chmod(0o755)
        put(staged, "rootfs/etc/init.d-posix/rcS", "mavlink start\n")
        put(staged, "LICENSES/NOTICE", "Notice\n")
        if os.name != "nt":
            (staged / "bin/px4-commander").symlink_to("px4.exe")
        return staged, len(made["files"])

    def describe(self, source, env, symbols):
        return dict(files=source_files(source), env=env, symbols=symbols, tools=dict(self.tools))

    def install(self, monkeypatch):
        from uaviary import controller, inputs

        for name in {*inputs.build_environment(os.environ), *(name for name in os.environ if name.startswith("UAVIARY_"))}:
            monkeypatch.delenv(name)
        monkeypatch.setenv("UAVIARY_CONTROLLER_STORE", "off")       # Without a choice, it would be the user's real store.
        monkeypatch.setattr(controller, "tools", self.identify)
        monkeypatch.setattr(controller, "compile", self.compile)


@dataclass
class Made:
    key: str
    origin: str
    program: dict


class Workshop:
    """Checkouts that share one store."""

    def __init__(self, folder, monkeypatch, tree):
        self.folder, self.monkeypatch, self.tree = folder, monkeypatch, tree
        self.store, self.compiler = folder / "store", Compiler()
        self.compiler.install(monkeypatch)

    def step(self, root, config="development"):
        from uaviary.__main__ import main

        self.monkeypatch.setenv("UAVIARY_CONTROLLER_STORE", str(self.store))
        with chdir(root):
            return main(["px4", config])

    def prepare(self, root, config="development"):
        """Ask for the controller and check that what comes back belongs to the checkout as it is now."""
        before = self.compiler.runs
        assert self.step(root, config) == 0
        made, count = self.read(root, config)
        compiled = self.compiler.runs - before
        if made.origin == "built":
            assert compiled and count > 0
        else:
            assert made.origin in HITS and not compiled and count == 0
        return made

    def read(self, root, config="development"):
        """The checkout's controller and its compiler count, once it proves to be made from the current source."""
        from uaviary import inputs, manifest

        out = root / "out/controller" / config
        record = json.loads((out / "result.json").read_bytes())
        assert manifest.verify(out / "payload", record["key"]) == record["manifest_sha256"]
        assert record["reason"]
        program = json.loads((out / "payload/bin/px4.exe").read_bytes())
        assert program == self.compiler.describe(root / PX4, inputs.build_environment(os.environ), inputs.symbols(os.environ)), \
            f"The {record['origin']} controller was made from something else"
        return Made(record["key"], record["origin"], program), record["compile_count"]

    def refuse(self, root, capsys):
        """Ask for a controller that cannot be made. Returns the explanation."""
        capsys.readouterr()
        before = self.compiler.runs
        assert self.step(root) == 3
        assert self.compiler.runs == before
        assert not (root / "out/controller/development/result.json").exists()
        return capsys.readouterr().err.replace("\\", "/")

    def entries(self):
        """The finished controllers other checkouts can find."""
        return {path.name for path in self.store.glob("v1/*") if (path / "manifest.json").is_file()}

    def restore(self, root, folder):
        """Return one repository of a checkout to the commit it started from."""
        folder = root / folder
        git(folder, "read-tree", "--empty")     # also forgets what Git was told to ignore
        git(folder, "reset", "--quiet", "--hard", {DRIVER: self.tree.driver, PX4: self.tree.px4}.get(
            folder.relative_to(root).as_posix(), "HEAD"))
        git(folder, "clean", "-fdq" if folder == root else "-fdxq")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """One checkout with a finished controller, and the store it was shared through. Tests work on copies."""
    folder = tmp_path_factory.mktemp("built")
    with pytest.MonkeyPatch.context() as monkeypatch:
        tree = sources(folder, monkeypatch)
        for name in ("moon.yml", ".moon/workspace.yml"):
            put(tree.root, name, (PROJECT / name).read_bytes())
        commit(tree.root, "Use the project's own tasks")
        with pytest.MonkeyPatch.context() as during:
            made = Workshop(folder, during, tree).prepare(tree.root)
        assert made.origin == "built"
        for hooks in [*tree.root.rglob("hooks")]:      # Git's examples, which would only slow down every copy
            shutil.rmtree(hooks)
        yield folder, tree, made


@pytest.fixture
def shop(built, tmp_path, monkeypatch):
    folder, tree, made = built
    if (folder / "store").is_dir():
        shutil.copytree(folder / "store", tmp_path / "store", symlinks=True)
    workshop = Workshop(tmp_path, monkeypatch, tree)
    workshop.original = made
    return workshop


def checkout(shop, name, *, finished=True):
    """Another independent checkout, with or without the controller that the first one built."""
    leave = None if finished else shutil.ignore_patterns("out")
    return shutil.copytree(shop.tree.root, shop.folder / name, symlinks=True, ignore=leave)


def expect_hit(shop, root, *origins):
    made = shop.prepare(root)
    assert made.origin in (origins or HITS), "The same inputs were compiled again"
    assert (made.key, made.program) == (shop.original.key, shop.original.program)
    return made


def link(folder, name, target):
    """A link inside a source tree. Windows often forbids them. Git then checks out a small file that names the target."""
    path = folder / name
    path.unlink(missing_ok=True)
    try:
        path.symlink_to(target)
    except OSError:
        put(folder, name, target)
        blob = git(folder, "hash-object", "-w", name)
        git(folder, "update-index", "--add", "--cacheinfo", f"120000,{blob},{name}")


# Two checkouts

@pytest.mark.parametrize("kind", ["clone", "worktree"])
def test_a_second_checkout_uses_the_first_ones_controller(shop, kind):
    first, second = checkout(shop, "first"), shop.folder / "second"
    git(first, *(["clone", "--quiet", "--no-local", "."] if kind == "clone" else ["worktree", "add", "--detach"]), str(second))
    git(second, "submodule", "update", "--init", "--recursive")
    assert shop.entries() == {shop.original.key}, "The first build was not published"
    expect_hit(shop, second, "shared")
    expect_hit(shop, second, "local")

    # An edit in one is built there, stays out of the other and is shared when the other makes the same edit.
    put(second / DRIVER, "new.c", "int added;\n")
    changed = shop.prepare(second)
    assert changed.origin == "built" and changed.key != shop.original.key
    expect_hit(shop, first, "local")
    put(first / DRIVER, "new.c", "int added;\n")
    same = shop.prepare(first)
    assert (same.origin, same.key) == ("shared", changed.key)
    (second / DRIVER / "new.c").unlink()
    expect_hit(shop, second)


def test_moving_a_checkout_or_the_store_changes_nothing(shop):
    moved = shop.folder / "another/place"
    moved.parent.mkdir()
    checkout(shop, "first").rename(moved)
    expect_hit(shop, moved, "local")
    assert shop.store.is_dir(), "The first build was not published"
    shop.store = shop.store.rename(shop.folder / "another/store")
    expect_hit(shop, moved, "local")
    expect_hit(shop, checkout(shop, "second", finished=False), "shared")


# Changes that need another controller

def edit(root):
    put(root / DRIVER, "sensor.c", "int m;\n")


def staged_edit(root):
    edit(root)
    git(root / DRIVER, "add", "sensor.c")


def hidden_edit(root):
    """Git is told not to look, and the file keeps its size and time."""
    file = root / DRIVER / "sensor.c"
    before = file.stat()
    git(root / DRIVER, "update-index", "--assume-unchanged", "sensor.c")
    edit(root)
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert file.stat().st_size == before.st_size and not git(root / DRIVER, "status", "--porcelain")


def nested_commit(root):
    edit(root)
    commit(root / DRIVER, "Change the driver")


def executable(root):
    (root / DRIVER / "sensor.c").chmod(0o755)
    git(root / DRIVER, "update-index", "--chmod=+x", "sensor.c")       # the only place Windows can record it


def tasks(old, new):
    def change(root):
        text = (root / "moon.yml").read_text(encoding="utf-8")
        assert old in text
        put(root, "moon.yml", text.replace(old, new, 1))
    return change


DRIVER_CHANGES = {
    "nested commit": nested_commit,
    "nested commit with the same files": lambda root: commit(root / DRIVER, "Nothing new"),
    "unstaged edit": edit,
    "staged edit": staged_edit,
    "edit that Git does not show": hidden_edit,
    "untracked file": lambda root: put(root / DRIVER, "new.c", "int added;\n"),
    "ignored file": lambda root: put(root / DRIVER, "calibration.inc", "#define GAIN 2\n"),
    "file in a nested folder named build": lambda root: put(root / DRIVER, "build/table.c", "int table;\n"),
    "deleted file": lambda root: (root / DRIVER / "sensor.c").unlink(),
    "staged deletion": lambda root: git(root / DRIVER, "rm", "--quiet", "sensor.c"),
    "renamed file": lambda root: (root / DRIVER / "sensor.c").rename(root / DRIVER / "gyro.c"),
    "executable file": executable,
}
PX4_CHANGES = {
    "PX4 commit with the same files": lambda root: commit(root / PX4, "Nothing new"),
    "patch that PX4's build applies": lambda root: put(root / PX4, "patches/driver.patch", "--- a/sensor.c\n+++ b/sensor.c\n"),
}
RECIPE_CHANGES = {
    "build steps": lambda root: put(root, "uaviary/controller.py", "# Another recipe\n"),
    "licence collection": lambda root: put(root, "uaviary/notices.py", "# Another recipe\n"),
    "task command": tasks("uaviary px4 development", "uaviary px4 development --debug"),
    "task environment": tasks("uaviary px4 development\n", "uaviary px4 development\n    env:\n      CXXFLAGS: -O3\n"),
    "environment of every task": tasks("tasks:\n", "env:\n  CXXFLAGS: -O3\n\ntasks:\n"),
    # moon merges this file into every project's tasks.
    "environment from the workspace": lambda root: put(
        root, ".moon/tasks/all.yml", "tasks:\n  px4-development:\n    env:\n      CXXFLAGS: -O3\n"),
}


@pytest.mark.parametrize("folder, change", [
    pytest.param(folder, change, id=name)
    for folder, changes in ((DRIVER, DRIVER_CHANGES), (PX4, PX4_CHANGES), ("", RECIPE_CHANGES))
    for name, change in changes.items()])
def test_a_changed_input_is_built_and_undoing_it_is_not(shop, folder, change):
    root = checkout(shop, "first")
    change(root)
    made = shop.prepare(root)
    assert made.origin == "built" and made.key != shop.original.key
    shop.restore(root, folder)
    expect_hit(shop, root)


def test_every_setting_and_tool_version_has_its_own_controller(shop):
    from uaviary import controller

    root, monkeypatch = checkout(shop, "first"), shop.monkeypatch
    seen = {shop.original.key: "the original"}

    def expect_build(name, config="development"):
        made = shop.prepare(root, config)
        assert made.origin == "built" and made.key not in seen, f"{name} gave the controller for {seen.get(made.key)}"
        seen[made.key] = name

    expect_build("shipping", "shipping")
    for name, value in (("UAVIARY_CONTROLLER_SYMBOLS", "keep"), ("CXXFLAGS", "-DNEW_INPUT=1"), ("PX4_CONFIG", "other"),
                        ("CMAKE_BUILD_TYPE", "Debug")):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            expect_build(name)
    with monkeypatch.context() as patch:
        patch.setattr(controller, "FLAGS", [*controller.FLAGS, "EXTRA=1"])
        expect_build("build flags")
    with monkeypatch.context() as patch:
        patch.setattr(controller.platform, "machine", lambda: "another-machine")
        expect_build("architecture")
    for name in TOOLS:
        shop.compiler.tools = TOOLS | {name: "another version"}
        expect_build(name)
    shop.compiler.tools = dict(TOOLS)
    expect_hit(shop, root)


def test_links_count_by_where_they_point(shop):
    root = checkout(shop, "first")
    driver = root / DRIVER
    put(driver, "twin.c", (driver / "sensor.c").read_bytes())
    keys = {shop.original.key}
    # The compiler would read the same text through all three.
    for change in (lambda: put(driver, "alias.c", (driver / "sensor.c").read_bytes()),
                   lambda: link(driver, "alias.c", "sensor.c"),
                   lambda: link(driver, "alias.c", "twin.c")):
        change()
        made = shop.prepare(root)
        assert made.origin == "built" and made.key not in keys
        keys.add(made.key)
    shop.restore(root, DRIVER)
    expect_hit(shop, root)


# Inputs that cannot be trusted

def test_a_link_out_of_the_source_is_refused(shop, capsys):
    root, outside = checkout(shop, "first"), shop.folder / "outside"
    put(outside, "secret.c", "int secret;\n")
    escape = root / DRIVER / "escape"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(escape))       # needs no special rights, unlike a symbolic link
    else:
        escape.symlink_to(outside)
    published = shop.entries()
    assert "lib/driver/escape" in shop.refuse(root, capsys)
    assert shop.entries() == published
    escape.rmdir() if os.name == "nt" else escape.unlink()
    expect_hit(shop, root)


def test_a_missing_nested_dependency_is_refused(shop, capsys):
    root = checkout(shop, "first")
    away = (root / DRIVER).rename(shop.folder / "away")
    (root / DRIVER).mkdir()
    published = shop.entries()
    assert "lib/driver" in shop.refuse(root, capsys)
    assert shop.entries() == published
    (root / DRIVER).rmdir()
    away.rename(root / DRIVER)
    expect_hit(shop, root)


def test_nothing_is_reused_while_a_tool_cannot_be_identified(shop):
    """Two unknown versions look alike but may differ."""
    root, second = checkout(shop, "first"), checkout(shop, "second", finished=False)
    published = shop.entries()
    for tool, unknown, places in (("compiler", "", (root, root, second)), ("moon", "none", (root, second))):
        shop.compiler.tools = TOOLS | {tool: unknown}
        for place in places:
            assert shop.prepare(place).origin == "built"
    assert shop.entries() == published
    shop.compiler.tools = dict(TOOLS)
    expect_hit(shop, root)


def test_each_result_says_where_it_came_from_and_why(shop, capsys):
    root = checkout(shop, "first", finished=False)

    def said(root=root):
        capsys.readouterr()
        shop.prepare(root)
        reason = json.loads((root / "out/controller/development/result.json").read_bytes())["reason"]
        return capsys.readouterr().out.splitlines(), reason

    lines, reason = said()
    assert lines == [f"Flight controller: copied from the store in {shop.store}, nothing compiled"]
    assert reason == "found in the store; this checkout's controller is missing"
    lines, reason = said()
    assert lines == ["Flight controller: reused from this checkout, nothing compiled"] and reason == "inputs unchanged"
    edit(root)
    lines, reason = said()
    count = shop.read(root)[1]
    assert lines == [f"Flight controller: built from source, {count} files compiled ({reason})"]
    assert reason == ("this checkout's controller was built from different source, tools or settings; "
                      "the store's controller is missing; added to the store")

    with shop.monkeypatch.context() as patch:
        patch.setenv("UAVIARY_REBUILD_CONTROLLER", "1")
        lines, reason = said()
    assert lines == [f"Flight controller: built from source, {count} files compiled ({reason})"]
    assert reason == "a rebuild was requested"
    for value in ("", "0"):
        with shop.monkeypatch.context() as patch:
            patch.setenv("UAVIARY_REBUILD_CONTROLLER", value)
            assert said()[1] == "inputs unchanged"

    shop.compiler.tools["compiler"] = ""
    for _ in range(2):      # The same inputs as far as anyone can tell, but that is not known.
        lines, reason = said()
        assert len(lines) == 1 and "built from source" in lines[0]
        assert "compiler" in reason and "unchanged" not in reason
    shop.compiler.tools = dict(TOOLS)

    shop.store = put(shop.folder, "a file", "not a folder")
    lines, reason = said()
    assert "the store was not used: " in reason
    assert len(lines) == 2 and lines[0].startswith("Flight controller: built from source")
    assert lines[1].startswith(f"The store in {shop.store} was not used")
    shop.store = "off"
    shutil.rmtree(root / "out")
    lines, reason = said()
    assert len(lines) == 1 and reason == "this checkout's controller is missing"


def test_px4_is_read_once_for_a_hit_and_twice_for_a_build(shop):
    from uaviary import inputs

    root, real, looks = checkout(shop, "first"), inputs.inventory, []
    shop.monkeypatch.setattr(inputs, "inventory", lambda *arguments: looks.append(arguments) or real(*arguments))
    expect_hit(shop, root)
    assert len(looks) == 1
    edit(root)
    looks.clear()
    shop.prepare(root)
    assert len(looks) == 2


# Changes while a build runs

@pytest.mark.parametrize("late", ["source", "task", "tool"])
def test_a_change_during_a_build_never_leaves_a_mismatched_controller(shop, late):
    root = checkout(shop, "first")
    put(root / DRIVER, "new.c", "int early;\n")

    def change():
        if late == "source":
            put(root / DRIVER, "new.c", "int later;\n")
        elif late == "task":
            tasks("uaviary px4 development", "uaviary px4 development --debug")(root)
        else:
            shop.compiler.tools["compiler"] = "gcc 15.1"

    published = shop.entries()
    shop.compiler.meanwhile = change
    if shop.step(root) != 0:        # Starting again with the new inputs and giving up are both allowed.
        assert not (root / "out/controller/development/result.json").exists()
        assert shop.entries() == published
    later = shop.prepare(root)

    # What was compiled before the change was thrown away, so these inputs still need a build.
    shop.restore(root, "")
    shop.compiler.tools = dict(TOOLS)
    put(root / DRIVER, "new.c", "int early;\n")
    early = shop.prepare(root)
    assert early.origin == "built" and len({early.key, later.key, shop.original.key}) == 3
    (root / DRIVER / "new.c").unlink()
    expect_hit(shop, root)


def test_an_edit_that_is_undone_before_the_build_ends_is_not_kept(shop):
    """The inputs look the same before and after, but the compiler was given something else."""
    from uaviary import inputs

    root, real = checkout(shop, "first"), inputs.inventory
    for moment in (1, 2):       # the edit is made just after this look at the source
        wanted, looks = f"int wanted_{moment};\n", []
        put(root / DRIVER, "new.c", wanted)

        def inventory(*arguments):
            found = real(*arguments)
            looks.append(found)
            if len(looks) == moment:
                put(root / DRIVER, "new.c", "int passing;\n")
            return found

        with shop.monkeypatch.context() as patch:
            patch.setattr(inputs, "inventory", inventory)
            shop.compiler.meanwhile = lambda: put(root / DRIVER, "new.c", wanted)
            status = shop.step(root)
        shop.compiler.meanwhile = None
        put(root / DRIVER, "new.c", wanted)
        if status == 0:
            shop.read(root)
        shop.prepare(root)
    second = checkout(shop, "second", finished=False)
    put(second / DRIVER, "new.c", wanted)
    assert shop.prepare(second).origin == "shared", "The same inputs were compiled again"


# Changes that do not matter

def host_files(root):
    for name in ("unreal/Range/Range.uproject", "uaviary/flight.py", "samples/one/track.csv", "README.md", "examples/flight.py"):
        put(root, name, "changed\n")
    put(root, "deps/airsim/host.cpp", "int host;\n")
    commit(root / "deps/airsim", "Change the simulator")


def other_tasks(root):
    tasks("uaviary sample\n", "uaviary sample --verbose\n")(root)
    tasks("uaviary px4 shipping", "uaviary px4 shipping --debug")(root)
    tasks("tasks:\n", "# A remark\ntasks:\n  extra:\n    command: git --version\n")(root)


def generated_files(root):
    for name in ("out/sample/receipt.json", "runs/first/flight.log", ".venv/pyvenv.cfg", ".moon/cache/state.json",
                 "deps/px4/build/object.o"):
        put(root, name, "output\n")


@pytest.mark.parametrize("change", [host_files, other_tasks, generated_files])
def test_changes_outside_the_controller_do_not_rebuild_it(shop, change):
    for name, finished, origin in (("first", True, "local"), ("second", False, "shared")):
        root = checkout(shop, name, finished=finished)
        change(root)
        expect_hit(shop, root, origin)


def test_unrelated_settings_and_the_default_spelled_out_do_not_rebuild_it(shop):
    shop.monkeypatch.setenv("EDITOR", "another")
    shop.monkeypatch.setenv("UAVIARY_CONTROLLER_SYMBOLS", "strip")
    expect_hit(shop, checkout(shop, "first"), "local")
    expect_hit(shop, checkout(shop, "second", finished=False), "shared")
