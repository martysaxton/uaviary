"""Receipts say exactly what a preparation used and made, so a flight can refuse anything that has changed since."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform

from . import dependencies, inputs, manifest

NAME = "receipt.json"
FIELDS = {"schema", "target", "config", "platform", "uaviary_revision", "source_digest", "dirty", "dependencies", "engine",
          "tools", "recipe_digest", "controller", "products"}
CONTROLLER = {"key", "manifest_sha256", "origin", "compile_count", "reason"}
# A new file counts as source in these folders, and directly in the checkout, where uv, moon and compilers look for settings.
SOURCE_FOLDERS = {".config", ".moon", "deps", "headless", "notices", "samples", "uaviary", "unreal"}
OWN_KINDS = {".py", ".png", ".json"}        # directly in the checkout these are pilots, pictures and courses
SETTINGS = {"moon.json", "global.json"}     # except these
SHOWN = 5


def folder(root, target, config):
    return Path(root) / "out" / target / (config if target == "runtime" else "")


def host():
    return f"{platform.system()}-{platform.machine()}".lower()


def is_source(path):
    """Whether a new file could change a build or a flight. Any other belongs to the user, such as a pilot."""
    folder, inside, _ = path.lower().partition("/")
    return folder in SOURCE_FOLDERS if inside else Path(folder).suffix not in OWN_KINDS or folder in SETTINGS


def own_files(root):
    """[path, mode, SHA-256] of each of Uaviary's own files, including new source files that Git does not track yet."""
    modes = inputs.git_state(("", root))[2]
    new = dependencies.git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    return [[path, modes.get(path, "100644"), hashlib.sha256((root / path).read_bytes()).hexdigest()]
            for path in sorted({*modes, *filter(is_source, filter(None, new))})
            if modes.get(path) != "160000" and (root / path).is_file()]


def edits(root):
    """Every file here and below ``deps`` that differs from its commit, and every dependency at another commit."""
    def edited(item):
        prefix, folder = item
        listing = dependencies.git(folder, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all",
                                   "--ignore-submodules=dirty")
        found = [(entry[:2], entry[3:]) for entry in listing.split("\0") if entry]
        return [f"{prefix}/{path}" if prefix else path for state, path in found if state != "??" or prefix or is_source(path)]

    with ThreadPoolExecutor(8) as pool:
        return sorted(path for found in pool.map(edited, inputs.repositories(root).items()) for path in found)


def sources(root):
    """The commits and exact contents of Uaviary and everything below ``deps``."""
    root = Path(root)

    def dependency(item):
        path, (url, pin) = item
        found = inputs.inventory(root / path, inputs.GENERATED.get(path, frozenset()))
        return path, dict(url=url, pin=pin, revision=found["commits"][""], nested={
            name: commit for name, commit in found["commits"].items() if name}, digest=inputs.digest(found["files"]))

    with ThreadPoolExecutor(8) as pool:
        found = dict(pool.map(dependency, dependencies.declared(root).items()))
    own = own_files(root)
    return dict(uaviary_revision=dependencies.git(root, "rev-parse", "HEAD").strip(), dirty=bool(edits(root)),
                dependencies=found, source_digest=inputs.digest([own, {path: item["digest"] for path, item in found.items()}]))


def difference(root, record, current):
    """What changed after a build, for people to read."""
    found = edits(root)
    # Git's own ignored files count in a dependency, but Git does not name them.
    found += [path for path, item in current["dependencies"].items() if item != record["dependencies"].get(path)
              and not any(f"{name}/".startswith(f"{path}/") for name in found)]
    if record["uaviary_revision"] != current["uaviary_revision"]:
        found.insert(0, f"commit {current['uaviary_revision'][:7]} instead of {record['uaviary_revision'][:7]}")
    more = f" and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    if record["dirty"]:
        return f"It was built with local edits. Edited now: {', '.join(found[:SHOWN]) or 'nothing'}{more}"
    return f"Changed: {', '.join(found[:SHOWN])}{more}"


def discard(root, target, config="development"):
    """Forget an earlier result before making a new one, so a failure cannot leave it looking current."""
    (folder(root, target, config) / NAME).unlink(missing_ok=True)


def files(out, place):
    """Every file of a product, with paths relative to the receipt's folder."""
    prefix = Path(place).relative_to(out).as_posix()
    return manifest.members(out, [f"{prefix}/{path}" for path in manifest.contents(place, all=True)])


def issue(root, target, config, controller, engine, tools, recipe_digest, products):
    """Write the receipt for finished products. Returns its path."""
    out = folder(root, target, config)
    inventory = {name: dict(path=Path(place).relative_to(out).as_posix(), files=files(out, place))
                 for name, place in products.items()}
    record = dict(schema=1, target=target, config=config, platform=host(), **sources(root), engine=engine, tools=dict(tools),
                  recipe_digest=recipe_digest, controller=dict(controller), products=inventory)
    draft = out / (NAME + ".new")
    draft.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(draft, out / NAME)
    return out / NAME


def verify(root, path, release=False):
    """The receipt's record, once the sources and every product still match it. Raises ValueError otherwise."""
    root, path = Path(root), Path(path)
    remedy = "Prepare again with: moon run uaviary:sample"
    try:
        record = json.loads(path.read_bytes(), object_pairs_hook=manifest.unique)
    except FileNotFoundError:
        raise ValueError(f"{path} is missing. {remedy}") from None
    except ValueError as error:
        raise ValueError(f"{path} is damaged: {error}. {remedy}") from None
    if not isinstance(record, dict) or record.keys() != FIELDS or record["schema"] != 1:
        raise ValueError(f"{path} is not a version 1 receipt. {remedy}")
    if record["target"] not in ("sample", "runtime") or record["config"] not in ("development", "shipping") \
            or folder(root, record["target"], record["config"]).resolve() != path.parent.resolve():
        raise ValueError(f"{path} describes another build. {remedy}")
    if record["platform"] != host():
        raise ValueError(f"{path} was made for {record['platform']}. {remedy}")
    products = record["products"]
    if not isinstance(products, dict) or "controller" not in products or not CONTROLLER <= record["controller"].keys():
        raise ValueError(f"{path} does not describe a complete build. {remedy}")
    for name, product in products.items():
        place = path.parent / product["path"]
        if not place.resolve().is_relative_to(path.parent.resolve()):
            raise ValueError(f"{path} names {name} outside its folder. {remedy}")
        wanted = {item["path"]: item for item in product["files"]}
        present = {item["path"]: item for item in files(path.parent, place)} if place.is_dir() else {}
        if different := wanted.keys() ^ present.keys():
            raise ValueError(f"{name} has missing or unexpected files: {', '.join(sorted(different)[:5])}. {remedy}")
        if changed := [item for item in present if present[item] != wanted[item]]:
            raise ValueError(f"{', '.join(changed[:5])} changed after the build. {remedy}")
    current = sources(root)
    if any(record[name] != value for name, value in current.items()):
        raise ValueError(f"The source has changed since this build. {difference(root, record, current)}. {remedy}")
    if release and record["dirty"]:
        raise ValueError("This build includes local edits, so it cannot stand for a released revision")
    return record
