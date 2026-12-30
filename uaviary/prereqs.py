"""Report where each tool Uaviary needs is installed, without changing anything.

This runs before packages are synced, so it uses only the standard library.
"""

from functools import cache
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

MOON, UNREAL = "2.6.10", "5.9"
CYGWIN_TOOLS = {"bash": "bash", "make": "make", "cmake": "cmake", "ninja": "ninja", "gcc": "gcc-core", "g++": "gcc-g++",
                "python3": "python3", "git": "git", "patch": "patch", "mksh": "mksh"}
PX4_MODULES = {"em": "empy<4", "jinja2": "jinja2", "kconfiglib": "kconfiglib", "jsonschema": "jsonschema",
               "yaml": "pyyaml", "numpy": "numpy", "packaging": "packaging", "genmsg": "pyros-genmsg", "toml": "toml", "lark": "lark"}

# Tool: (what needs it, how to install it).
COMMON = {
    "git": ("source checkouts", "Install it from https://git-scm.com/downloads"),
    "uv": ("the locked Python environment", "Install it from https://docs.astral.sh/uv/getting-started/installation/"),
    "moon": ("running tasks", f"Install moon {MOON} from https://github.com/moonrepo/moon/releases/tag/v{MOON}"),
}
APT = {"gcc": "gcc", "g++": "g++", "cmake": "cmake", "make": "make", "ninja": "ninja-build", "rsync": "rsync"}
TOOLS = {
    "Linux": COMMON | {name: ("the simulator and flight controller builds", f"Install it with: sudo apt install {package}")
                       for name, package in APT.items()},
    "Windows": COMMON | {
        "unreal": ("the simulator", f"Install Unreal Engine {UNREAL} with the Epic Games Launcher, "
                                    "or set UE_ROOT to its folder"),
        "visual-studio": ("the simulator build", "Install Visual Studio 2022 with 'Desktop development with C++'"),
        "windows-sdk": ("the simulator build", "Install a Windows SDK with the Visual Studio Installer"),
        "cygwin": ("the flight controller build", "Install it from https://cygwin.com, or set CYGWIN_ROOT to its folder"),
    } | {f"cygwin:{name}": ("the flight controller build", f"Install the {package} package with Cygwin's setup program")
         for name, package in CYGWIN_TOOLS.items()} | {
        "cygwin:python-packages": ("the flight controller build", "In a Cygwin terminal, install them with: "
                                   "python3 -m pip install --user " + " ".join(f"'{p}'" for p in PX4_MODULES.values())),
    },
}


def output(command, env=None):
    try:
        result = subprocess.run([str(part) for part in command], capture_output=True, text=True, encoding="utf-8",
                                errors="replace", stdin=subprocess.DEVNULL, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout


def number(text):
    found = re.search(r"\d+(?:\.\d+)+", text)
    return found[0] if found else ""


def registry(*places):
    """The values recorded at (hive, key, value name), skipping any that are absent."""
    import winreg
    for hive, key, name in places:
        try:
            with winreg.OpenKey(getattr(winreg, hive), key) as opened:
                yield winreg.QueryValueEx(opened, name)[0]
        except OSError:
            pass


def unreal():
    """The first engine of the pinned version, or failing that any engine found."""
    chosen, other = os.environ.get("UE_ROOT"), None
    places = [*([chosen] if chosen else []),
              *registry(("HKEY_LOCAL_MACHINE", rf"SOFTWARE\EpicGames\Unreal Engine\{UNREAL}", "InstalledDirectory"),
                        ("HKEY_CURRENT_USER", r"SOFTWARE\Epic Games\Unreal Engine\Builds", UNREAL)),
              Path(os.environ.get("ProgramFiles", r"C:\Program Files"), "Epic Games", f"UE_{UNREAL}")]
    for place in places:            # The registry can name a folder the engine has left.
        try:
            build = json.loads(Path(place, "Engine/Build/Build.version").read_text())
            found = str(place), f"{build['MajorVersion']}.{build['MinorVersion']}.{build['PatchVersion']}"
        except (OSError, ValueError, KeyError):
            continue
        if found[1].startswith(UNREAL + "."):
            return found
        other = other or found
    return other


def visual_studio():
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                   "Microsoft Visual Studio/Installer/vswhere.exe")
    found = output([vswhere, "-version", "[17.0,18.0)", "-products", "*", "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-format", "json", "-utf8"])
    installed = json.loads(found or "[]")
    return (installed[0]["installationPath"], installed[0]["installationVersion"]) if installed else None


def windows_sdk():
    for root in registry(("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Microsoft\Windows Kits\Installed Roots", "KitsRoot10"),
                         ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\Windows Kits\Installed Roots", "KitsRoot10")):
        versions = [header.parts[-3] for header in Path(root).glob("Include/10.*/um/Windows.h")]
        if versions:
            return root, max(versions, key=lambda version: [int(part) for part in version.split(".")])
    return None


@cache
def cygwin_root():
    """Cygwin's folder: CYGWIN_ROOT, or the one its installer recorded."""
    chosen = os.environ.get("CYGWIN_ROOT")
    for place in [chosen] if chosen else registry(("HKEY_CURRENT_USER", r"Software\Cygwin\setup", "rootdir"),
                                                  ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Cygwin\setup", "rootdir")):
        if Path(place, "bin/bash.exe").is_file():
            return Path(place)
    return None


@cache
def cygwin():
    """What Cygwin has: {name: (location, version)}. One shell looks everything up, since each start is slow."""
    root = cygwin_root()
    if not root:
        return {}
    script = "export PATH=/usr/local/bin:/usr/bin; echo \"cygwin|$(cygpath -w /)|$(uname -r)\"; "
    script += f"for t in {' '.join(CYGWIN_TOOLS)}; do p=$(command -v $t) || continue; case $t in "
    script += "mksh) v=$(mksh -c 'echo $KSH_VERSION');; *) v=$($t --version 2>&1 | head -n 1);; esac; "
    script += "echo \"cygwin:$t|$(cygpath -w $p)|$v\"; done; "
    # Looked up without importing: NumPy cannot load with this short PATH, and PX4's build does not need it to.
    script += ("python3 -c 'import importlib.util as u, sys; found = [u.find_spec(name) for name in sys.argv[1:]]; "
               "print(\"cygwin:python-packages|\" + found[0].origin + \"|\") if all(found) else None' "
               + " ".join(PX4_MODULES))
    # A Python or home folder set for Windows programs would send Cygwin's Python to the wrong packages.
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith("PYTHON") and name.upper() not in {"HOME", "VIRTUAL_ENV", "CONDA_PREFIX"}}
    found = {}
    for line in output([root / "bin/bash.exe", "-lc", script], env).splitlines():
        name, separator, rest = line.partition("|")
        if separator and (name == "cygwin" or name.startswith("cygwin:")):
            location, _, version = rest.partition("|")
            found[name] = location, number(version) or version
    return found


def locate(name):
    """(location, version) of a tool, or None."""
    special = {"unreal": unreal, "visual-studio": visual_studio, "windows-sdk": windows_sdk}
    if name in special:
        return special[name]()
    if name.startswith("cygwin"):
        return cygwin().get(name)
    binary = shutil.which(name)
    return (binary, number(output([binary, "--version"]))) if binary else None


def check(system=None, probe=locate):
    """Print one line for each tool. Returns 0 only when all of them are present."""
    system = system or platform.system()
    if system not in TOOLS:
        print(f"Uaviary needs Windows or Linux, not {system}", file=sys.stderr)
        return 1
    incomplete = False
    for name, (purpose, install) in TOOLS[system].items():
        found = probe(name)
        if not found:
            print(f"{name}: missing. Needed for {purpose}. {install}")
            incomplete = True
            continue
        location, version = found
        line = f"{name}: {version} at {location}" if version else f"{name}: {location}"
        if name == "moon" and version != MOON or name == "unreal" and version.split(".")[:2] != UNREAL.split("."):
            line += f". Uaviary needs {MOON if name == 'moon' else UNREAL}. {install}"
            incomplete = True
        print(line)
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(check())
