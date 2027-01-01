"""Exercise the public build graph independently from source, receipt and compiler checks."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from build_fixtures import commit, git, put, sources


PROJECT = Path(__file__).resolve().parents[1]

# Run the real project tasks against this recorder instead of starting native toolchains.
# Each step gets its own file, so parallel native steps never contend for the same log.
RECORDER = """
import json, os, pathlib, sys, time

name = os.environ['MOON_TASK_ID']
folder = pathlib.Path(os.environ['TRACE_FOLDER'])
event = dict(name=name, start=time.monotonic_ns(), args=sys.argv[1:])
failed = name == os.environ.get('FAIL_STEP')
if failed:
    print('Failed component ' + name + ', repair the inputs and retry', file=sys.stderr)
event.update(finish=time.monotonic_ns(), result=3 if failed else 0)
(folder / (name + '.json')).write_text(json.dumps(event))
sys.exit(event['result'])
"""


def graph_fixture(tmp_path):
    root = tmp_path / "uaviary"
    root.mkdir()
    for name in (".moon/workspace.yml", "moon.yml"):
        if (PROJECT / name).is_file():
            put(root, name, (PROJECT / name).read_bytes())
    put(root, "uaviary/__main__.py", RECORDER)
    put(root, "uaviary/prereqs.py", RECORDER)
    put(root, "pyproject.toml", '[project]\nname="uaviary"\nversion="0.0.0"\nrequires-python="==3.12.*"\n')
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MOON_", "UV_", "UAVIARY_"))
           and k not in {"VIRTUAL_ENV", "PYTHONPATH", "FAIL_STEP"}}
    env.update(MOON_OFFLINE="true", MOON_COLOR="0", MOON_VERSION_CHECK="false", UV_OFFLINE="1",
               UV_PYTHON=sys.executable, UV_PYTHON_DOWNLOADS="never", UAVIARY_CONTROLLER_STORE="off")
    subprocess.run(["uv", "lock", "--offline"], cwd=root, env=env, check=True, capture_output=True, timeout=30)
    return root, env


def run_graph(workspace, target, attempt, fail=""):
    root, env = workspace
    folder = root.parent / attempt
    folder.mkdir()
    result = subprocess.run(
        ["moon", "run", "uaviary:" + target], cwd=root, timeout=60, text=True,
        env=env | {"TRACE_FOLDER": str(folder), "FAIL_STEP": fail},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    return result, {path.stem: json.loads(path.read_bytes()) for path in folder.glob("*.json")}


@pytest.mark.parametrize("target", ["runtime-development", "runtime-shipping", "sample"])
def test_each_request_runs_checks_then_both_native_steps_then_assembly(tmp_path, target):
    workspace = graph_fixture(tmp_path)
    config = "development" if target == "sample" else target.removeprefix("runtime-")
    runtime = f"runtime-{config}"
    native = [f"px4-{config}", f"airsim-{config}"]
    # Always make both requests, even if a cold workspace cannot start.
    runs = [run_graph(workspace, target, attempt) for attempt in ("cold", "warm")]
    for result, events in runs:
        assert result.returncode == 0, result.stdout
        assert set(events) == {"prereqs", "verify", *native, runtime, target}
        assert events["prereqs"]["finish"] <= events["verify"]["start"]
        for task in native:
            assert events["verify"]["finish"] <= events[task]["start"]
            assert events[task]["finish"] <= events[runtime]["start"]
        if target == "sample":
            assert events[runtime]["finish"] <= events["sample"]["start"]
        assert all(event["result"] == 0 for event in events.values())
    # A second run alone cannot catch an accidentally cached task when an input also changed.
    root, env = workspace
    edges = {"prereqs": [], "verify": ["prereqs"], runtime: native, **{task: ["verify"] for task in native}}
    if target == "sample":
        edges["sample"] = [runtime]
    for task, direct in edges.items():
        raw = subprocess.check_output(["moon", "task", f"uaviary:{task}", "--json"], cwd=root, env=env, timeout=30)
        definition = json.loads(raw)
        assert definition["options"]["cache"] is False
        assert {dep["target"] for dep in definition.get("deps", [])} == {f"uaviary:{name}" for name in direct}
        if task != "prereqs":
            assert definition["command"] == "uv" and "--locked" in definition["args"]


@pytest.mark.parametrize("failed", ["prereqs", "verify", "px4-development", "airsim-development", "runtime-development"])
def test_failure_blocks_dependents_even_with_warm_output(tmp_path, failed):
    workspace = graph_fixture(tmp_path)
    root, _ = workspace
    warm, _ = run_graph(workspace, "sample", "warmup")
    assert warm.returncode == 0, warm.stdout
    put(root, "out/sample/receipt.json", '{"schema":1}')
    put(root, "out/runtime/development/receipt.json", '{"schema":1}')
    result, events = run_graph(workspace, "sample", "failed", fail=failed)
    assert result.returncode != 0
    assert failed in events and events[failed]["result"] == 3
    assert f"Failed component {failed}" in result.stdout
    assert "sample" not in events
    if failed != "runtime-development":
        assert "runtime-development" not in events
    if failed in {"prereqs", "verify"}:
        assert not {"px4-development", "airsim-development"} & events.keys()
    if failed == "prereqs":
        assert "verify" not in events


def test_only_declared_recursive_revisions_are_obtained_and_edits_survive(tmp_path, monkeypatch):
    from uaviary import dependencies

    tree = sources(tmp_path, monkeypatch, fetch=False)
    assert not tree.nested.exists()
    commit(tmp_path / "mirrors/driver", "Later tip")
    dependencies.resolve(tree.root)
    for name, pin in [("deps/airsim", tree.airsim), ("deps/px4", tree.px4), ("deps/px4/lib/driver", tree.driver)]:
        assert git(tree.root / name, "rev-parse", "HEAD") == pin
    edit = put(tree.nested, "sensor.c", "int modified;\n")
    dependencies.resolve(tree.root)
    assert edit.read_text() == "int modified;\n"


@pytest.mark.parametrize("missing", ["px4", "airsim", "driver"])
def test_missing_revision_cannot_be_replaced_by_prebuilt_artifacts(tmp_path, monkeypatch, missing):
    from uaviary import dependencies

    tree = sources(tmp_path, monkeypatch, fetch=False)
    for path in ("out/sample/receipt.json", "out/runtime/development/receipt.json", "out/controller/bin/px4.exe"):
        put(tree.root, path, "existing output")
    (tmp_path / "mirrors" / missing).rename(tmp_path / "unavailable")
    with pytest.raises(RuntimeError) as error:
        dependencies.resolve(tree.root)
    assert missing in str(error.value).lower()
    assert getattr(tree, missing) in str(error.value)


def test_bad_build_arguments_and_missing_dependency_have_different_exits(tmp_path, monkeypatch, capsys):
    from uaviary.__main__ import main

    tree = sources(tmp_path, monkeypatch, fetch=False)
    monkeypatch.chdir(tree.root)
    monkeypatch.setenv("UAVIARY_CONTROLLER_SYMBOLS", "unknown")
    assert main(["px4", "development"]) == 2
    monkeypatch.delenv("UAVIARY_CONTROLLER_SYMBOLS")
    (tmp_path / "mirrors/px4").rename(tmp_path / "unavailable")
    assert main(["verify"]) == 3
    output = capsys.readouterr()
    assert "px4" in (output.out + output.err).lower()


@pytest.mark.parametrize("name, value", [
    ("UAVIARY_CONTROLLER_STORE", "some/store"), ("UAVIARY_CONTROLLER_STORE", "~/store"), ("UAVIARY_CONTROLLER_STORE", "OFF"),
    ("UAVIARY_REBUILD_CONTROLLER", "yes"), ("UAVIARY_REBUILD_CONTROLLER", "2"), ("UAVIARY_CONTROLLER_SYMBOLS", "Strip")])
def test_a_setting_that_makes_no_sense_stops_every_step(tmp_path, monkeypatch, capsys, name, value):
    from uaviary.__main__ import main

    put(tmp_path, "moon.yml", "")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(name, value)
    for step in (["verify"], ["px4", "development"], ["airsim", "shipping"], ["runtime", "development"], ["sample"]):
        assert main(step) == 2
        output = capsys.readouterr()
        assert name in output.err and value in output.err and not output.out
    assert [path.name for path in tmp_path.iterdir()] == ["moon.yml"]


def test_a_second_build_waits_for_the_first(tmp_path, capsys):
    from uaviary import prepare

    entered = threading.Event()

    def second():
        with prepare.only_one(tmp_path, "sample"):
            entered.set()

    waiting = threading.Thread(target=second)
    with prepare.only_one(tmp_path, "sample"), prepare.only_one(tmp_path, "airsim"):
        waiting.start()
        assert not entered.wait(0.5)
    waiting.join(30)
    assert entered.is_set()
    assert capsys.readouterr().out == "Waiting for another sample build in this checkout\n"


def issue(root, target, config):
    from uaviary import receipt

    out = root / "out" / target
    if target == "runtime":
        out /= config
    product = put(out, "controller/bin/px4.exe", b"MZ01")
    put(out, "controller/rootfs/etc/init.d-posix/rcS", "mavlink start -n lo\n")
    put(out, "controller/LICENSES/NOTICE", "Library terms\n")
    put(out, "simulator/aircraft.json", '{"name":"X650"}')
    controller = dict(key="1" * 64, manifest_sha256="2" * 64, origin="built", compile_count=1, reason="new build")
    path = receipt.issue(root, target=target, config=config, controller=controller, engine="5.9",
                         tools={"moon": "2.6.10"}, recipe_digest="3" * 64,
                         products={"controller": out / "controller", "simulator": out / "simulator"})
    assert path == out / "receipt.json"
    return path, product


@pytest.mark.parametrize(("target", "config"), [
    ("runtime", "development"), ("runtime", "shipping"), ("sample", "development"),
])
def test_local_receipt_identifies_verified_inputs_and_products(tmp_path, monkeypatch, target, config):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, product = issue(tree.root, target, config)
    record = json.loads(path.read_bytes())
    assert record["schema"] == 1 and record["target"] == target and record["config"] == config
    assert record["uaviary_revision"] == git(tree.root, "rev-parse", "HEAD")
    assert record["dirty"] is False
    for name in ("source_digest", "recipe_digest"):
        assert len(bytes.fromhex(record[name])) == 32
    assert record["tools"]["moon"] == "2.6.10"
    assert record["engine"] and record["platform"]
    assert {"key", "manifest_sha256", "origin", "compile_count", "reason"} <= record["controller"].keys()
    for pin in (tree.px4, tree.airsim, tree.driver):
        assert pin in json.dumps(record["dependencies"])
    products = json.dumps(record["products"])
    assert product.relative_to(path.parent).as_posix() in products
    assert hashlib.sha256(product.read_bytes()).hexdigest() in products
    assert "NOTICE" in products and "rcS" in products
    assert tmp_path.as_posix() not in products.replace("\\\\", "/")
    assert receipt.verify(tree.root, path, release=True) == record


def test_dirty_source_invalidates_old_receipt_and_blocks_release(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")
    clean = receipt.verify(tree.root, path)
    put(tree.nested, "untracked.c", "int new_input;\n")
    with pytest.raises(ValueError):
        receipt.verify(tree.root, path)
    path, _ = issue(tree.root, "sample", "development")
    changed = receipt.verify(tree.root, path)
    assert changed["dirty"] is True and changed["source_digest"] != clean["source_digest"]
    with pytest.raises(ValueError):
        receipt.verify(tree.root, path, release=True)


def refusal(root, path):
    from uaviary import receipt

    with pytest.raises(ValueError, match="changed since this build") as error:
        receipt.verify(root, path)
    return str(error.value)


def test_new_files_of_the_user_leave_the_build_valid(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")
    record = receipt.verify(tree.root, path, release=True)
    for contents in ("first", "edited"):
        for name in ("my_pilot.py", "view.png", "my-course.json", "examples/my_pilot.py", "tests/my_pilot.py", "docs/notes.txt",
                     "mine/my_pilot.py", "mine/net/weights.pt"):
            put(tree.root, name, contents)
        assert receipt.verify(tree.root, path, release=True) == record
    # Nor do they turn a new build into one with local edits.
    assert receipt.sources(tree.root)["dirty"] is False


def test_new_files_that_a_build_or_flight_could_use_are_refused_by_name(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")
    put(tree.root, "my_pilot.py", "print()")
    for name in ("uaviary/new.py", "unreal/Range/Source/New.cpp", "headless/new.hpp", "samples/one/track.csv", "notices/New.md",
                 ".moon/tasks.yml", ".config/moon/tasks.yml", "uv.toml", ".python-version", "Directory.Build.props", "moon.json",
                 "deps/px4/lib/driver/new.c", "deps/airsim/AirLib/new.hpp"):
        new = put(tree.root, name, "new")
        assert receipt.sources(tree.root)["dirty"] is True, name
        message = refusal(tree.root, path)
        assert name in message and "my_pilot.py" not in message
        new.unlink()
    receipt.verify(tree.root, path)


def test_edited_and_deleted_files_are_refused_by_name(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")
    for name in ("uaviary/controller.py", "moon.yml", "unreal/Range/Range.uproject", "examples/flight.py", "deps/px4/Makefile",
                 "deps/px4/lib/driver/sensor.c"):
        file = tree.root / name
        before = file.read_bytes()
        put(tree.root, name, "edited")
        assert name in refusal(tree.root, path)
        file.unlink()
        assert name in refusal(tree.root, path)
        file.write_bytes(before)
    receipt.verify(tree.root, path)


def test_changes_that_are_not_edits_are_explained_too(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")

    # Git ignores this one, but a build could read it.
    ignored = put(tree.nested, "calibration.inc", "#define GAIN 2")
    assert "deps/px4" in refusal(tree.root, path)
    ignored.unlink()
    git(tree.root / "deps/airsim", "commit", "--quiet", "--allow-empty", "-m", "Another commit")
    assert "deps/airsim" in refusal(tree.root, path)
    git(tree.root / "deps/airsim", "checkout", "--quiet", tree.airsim)
    receipt.verify(tree.root, path)

    before = git(tree.root, "rev-parse", "HEAD")
    put(tree.root, "my_pilot.py", "print()")
    after = commit(tree.root, "Keep my pilot")
    message = refusal(tree.root, path)
    assert before[:7] in message and after[:7] in message

    # A build with an edit that is taken back later.
    edited = put(tree.root, "moon.yml", "tasks: {}")
    path, _ = issue(tree.root, "sample", "development")
    git(tree.root, "checkout", "--quiet", "--", edited.name)
    assert "local edits" in refusal(tree.root, path)


def test_many_changes_are_not_all_listed(tmp_path, monkeypatch):
    tree = sources(tmp_path, monkeypatch)
    path, _ = issue(tree.root, "sample", "development")
    for number in range(8):
        put(tree.root, f"uaviary/new{number}.py", "")
    assert "uaviary/new4.py and 3 more." in refusal(tree.root, path)


def test_files_beside_the_package_cannot_replace_python_modules(tmp_path):
    """Python looks in the checkout first, where a pilot may well be called random.py."""
    for file in (*(PROJECT / "uaviary").glob("*.py"), PROJECT / "unreal/Uaviary/Resources/aircraft.json"):
        put(tmp_path, file.relative_to(PROJECT).as_posix(), file.read_bytes())
    for name in ("argparse", "random", "numpy", "yaml"):
        put(tmp_path, f"{name}.py", f"raise SystemExit('{name}.py was used')\n")
    done = subprocess.run([sys.executable, "-m", "uaviary", "fly", "--help"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "--pilot" in done.stdout, done.stdout + done.stderr


def test_rejects_corrupt_products_and_receipts(tmp_path, monkeypatch):
    from uaviary import receipt

    tree = sources(tmp_path, monkeypatch)
    path, product = issue(tree.root, "sample", "development")
    valid = path.read_bytes()
    record = json.loads(valid)
    for bad in (b"{", b'{"schema":1,' + valid[1:], json.dumps(record | {"schema": 9}).encode(),
                json.dumps(record | {"products": {}}).encode()):
        path.write_bytes(bad)
        with pytest.raises(ValueError):
            receipt.verify(tree.root, path)
    path.write_bytes(valid)
    receipt.verify(tree.root, path)
    product.write_bytes(b"MZ02")
    with pytest.raises(ValueError):
        receipt.verify(tree.root, path)
