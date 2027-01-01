"""Small real source trees for testing builds without downloading or compiling either dependency."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


REMOTE = "https://example.invalid/uaviary/"


def put(root, name, contents):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents.encode() if isinstance(contents, str) else contents)
    return path


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True, timeout=30
    ).stdout.strip()


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "--allow-empty", "-m", message)
    return git(root, "rev-parse", "HEAD")


def repository(folder, files, links=()):
    folder.mkdir(parents=True)
    git(folder, "init", "-q", "-b", "main")
    for path, contents in files.items():
        put(folder, path, contents)
    if links:
        modules = ""
        for path, name, pin in links:
            modules += f'[submodule "{path}"]\n\tpath = {path}\n\turl = {REMOTE}{name}\n'
            git(folder, "update-index", "--add", "--cacheinfo", f"160000,{pin},{path}")
            (folder / path).mkdir(parents=True)
        put(folder, ".gitmodules", modules)
    return commit(folder, "Initial files")


@dataclass(frozen=True)
class Sources:
    root: Path
    px4: str
    airsim: str
    driver: str

    @property
    def nested(self):
        return self.root / "deps/px4/lib/driver"


def sources(tmp_path, monkeypatch, *, fetch=True):
    """Use HTTPS declarations with a local-only transport and no inherited Git settings."""
    mirrors = tmp_path / "mirrors"
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    config = tmp_path / "test.gitconfig"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    for name, value in (
        ("user.name", "Test Builder"),
        ("user.email", "builder@example.invalid"),
        ("core.autocrlf", "false"),
        (f"url.{mirrors.as_uri()}/.insteadOf", REMOTE),
    ):
        git(tmp_path, "config", "--file", str(config), name, value)

    driver = repository(mirrors / "driver", {"sensor.c": "int n;\n", ".gitignore": "calibration.inc\n"})
    px4 = repository(mirrors / "px4", {"Makefile": "all:\n", "LICENSE": "Controller notice\n"},
                     [("lib/driver", "driver", driver)])
    airsim = repository(mirrors / "airsim", {"PythonClient/pyproject.toml": '[project]\nname="cosysairsim"\n',
                                             "LICENSE": "Simulator notice\n"})
    root = tmp_path / "workspace"
    repository(root, {
        "uaviary/controller.py": "# Controller build recipe\n",
        "unreal/Range/Range.uproject": "{}",
        "examples/flight.py": "print()\n",
        ".moon/workspace.yml": "projects:\n  uaviary: .\n",
        "moon.yml": "tasks:\n  px4-development:\n    command: python -m uaviary px4 development\n"
                    "  sample:\n    command: python -m uaviary sample\n",
        ".gitignore": "out/\nruns/\n.moon/cache/\n.venv/\n",
    }, [("deps/airsim", "airsim", airsim), ("deps/px4", "px4", px4)])
    if fetch:
        git(root, "submodule", "update", "--init", "--recursive")
    return Sources(root, px4, airsim, driver)
