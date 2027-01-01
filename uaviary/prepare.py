"""Build everything a flight needs from the sources in this checkout. All output stays under out/.

    out/controller/<config>/   PX4's private build
    out/airsim/                AirSim's private build
    out/host/                  the generated Unreal project that is being compiled
    out/runtime/<config>/      the simulator, aircraft and flight controller for use in another project, with a receipt
    out/sample/                the public range, ready to fly, with a receipt
"""

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import urllib.request
import zipfile

from . import controller, inputs, prereqs, publication, receipt, recording, store

WINDOWS = platform.system() == "Windows"
CONFIGS = ("development", "shipping")
AIRSIM = "deps/airsim"
SETTINGS = "unreal/Uaviary/Resources/x650.json"
# Files in this package that decide what the simulator products contain.
RECIPE = ("uaviary/prepare.py", "uaviary/controller.py", "uaviary/notices.py", "uaviary/receipt.py", "moon.yml")
# AirSim's scripts would download these without checking them: (address, SHA-256, folder in the archive, destination)
DOWNLOADS = [
    ("https://github.com/WouterJansen/rpclib/archive/refs/tags/v2.3.1.zip",
     "3326bc0ee2a20130bf3540c16a40e9da2b3fe25dafc16b743638f6e8e4f339c6", "rpclib-2.3.1", "external/rpclib/rpclib-2.3.1"),
    ("https://github.com/WouterJansen/eigen/archive/refs/tags/3.4.1r.zip",
     "50ff45ad90d3b0a4457065a70bd79b2d61ed02fdf75791befc73a9952ee414af", "eigen-3.4.1r/Eigen", "AirLib/deps/eigen3/Eigen"),
]
PLUGIN = "Unreal/Plugins/AirSim"
# What a plugin or project needs at run time, once it is compiled.
RUNTIME_PARTS = ("Binaries", "Config", "Content", "Resources")


@contextmanager
def only_one(root, name):
    """Let one build at a time use a folder."""
    path = Path(root) / "out/locks" / f"{name}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab") as file:
        try:
            publication.lock(file, True)
        except (BlockingIOError, PermissionError):
            print(f"Waiting for another {name} build in this checkout", flush=True)
            publication.patiently(lambda: publication.lock(file, True), math.inf)
        try:
            yield
        finally:
            publication.lock(file, False)


def run(command, folder, env, log):
    """Run a build step with its output in a log. On failure, show the end of the log."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "wb") as output:
        done = subprocess.run(command if isinstance(command, str) else [str(part) for part in command], cwd=folder, env=env,
                              stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
    if done.returncode:
        tail = log.read_text(errors="replace").splitlines()
        errors = [line for line in tail if "error" in line.lower()][:20]
        raise RuntimeError(f"{log.stem} failed. Full log: {log}\n" + "\n".join(errors + tail[-15:]))


def tidy_path(entries):
    kept, seen = [], set()
    for entry in entries:
        key = entry.rstrip("\\/").lower()
        if key and key not in seen and Path(entry).is_dir():
            seen.add(key)
            kept.append(entry)
    return os.pathsep.join(kept)


def visual_studio_environment():
    """The environment of Visual Studio's x64 developer prompt, with its own CMake first."""
    found = prereqs.visual_studio()
    if not found:
        raise RuntimeError("Visual Studio 2022 with the C++ tools was not found. Run: moon run uaviary:prereqs")
    before = {name.upper() if name.upper() == "PATH" else name: value for name, value in os.environ.items()}
    # The prompt adds about 1,900 characters to the PATH, and cmd fails above 8,191.
    before["PATH"] = tidy_path(before["PATH"].split(os.pathsep))
    prompt = Path(found[0], "Common7/Tools/VsDevCmd.bat")
    listing = subprocess.run(f'cmd /s /c ""{prompt}" -arch=amd64 -host_arch=amd64 -no_logo >nul && set"', env=before,
                             capture_output=True, text=True, errors="replace").stdout
    env = {name.upper() if name.upper() == "PATH" else name: value for name, _, value in
           (line.partition("=") for line in listing.splitlines()) if name and value}
    if "VCINSTALLDIR" not in env:
        raise RuntimeError(f"Visual Studio's developer prompt did not start: {prompt}")
    # Windows' own tools come first, because AirSim's script needs Windows' find rather than Git's.
    env["PATH"] = tidy_path([str(Path(os.environ["SYSTEMROOT"], "System32")),
                             str(Path(found[0], "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin")),
                             *env["PATH"].split(os.pathsep)])
    # With this set, cmd would not find the scripts that AirSim's script calls by name.
    return {name: value for name, value in env.items() if name.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}


def download(url, sha256, folder):
    path = folder / url.rsplit("/", 1)[1]
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(url, timeout=120) as answer:
                data = answer.read()
        except OSError as error:
            raise RuntimeError(f"Could not download {url}: {error}") from None
        if hashlib.sha256(data).hexdigest() != sha256:
            raise RuntimeError(f"{url} does not match its checksum")
        path.write_bytes(data)
    return path


def unpack(archive, inside, target):
    """Unpack one folder of an archive, once."""
    done = target.with_name(target.name + ".sha256")
    stamp = hashlib.sha256(archive.read_bytes()).hexdigest()
    if done.is_file() and done.read_text() == stamp and target.is_dir():
        return
    controller.remove(target)
    with zipfile.ZipFile(archive) as contents:
        for item in contents.infolist():
            if item.filename.startswith(inside + "/") and not item.is_dir():
                path = target / item.filename[len(inside) + 1:]
                if not path.resolve().is_relative_to(target.resolve()):
                    raise RuntimeError(f"{archive.name} has an unsafe path: {item.filename}")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents.read(item))
    done.write_text(stamp)


def recipe_digest(root):
    return inputs.digest({name: hashlib.sha256((Path(root) / name).read_bytes()).hexdigest() for name in RECIPE})


def host_tools():
    """The programs that build the simulator, and their versions."""
    names = ("moon", "uv", "git", "visual-studio", "windows-sdk", "unreal") if WINDOWS else ("moon", "uv", "git", "g++", "cmake")
    return {name: found[1] if (found := prereqs.locate(name)) else "none" for name in names}


def engine():
    found = prereqs.unreal()
    if not found or not found[1].startswith(prereqs.UNREAL + "."):
        raise RuntimeError(f"Unreal Engine {prereqs.UNREAL} was not found. Set UE_ROOT to its folder.")
    build = json.loads(Path(found[0], "Engine/Build/Build.version").read_text())
    return Path(found[0]), f"{found[1]}-{build['Changelist']}"


def airsim(root, config):
    """Compile AirSim's libraries in a private copy. Both configurations link the same release libraries."""
    root = Path(root).resolve()
    with only_one(root, "airsim"):
        work = root / "out/airsim"
        source, settings, result = work / "source", work / "settings.json", work / f"{config}.json"
        result.unlink(missing_ok=True)
        found = inputs.inventory(root / AIRSIM, inputs.GENERATED[AIRSIM])
        recipe = dict(tools=host_tools(), downloads=[item[1] for item in DOWNLOADS])
        if not settings.is_file() or json.loads(settings.read_text()) != recipe:
            for folder in (source, work / "headless"):
                controller.remove(folder)
            (work / "source.json").unlink(missing_ok=True)
        settings.unlink(missing_ok=True)
        controller.snapshot(root / AIRSIM, source, found)
        for url, sha256, inside, target in DOWNLOADS:
            unpack(download(url, sha256, work / "downloads"), inside, source / target)
        if WINDOWS:
            run(["cmd", "/c", source / "build.cmd", "--no-full-poly-car", "--Release"], source, visual_studio_environment(),
                work / "build.log")
        else:
            env = {name: os.environ[name] for name in ("HOME", "PATH", "TMPDIR") if name in os.environ}
            run(["bash", "build.sh", "--gcc"], source, env, work / "build.log")
            program = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in sorted((root / "headless").iterdir())}
            stamp = work / "headless.json"
            if not stamp.is_file() or json.loads(stamp.read_text()) != program:
                controller.remove(work / "headless")
            stamp.write_text(json.dumps(program))
            run(["cmake", "-S", root / "headless", "-B", work / "headless", "-DCMAKE_BUILD_TYPE=Release",
                 f"-DAIRSIM_ROOT={source}"], work, env, work / "headless-configure.log")
            run(["cmake", "--build", work / "headless", "--parallel", os.cpu_count()], work, env, work / "headless.log")
        settings.write_text(json.dumps(recipe))
        result.write_text(json.dumps(dict(digest=inputs.digest(found["files"]))))
    print(f"AirSim libraries: {source}")


def find_or_build(root, config, shelf):
    """The flight controller for the current inputs. ``shelf`` is the store, if there is one.

    Returns the receipt's controller record, and why the store could not be used or an empty text.
    """
    payload = root / "out/controller" / config / "payload"
    examined = controller.examine(root, config)
    key = inputs.controller_key(examined[1])
    if fresh := controller.rebuild(os.environ):
        made, why, shelf = None, "a rebuild was requested", None
    elif unknown := inputs.unknown(examined[1]):
        made, why, shelf = None, f"there is no telling whether this has changed: {', '.join(unknown)}", None
    else:
        made, why = store.lookup(root, config, key, shelf)
    problem = ""
    if not made:
        made = controller.build(root, config, fresh=fresh, reason=why, examined=examined)
        if shelf:
            state, note = publication.publish(shelf, payload, key)
            if state == "found":
                try:
                    made["manifest_sha256"] = store.activate(shelf / "v1" / key, payload, key)
                except (OSError, ValueError, RuntimeError) as error:
                    state, note = "kept", str(error)
            problem = note if state == "kept" else ""
            made["reason"] += f"; the store was not used: {note}" if problem else f"; {note}"
    reason = made["reason"].replace(str(payload), "this checkout's controller")
    if shelf:
        reason = reason.replace(str(shelf / "v1" / key), "the store's controller")
    return made | dict(reason=reason), problem


def px4(root, config):
    """Prepare the flight controller and remember where it came from."""
    root, shelf = Path(root).resolve(), store.location(os.environ)
    with only_one(root, f"px4-{config}"):
        result = root / "out/controller" / config / "result.json"
        result.unlink(missing_ok=True)
        made, problem = find_or_build(root, config, shelf)
        result.write_text(json.dumps(made))
    print("Flight controller: " + dict(
        built=f"built from source, {made['compile_count']} files compiled ({made['reason']})",
        local="reused from this checkout, nothing compiled",
        shared=f"copied from the store in {shelf}, nothing compiled")[made["origin"]])
    if problem:
        print(f"The store in {shelf} was not used, so other checkouts cannot copy this controller: {problem}")


def px4_environment(root, config):
    """The settings that moon gave the px4 step. That task can have some of its own, which give way to the caller's."""
    own = (inputs.task(root, f"px4-{config}") or {}).get("env") or {}
    return {name: value for name, value in (own | os.environ).items() if own.get(name, "") is not None}


def prepared_controller(root, config):
    """The finished controller and its record, once it still matches the sources, tools and settings."""
    folder = root / "out/controller" / config
    try:
        made = json.loads((folder / "result.json").read_text())
    except (OSError, ValueError):
        raise RuntimeError(f"The {config} flight controller has not been built. Run: moon run uaviary:px4-{config}") from None
    if inputs.controller_key(controller.identify(root, config, px4_environment(root, config))) != made["key"]:
        raise RuntimeError("The flight controller does not belong to PX4's current files, tools and settings. "
                           f"Run: moon run uaviary:runtime-{config}. If that does not help, give this step the settings "
                           f"that the step px4-{config} has.")
    controller.manifest.verify(folder / "payload", made["key"])
    return folder / "payload", made


def place(source, target):
    controller.remove(target)
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))


def notices(root, source, out):
    """The terms of the simulator's parts. The flight controller carries its own."""
    (out / "notices/AirSim").mkdir(parents=True)
    for name in ("LICENSE", "THIRD_PARTY_LICENSES.md"):
        shutil.copyfile(source / name, out / "notices/AirSim" / name)
    for name in ("LICENSE", "notices/THIRD_PARTY.md"):
        if (root / name).is_file():
            shutil.copyfile(root / name, out / "notices" / Path(name).name)


def runtime(root, config):
    """Assemble the simulator, aircraft and controller for a host project, and issue the receipt."""
    root = Path(root).resolve()
    with only_one(root, f"runtime-{config}"):
        receipt.discard(root, "runtime", config)
        payload, made = prepared_controller(root, config)
        source = root / "out/airsim/source"
        built = root / "out/airsim" / f"{config}.json"
        current = inputs.digest(inputs.inventory(root / AIRSIM, inputs.GENERATED[AIRSIM])["files"])
        if not built.is_file() or json.loads(built.read_text())["digest"] != current:
            raise RuntimeError(f"AirSim's libraries are out of date. Run: moon run uaviary:runtime-{config}")
        out = receipt.folder(root, "runtime", config)
        controller.remove(out)
        out.mkdir(parents=True)
        place(payload, out / "controller")
        notices(root, source, out)
        products = dict(controller=out / "controller", notices=out / "notices")
        if WINDOWS:
            for part in ("Source", "Config", "Content", "Resources"):
                place(source / PLUGIN / part, out / "plugins/AirSim" / part)
            shutil.copyfile(source / PLUGIN / "AirSim.uplugin", out / "plugins/AirSim/AirSim.uplugin")
            place(root / "unreal/Uaviary", out / "plugins/Uaviary")
            products["plugins"] = out / "plugins"
        else:
            products["simulator"] = headless(root, out)
        path = receipt.issue(root, "runtime", config, made, engine()[1] if WINDOWS else "none",
                             tools(root, config), recipe_digest(root), products)
    print(f"Receipt: {path}")
    return path


def headless(root, out):
    (out / "simulator").mkdir()
    shutil.copy2(root / "out/airsim/headless/uaviary-headless", out / "simulator/uaviary-headless")
    shutil.copyfile(root / SETTINGS, out / "simulator/x650.json")
    return out / "simulator"


def tools(root, config):
    return host_tools() | {f"px4 {name}": value for name, value in controller.tools(root / "out/controller" / config).items()}


def update(source, target):
    """Make one folder match another, leaving equal files alone so that Unreal does not compile them again."""
    wanted = {path.relative_to(source) for path in source.rglob("*") if path.is_file()}
    if target.is_dir():
        for path in target.rglob("*"):
            if path.is_file() and path.relative_to(target) not in wanted:
                path.unlink()
    for name in wanted:
        file, data = target / name, (source / name).read_bytes()
        if not file.is_file() or file.stat().st_size != len(data) or file.read_bytes() != data:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)


def sample(root):
    """Compile the public range with the prepared runtime and issue the sample's receipt."""
    root = Path(root).resolve()
    with only_one(root, "sample"):
        receipt.discard(root, "sample")
        prepared = receipt.folder(root, "runtime", "development")
        record = receipt.verify(root, prepared / receipt.NAME)
        out = receipt.folder(root, "sample", "development")
        controller.remove(out)
        out.mkdir(parents=True)
        place(prepared / "controller", out / "controller")
        place(prepared / "notices", out / "notices")
        recording.package_samples(root / "samples" / recording.SAMPLES, out / "samples")
        products = dict(controller=out / "controller", notices=out / "notices", samples=out / "samples")
        if WINDOWS:
            products["range"] = unreal_range(root, prepared / "plugins", out / "range")
        else:
            place(prepared / "simulator", out / "simulator")
            products["simulator"] = out / "simulator"
        path = receipt.issue(root, "sample", "development", record["controller"], record["engine"], record["tools"],
                             recipe_digest(root), products)
    print(f"Receipt: {path}")
    return path


def unreal_range(root, plugins, out):
    unreal, _ = engine()
    host = root / "out/host"
    for part in ("Config", "Content", "Source"):
        update(root / "unreal/Range" / part, host / part)
    shutil.copyfile(root / "unreal/Range/Range.uproject", host / "Range.uproject")
    for name in ("AirSim", "Uaviary"):
        (host / "Plugins" / name).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(plugins / name / f"{name}.uplugin", host / "Plugins" / name / f"{name}.uplugin")
        for part in ("Source", "Config", "Content", "Resources"):
            if (plugins / name / part).is_dir():
                update(plugins / name / part, host / "Plugins" / name / part)
    # Without -NoHotReloadFromIDE the build refuses to run while any editor of this engine is open.
    run(["cmd", "/c", "call", unreal / "Engine/Build/BatchFiles/Build.bat", "RangeEditor", "Win64", "Development",
         f"-Project={host / 'Range.uproject'}", "-WaitMutex", "-NoHotReloadFromIDE"], host, None, root / "out/range-build.log")
    for folder in (host, host / "Plugins/AirSim", host / "Plugins/Uaviary"):
        target = out / folder.relative_to(host)
        target.mkdir(parents=True, exist_ok=True)
        for descriptor in (*folder.glob("*.uproject"), *folder.glob("*.uplugin")):
            shutil.copyfile(descriptor, target / descriptor.name)
        for part in RUNTIME_PARTS:
            if (folder / part).is_dir():
                shutil.copytree(folder / part, target / part, ignore=shutil.ignore_patterns("*.pdb"))
    return out
