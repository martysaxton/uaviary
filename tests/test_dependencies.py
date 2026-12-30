"""Cases a real checkout meets after its first download."""

import subprocess

import pytest

from build_fixtures import commit, git, put, sources
from uaviary import dependencies


def flat(records):
    return {record["path"]: record for record in records} | {
        path: nested for record in records for path, nested in flat(record["nested"]).items()}


def test_local_commit_is_kept_and_reported(tmp_path, monkeypatch, capsys):
    tree = sources(tmp_path, monkeypatch)
    put(tree.root, "deps/px4/Makefile", "all: local\n")
    mine = commit(tree.root / "deps/px4", "Local work")
    record = flat(dependencies.resolve(tree.root))["deps/px4"]
    assert git(tree.root / "deps/px4", "rev-parse", "HEAD") == mine == record["revision"]
    assert record["pin"] == tree.px4 and record["edited"]
    said = capsys.readouterr().err
    assert mine in said and tree.px4 in said


def test_interrupted_download_is_finished(tmp_path, monkeypatch):
    tree = sources(tmp_path, monkeypatch, fetch=False)
    git(tree.root, "submodule", "init")
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(tmp_path / "mirrors/px4"), str(tree.root / "deps/px4")], check=True)
    records = flat(dependencies.resolve(tree.root))
    assert (tree.root / "deps/px4/Makefile").is_file()
    assert records["deps/px4"]["revision"] == tree.px4 and not records["deps/px4"]["edited"]


def test_dependency_marked_not_to_fetch_is_skipped(tmp_path, monkeypatch):
    tree = sources(tmp_path, monkeypatch, fetch=False)
    git(tree.root, "config", "--file", ".gitmodules", "submodule.deps/px4.update", "none")
    assert set(flat(dependencies.resolve(tree.root))) == {"deps/airsim"}
    assert not (tree.root / "deps/px4/Makefile").exists()


def test_records_name_owner_address_origin_and_notices(tmp_path, monkeypatch):
    tree = sources(tmp_path, monkeypatch)
    records = flat(dependencies.resolve(tree.root))
    px4, driver = records["deps/px4"], records["deps/px4/lib/driver"]
    assert px4["owner"] == "uaviary" and driver["owner"] == "deps/px4"
    assert px4["original"] == "https://github.com/PX4/PX4-Autopilot" and px4["url"].startswith("https://")
    assert px4["notices"] == ["LICENSE"] and driver["pin"] == tree.driver


def test_pin_without_an_address_stops(tmp_path, monkeypatch):
    tree = sources(tmp_path, monkeypatch, fetch=False)
    git(tree.root, "config", "--file", ".gitmodules", "--unset", "submodule.deps/px4.url")
    with pytest.raises(RuntimeError, match="deps/px4"):
        dependencies.resolve(tree.root)
