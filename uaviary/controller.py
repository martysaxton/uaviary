"""Build PX4 from a private copy of its source and collect what it needs to run in one folder.

The checkout under deps/px4 is only read. Everything here is written under out/controller/<config>:

    source/      the private copy, kept so a small change only recompiles what it affects
    build.log    the latest build
    payload/     the finished controller: bin, rootfs/etc and LICENSES, described by manifest.json
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import struct
import subprocess
import sys

from . import inputs, manifest, notices, prereqs

TARGET = "px4_sitl_default"
FLAGS = [TARGET]
# Prints "name|identity" for whatever can change the result.
TOOLS = r"""
first() { "$@" 2>&1 | head -n 1; }
echo "compiler|$(first gcc --version), $(first g++ --version)"
echo "linker|$(first ld --version)"
echo "cmake|$(first cmake --version)"
echo "ninja|$(first ninja --version)"
echo "make|$(first make --version)"
echo "patch|$(first patch --version)"
echo "abi|$(gcc -dumpmachine)"
echo "python|$(python3 -c 'import importlib.metadata as m, sys
names = "empy jinja2 jsonschema kconfiglib lark numpy packaging pyros-genmsg pyyaml toml".split()
def version(name):
    try: return m.version(name)
    except m.PackageNotFoundError: return "none"
print(sys.version.split()[0], *(name + "=" + version(name) for name in names))')"
"""
RUNTIME = {
    "Windows": 'echo "runtime|cygwin $(uname -r)"; echo "shell|$(mksh -c \'echo $KSH_VERSION\')"\n',
    "Linux": 'echo "runtime|$(ldd --version 2>&1 | head -n 1)"\n',
}
# Compiles through these are counted, including those of the builds that PX4's own build starts.
COMPILER = """#!{shell}
case " $* " in *" -c "*) echo {name} >> "$UAVIARY_COMPILES";; esac
exec /usr/bin/{name} "$@"
"""
# PX4 builds its message compiler with "ccache /usr/bin/gcc". This stands in for ccache: it counts and never caches.
CCACHE = """#!{shell}
case "$1 $* " in /usr/bin/*" -c "*) echo ccache >> "$UAVIARY_COMPILES";; esac
exec "$@"
"""


def windows():
    return platform.system() == "Windows"


def spelled(path):
    """A path as the build shell writes it."""
    path = Path(path).resolve().as_posix()
    return f"/cygdrive/{path[0].lower()}{path[2:]}" if windows() else path


def shell(script, folder, env, log=None, path=()):
    """Run a script in the build's shell with nothing from the caller except ``env``. Returns its output."""
    if windows():
        root = prereqs.cygwin_root()
        if not root:
            raise RuntimeError("Cygwin was not found. Run: moon run uaviary:prereqs")
        bash = root / "bin/bash.exe"
        keep = ("SYSTEMROOT", "TEMP", "TMP", "USERNAME", "USERPROFILE")
        search = "/usr/local/bin:/usr/bin"
        # winsymlinks:native makes links that Windows programs can follow. Without HOME, Cygwin uses its own home
        # folder, where its Python keeps PX4's packages.
        extra = dict(CYGWIN="winsymlinks:native", CHERE_INVOKING="1")
    else:
        bash = "/bin/bash"
        keep = ("HOME", "TMPDIR", "USER")
        search = f"{Path(sys.executable).parent}:/usr/local/bin:/usr/bin:/bin"       # uv's Python has PX4's packages
        extra = {}
    calling = {name: value for name, value in os.environ.items() if name.upper() in keep}
    env = calling | extra | env
    file = Path(folder) / "step.sh"
    file.write_text(f"set -eo pipefail\nexport PATH={':'.join([*path, search])}\n{script}\n", newline="\n")
    with (open(log, "wb") if log else open(os.devnull, "wb")) as output:
        done = subprocess.run([str(bash), *(["-l"] if windows() else []), file.as_posix()], cwd=folder, env=env,
                              stdin=subprocess.DEVNULL, stdout=output if log else subprocess.PIPE, stderr=subprocess.STDOUT)
    text = (Path(log).read_bytes() if log else done.stdout).decode(errors="replace")
    if done.returncode:
        raise RuntimeError("The flight controller build failed" + (f". Full log: {log}" if log else "")
                           + "\n" + "\n".join(text.splitlines()[-30:]))
    return text


def tools(folder):
    """The identity of every tool a build uses."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    listing = shell(TOOLS + RUNTIME[platform.system()], folder, {})
    found = dict(line.split("|", 1) for line in listing.splitlines() if "|" in line)
    found["moon"] = prereqs.locate("moon")[1] if prereqs.locate("moon") else "none"
    return found


def repository_stub(folder, commit):
    """Just enough of a Git repository for PX4 to read its commit. The version it reports then depends only on that."""
    git = folder / ".git"
    header = b"DIRC" + struct.pack(">II", 2, 0)
    for path, data in {
        "HEAD": commit.encode() + b"\n",
        "config": b"[core]\n\trepositoryformatversion = 0\n\tbare = false\n",
        "index": header + hashlib.sha1(header).digest(),
    }.items():
        if not (git / path).is_file() or (git / path).read_bytes() != data:
            git.mkdir(parents=True, exist_ok=True)
            (git / path).write_bytes(data)
    for name in ("objects", "refs"):
        (git / name).mkdir(parents=True, exist_ok=True)


def stamp(path):
    state = os.lstat(path)
    return [state.st_size, state.st_mtime_ns]


def snapshot(source, target, record):
    """Make ``target`` hold exactly the files in ``record``, leaving unchanged ones alone so they are not recompiled."""
    source, target = Path(source), Path(target)
    index = target.with_name(target.name + ".json")
    known = json.loads(index.read_text()) if index.is_file() else {}
    index.unlink(missing_ok=True)       # An interrupted copy starts over.
    wanted = {member["path"]: member for member in record["files"]}
    for path in known.keys() - wanted.keys():
        (target / path).unlink(missing_ok=True)

    def copy(member):
        path = member["path"]
        old, file = known.get(path), target / path
        if old and old["member"] == member and os.path.lexists(file) and stamp(file) == old["stamp"]:
            return path, old
        file.parent.mkdir(parents=True, exist_ok=True)
        file.unlink(missing_ok=True)
        if member["kind"] == "link":
            file.symlink_to(member["target"])
        else:
            data = (source / path).read_bytes()
            if hashlib.sha256(data).hexdigest() != member["sha256"]:
                raise RuntimeError(f"{path} changed while it was being copied. Run the build again.")
            file.write_bytes(data)
            if member["mode"] == "100755" and os.name != "nt":
                file.chmod(0o755)
        return path, dict(member=member, stamp=stamp(file))

    if not known and target.exists():
        remove(target)
    target.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(min(32, 2 * (os.cpu_count() or 4))) as pool:
        copied = dict(pool.map(copy, record["files"], chunksize=64))
    for prefix, commit in record["commits"].items():
        repository_stub(target / prefix, commit)
    index.write_text(json.dumps(copied))


def remove(folder):
    """Delete a folder, including the read-only files that Windows otherwise refuses to delete."""
    def writable(function, path, _):
        os.chmod(path, stat.S_IWRITE)
        function(path)
    if Path(folder).exists():
        shutil.rmtree(folder, onexc=writable)


def compile(work, env, symbols):
    """Build the private copy and stage the result. Returns the staged folder and the number of compiler runs."""
    source, build, staged = work / "source", work / "source/build" / TARGET, work / "staged"
    compilers, count = work / "compilers", work / "compiles.txt"
    compilers.mkdir(parents=True, exist_ok=True)
    for name in ("cc", "c++", "gcc", "g++", "ccache"):
        text = (CCACHE if name == "ccache" else COMPILER).format(shell="/usr/bin/mksh" if windows() else "/bin/sh", name=name)
        if not (compilers / name).is_file() or (compilers / name).read_text() != text:
            (compilers / name).write_text(text, newline="\n")
            (compilers / name).chmod(0o755)
    count.write_bytes(b"")
    # GIT_SUBMODULES_ARE_EVIL is PX4's name for building the dependencies as they are.
    settings = env | dict(GIT_SUBMODULES_ARE_EVIL="1", UAVIARY_COMPILES=spelled(count))
    shell(f"cd '{spelled(source)}'\nmake {TARGET}", work, settings, work / "build.log", [spelled(compilers)])

    remove(staged)
    (staged / "bin").mkdir(parents=True)
    program = "px4.exe" if windows() else "px4"
    copy = "strip -o" if symbols == "strip" else "cp"
    lines = [f"B='{spelled(build)}' D='{spelled(staged)}'",
             f'{copy} "$D/bin/{program}" "$B/bin/{program}"' if symbols == "strip" else
             f'{copy} "$B/bin/{program}" "$D/bin/{program}"',
             'cp "$B/bin/px4-alias.sh" "$D/bin/"' if windows() else
             'cp -P "$B"/bin/px4-* "$D/bin/"']         # one link for each PX4 command
    if windows():
        # PX4 runs its start-up script with /bin/sh, which is this folder once Cygwin's library is in it.
        lines += ['cp /usr/bin/mksh.exe "$D/bin/sh.exe"',
                  'for program in "$D"/bin/*.exe; do ldd "$program"; done | awk \'/\\/usr\\/bin\\/cyg/{print $3}\' | sort -u |'
                  ' while read library; do cp "$library" "$D/bin/"; done']
    # What PX4 was compiled from decides which licences belong with it.
    lines += ['cd "$B" && ninja -t deps | grep "^ " | sed "s/^ *//" | sort -u > ' + f"'{spelled(work / 'used.txt')}'"]
    shell("\n".join(lines), work, {})
    shutil.copytree(build / "etc", staged / "rootfs/etc")
    notices.write(staged, source, (work / "used.txt").read_text().splitlines(), spelled(source),
                  prereqs.cygwin_root() if windows() else None)
    return staged, len(count.read_text().splitlines())


def identify(root, config, env=None):
    """The complete input record of a build."""
    root = Path(root)
    env = os.environ if env is None else env
    record = inputs.capture(root, config=config, platform=f"{platform.system()}-{platform.machine()}".lower(), flags=FLAGS,
                            tools=tools(root / "out/controller" / config), env=env)
    return record


def build(root, config, *, env=None, fresh=False, reason="new build"):
    """Compile the controller. ``fresh`` discards earlier compiled files. Returns the receipt's controller record."""
    root = Path(root).resolve()
    if " " in str(root) or "'" in str(root):
        raise RuntimeError(f"PX4 cannot be built in a folder whose path has spaces or apostrophes: {root}")
    env = os.environ if env is None else env
    work = root / "out/controller" / config
    record = identify(root, config, env)
    key = inputs.controller_key(record)
    # Ninja notices changed files, but not a different compiler or different settings.
    recipe = {name: value for name, value in record.items() if name not in ("commits", "files_sha256")}
    settings = work / "settings.json"
    if fresh or not settings.is_file() or json.loads(settings.read_text()) != recipe:
        remove(work / "source/build")
    settings.unlink(missing_ok=True)
    source = inputs.inventory(root / inputs.PX4, inputs.GENERATED[inputs.PX4])
    snapshot(root / inputs.PX4, work / "source", source)
    staged, compiled = compile(work, inputs.build_environment(env), inputs.symbols(env))
    settings.write_text(json.dumps(recipe))
    if inputs.controller_key(identify(root, config, env)) != key:
        remove(staged)
        raise RuntimeError("The flight controller's source or tools changed during the build. Run it again.")
    digest = manifest.create(staged, key)
    payload = work / "payload"
    try:
        remove(payload)
    except PermissionError as error:
        raise RuntimeError(f"{payload} is in use. Stop the flight that is using it, then build again.") from error
    staged.rename(payload)
    manifest.verify(payload, key)
    return dict(key=key, manifest_sha256=digest, origin="built", compile_count=compiled, reason=reason)
