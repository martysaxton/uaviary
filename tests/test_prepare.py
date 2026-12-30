"""Exercise the public build graph independently from source, receipt and compiler checks."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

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
