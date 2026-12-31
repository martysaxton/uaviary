"""Watching a recording: what is refused before Unreal starts, and what Unreal is told to open."""

import json
from pathlib import Path

import pytest

from flight_samples import flight_events
from uaviary import recording, watch

RESULT = dict(run_id="sample", vehicle="x650", platform="windows-x64", status="pass", reason=None, started_utc="2027-01-01T00:00:00.000+00:00")


@pytest.fixture
def root(tmp_path):
    for made in ("out/sample/receipt.json", watch.VIEWER):
        (tmp_path / made).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / made).write_text("{}")
    recording.write(tmp_path / "runs/first", RESULT, flight_events(), None)
    return tmp_path


def open_run(root, *arguments, **options):
    started = []
    code = watch.watch(root, *arguments, unreal=Path("C:/Unreal"), start=lambda command: started.append(command) or 0, **options)
    return code, started


def test_a_recording_is_opened_paused_at_a_moment(root):
    code, (command,) = open_run(root, "runs/first", at=2.5)
    assert code == 0
    assert command[0] == Path("C:/Unreal/Engine/Binaries/Win64/UnrealEditor.exe")
    assert command[1] == root / "out/sample/range/Range.uproject"
    assert "/Game/Maps/Range?game=/Script/UaviaryViewer.ViewerMode" in command
    assert f"-UaviaryWatch={root / 'runs/first'}" in command and "-UaviaryWatchAt=2.5" in command
    # The list too, in case the viewer finds a problem.
    assert f"-UaviaryFlights={root / 'runs'}" in command
    assert not any(str(part).startswith("-settings") for part in command)


def test_without_a_recording_there_is_a_list_to_choose_from(root):
    code, (command,) = open_run(root)
    assert code == 0
    assert f"-UaviarySamples={root / 'out/sample/samples/samples.json'}" in command
    assert f"-UaviaryFlights={root / 'runs'}" in command
    assert not any(str(part).startswith("-UaviaryWatch=") for part in command)


@pytest.mark.parametrize("name", recording.FILES)
def test_a_missing_or_damaged_file_is_named_and_nothing_starts(root, capsys, name):
    file = root / "runs/first" / name
    file.write_bytes(b"\xff")
    assert open_run(root, "runs/first") == (2, [])
    assert f"damaged: {name}" in capsys.readouterr().err
    file.unlink()
    assert open_run(root, "runs/first") == (2, [])
    assert f"missing: {name}" in capsys.readouterr().err


@pytest.mark.parametrize("lost", ["out/sample/receipt.json", watch.VIEWER])
def test_the_sample_must_be_built_first(root, capsys, lost):
    (root / lost).unlink()
    assert open_run(root, "runs/first") == (3, [])
    assert "moon run uaviary:sample" in capsys.readouterr().err


def test_on_linux_there_is_a_clear_message(root, capsys, monkeypatch):
    monkeypatch.setattr(watch.sys, "platform", "linux")
    started = []
    assert watch.watch(root, "runs/first", start=started.append) == 2 and not started
    assert "Windows" in capsys.readouterr().err


def test_a_picture_is_required_to_appear(root, capsys):
    assert open_run(root, "runs/first", picture=root / "shot.png")[0] == 4
    assert "shot.png" in capsys.readouterr().err


def test_the_shipped_list_of_samples_can_be_packaged(tmp_path):
    listing = Path(__file__).parents[1] / "samples/samples.json"
    assert recording.package_samples(listing, tmp_path / "out") == [run["folder"] for run in json.loads(listing.read_text())["runs"]]
