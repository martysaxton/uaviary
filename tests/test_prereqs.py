"""The prerequisite report runs before any environment sync or native build."""

import os
import subprocess

import pytest


COMMON = {"git", "uv", "moon"}
LINUX = COMMON | {"gcc", "g++", "cmake", "make", "ninja", "rsync"}
WINDOWS = COMMON | {"unreal", "visual-studio", "windows-sdk", "cygwin", "cygwin:python-packages"} | {
    f"cygwin:{tool}" for tool in ("bash", "make", "cmake", "ninja", "gcc", "g++", "python3", "git", "patch", "mksh")
}


@pytest.mark.parametrize(("system", "expected"), [("Linux", LINUX), ("Windows", WINDOWS)])
def test_reports_every_location_and_unexpected_versions_without_installing(system, expected, tmp_path, monkeypatch, capsys):
    from uaviary import prereqs

    seen = []

    def probe(name):
        seen.append(name)
        return str(tmp_path / name.replace(":", "-")), {"moon": "2.6.10", "unreal": "5.9"}.get(name, "99.1")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected external command"))
    monkeypatch.setattr(os, "system", lambda *a: pytest.fail("unexpected shell command"))
    before = dict(os.environ)
    assert prereqs.check(system, probe=probe) == 0
    lines = capsys.readouterr().out.splitlines()
    assert set(seen) == expected
    assert len(lines) == len(seen) == len(expected)
    for name in expected:
        location = str(tmp_path / name.replace(":", "-"))
        version = {"moon": "2.6.10", "unreal": "5.9"}.get(name, "99.1")
        assert any(location in line and version in line for line in lines), name
    assert not list(tmp_path.iterdir())
    assert dict(os.environ) == before


def test_all_missing_tools_are_reported_with_install_help(tmp_path, capsys):
    from uaviary import prereqs

    missing = {"make", "ninja", "gcc"}
    seen = []

    def probe(name):
        seen.append(name)
        return None if name in missing else (str(tmp_path / name), "2.6.10")

    assert prereqs.check("Linux", probe=probe) != 0
    out, err = capsys.readouterr()
    assert set(seen) == LINUX
    lines = (out + err).lower().splitlines()
    for name in missing:
        assert any(name in line and "install" in line for line in lines), name
    assert any(str(tmp_path / "uv").lower() in line for line in lines)


@pytest.mark.parametrize(("tool", "unsupported"), [("moon", "2.5.0"), ("unreal", "5.8")])
def test_only_explicit_platform_pins_are_enforced(tool, unsupported, tmp_path, capsys):
    from uaviary import prereqs

    versions = {"moon": "2.6.10", "unreal": "5.9", tool: unsupported}

    def probe(name):
        return str(tmp_path / name.replace(":", "-")), versions.get(name, "99")

    assert prereqs.check("Windows", probe=probe) != 0
    out, err = capsys.readouterr()
    assert tool in (out + err).lower()
