"""Open recorded flights in the public range. The simulator and flight controller are not needed for that."""

from pathlib import Path
import subprocess
import sys
import tempfile

from . import prereqs, recording

MODE = "/Game/Maps/Range?game=/Script/UaviaryViewer.ViewerMode"
VIEWER = "out/sample/range/Plugins/Uaviary/Binaries/Win64/UnrealEditor-UaviaryViewer.dll"


def watch(root, run=None, at=None, picture=None, unreal=None, start=None):
    """Show one recording, or a list to choose from. Returns the program's exit code."""
    root = Path(root).resolve()
    if unreal is None:
        if sys.platform != "win32":
            print("Cannot watch: this needs Unreal Engine on Windows. Copy the recording's folder to a Windows computer.", file=sys.stderr)
            return 2
        found = prereqs.unreal()
        if not found:
            print("Cannot watch: Unreal Engine was not found. Run: moon run uaviary:prereqs", file=sys.stderr)
            return 3
        unreal = Path(found[0])
    # Without the viewer, for example in a range from an older version, Unreal would start the simulator instead.
    if not (root / "out/sample/receipt.json").is_file() or not (root / VIEWER).is_file():
        print("Cannot watch: the range with its viewer is not built. Run: moon run uaviary:sample", file=sys.stderr)
        return 3
    choice = [f"-UaviarySamples={root / 'out/sample/samples' / recording.SAMPLES}", f"-UaviaryFlights={root / 'runs'}"]
    if run is not None:
        folder = (root / run).resolve()
        try:
            recording.read(folder)
        except ValueError as error:
            print(f"Cannot watch {run}: {error}", file=sys.stderr)
            return 2
        choice.append(f"-UaviaryWatch={folder}")
    if at is not None:
        choice.append(f"-UaviaryWatchAt={at:g}")
    look = ["-ResX=1600", "-ResY=900", "-windowed"]
    if picture is not None:
        picture = Path(picture).resolve()
        picture.unlink(missing_ok=True)
        choice.append(f"-UaviaryPicture={picture}")
        look += ["-ForceRes", "-RenderOffscreen", "-unattended"]
    print("Opening the viewer. The first time can take several minutes.", file=sys.stderr)
    with tempfile.TemporaryDirectory(prefix="uaviary-watch-", ignore_cleanup_errors=True) as work:
        code = (start or run_unreal)([unreal / "Engine/Binaries/Win64/UnrealEditor.exe", root / "out/sample/range/Range.uproject", MODE,
                                      "-game", f"-UserDir={Path(work, 'unreal')}", f"-abslog={Path(work, 'viewer.log')}", *look, "-nosplash",
                                      "-NoSound", "-NoLiveCoding", "-NoTraceServer", "-NoMessaging", "-Multiprocess", *choice])
        if code or (picture is not None and not picture.is_file()):
            print(f"The viewer stopped with code {code}" if code else f"The viewer did not save {picture}", file=sys.stderr)
            log = Path(work, "viewer.log")
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else ():
                if "Error:" in line:
                    print(line, file=sys.stderr)
            return 4
    return 0


def run_unreal(command):
    return subprocess.run([str(part) for part in command], stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW).returncode
