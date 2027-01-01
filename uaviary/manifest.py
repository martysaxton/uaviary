"""The exact contents of a finished flight controller.

``manifest.json`` lists every file with its size and SHA-256. A folder is used only when it matches completely.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat

NAME = "manifest.json"
MODES = [("file", "100644"), ("file", "100755"), ("link", "120000")]


def unique(pairs):
    """For json's ``object_pairs_hook``: refuse a name that appears twice."""
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("a name appears twice")
    return record


def contents(root, all=False):
    """{path: folder entry} for every file and link below ``root``, without the manifest itself unless ``all``."""
    found, folders = {}, [Path(root)]
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    folders.append(Path(entry.path))
                else:
                    found[Path(entry.path).relative_to(root).as_posix()] = entry
    if not all:
        found.pop(NAME, None)
    return found


def member(root, path):
    file = Path(root) / path
    state = os.lstat(file)
    if stat.S_ISLNK(state.st_mode):
        target = os.readlink(file).replace("\\", "/")
        if not (file.parent / target).resolve().is_relative_to(Path(root).resolve()):
            raise ValueError(f"{path} points outside the controller folder")
        return dict(path=path, kind="link", mode="120000", size=len(target.encode()), target=target,
                    sha256=hashlib.sha256(target.encode()).hexdigest())
    if not stat.S_ISREG(state.st_mode):
        raise ValueError(f"{path} is not an ordinary file")
    # Windows has no executable permission. There it follows from the name.
    runs = file.suffix in (".exe", ".dll") if os.name == "nt" else state.st_mode & stat.S_IXUSR
    data = file.read_bytes()
    return dict(path=path, kind="file", mode="100755" if runs else "100644", size=len(data),
                sha256=hashlib.sha256(data).hexdigest())


def members(root, paths):
    with ThreadPoolExecutor(16) as pool:
        return list(pool.map(lambda path: member(root, path), sorted(paths)))


def create(root, key):
    """Write the manifest for everything in ``root``. Returns the manifest's SHA-256."""
    root = Path(root)
    record = dict(schema=1, controller_key=key, files=members(root, contents(root)))
    data = json.dumps(record, indent=1, sort_keys=True).encode() + b"\n"
    (root / NAME).write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def read(data):
    """The parsed manifest and {path: member}. ValueError when it is malformed."""
    try:
        record = json.loads(data, object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{NAME} is damaged: {error}") from None
    if not isinstance(record, dict) or record.keys() != {"schema", "controller_key", "files"} or record["schema"] != 1:
        raise ValueError(f"{NAME} is not a version 1 manifest")
    listed, folded = {}, set()
    for item in record["files"] if isinstance(record["files"], list) else [None]:
        path = item.get("path") if isinstance(item, dict) else None
        if not isinstance(path, str) or not path or path != PurePosixPath(path).as_posix() or "\\" in path \
                or ":" in path or PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
            raise ValueError(f"{NAME} lists an unsafe path: {path!r}")
        if (item.get("kind"), item.get("mode")) not in MODES:
            raise ValueError(f"{NAME} has a wrong kind or mode for {path}")
        if path.casefold() in folded:
            raise ValueError(f"{NAME} lists {path} twice")
        folded.add(path.casefold())
        listed[path] = item
    return record, listed


def verify(root, key):
    """Check every file against the manifest. Returns the manifest's SHA-256, or raises ValueError naming what is wrong."""
    root = Path(root)
    try:
        data = (root / NAME).read_bytes()
    except FileNotFoundError:
        raise ValueError(f"{root / NAME if root.exists() else root} is missing") from None
    record, listed = read(data)
    if record["controller_key"] != key:
        raise ValueError(f"{root} was built from different source, tools or settings")
    present = contents(root)
    if missing := listed.keys() - present.keys():
        raise ValueError(f"{root} is missing {', '.join(sorted(missing))}")
    if extra := present.keys() - listed.keys():
        raise ValueError(f"{root} has files that are not in its manifest: {', '.join(sorted(extra))}")
    for item in members(root, listed):
        if item != listed[item["path"]]:
            raise ValueError(f"{root / item['path']} differs from its manifest")
    return hashlib.sha256(data).hexdigest()
