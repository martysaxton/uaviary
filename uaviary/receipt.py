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


def folder(root, target, config):
    return Path(root) / "out" / target / (config if target == "runtime" else "")


def host():
    return f"{platform.system()}-{platform.machine()}".lower()


def own_files(root):
    """[path, mode, SHA-256] of each of Uaviary's own files, including new ones that Git does not track yet."""
    modes = {path: mode for path, mode in inputs.git_state(("", root))[2].items()}
    listed = dependencies.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return [[path, modes.get(path, "100644"), hashlib.sha256((root / path).read_bytes()).hexdigest()]
            for path in sorted(set(filter(None, listed))) if modes.get(path) != "160000" and (root / path).is_file()]


def sources(root):
    """The commits and exact contents of Uaviary and everything below ``deps``."""
    root = Path(root)

    def dependency(item):
        path, (url, pin) = item
        found = inputs.inventory(root / path, inputs.GENERATED.get(path, frozenset()))
        return path, dict(url=url, pin=pin, revision=found["commits"][""], nested={
            name: commit for name, commit in found["commits"].items() if name}, digest=inputs.digest(found["files"]))

    def changed(repository):
        return bool(dependencies.git(repository, "status", "--porcelain", "--ignore-submodules=none").strip())

    every = inputs.repositories(root)
    with ThreadPoolExecutor(8) as pool:
        edited = pool.map(changed, every.values())
        found = dict(pool.map(dependency, dependencies.declared(root).items()))
        own = own_files(root)
        return dict(uaviary_revision=dependencies.git(root, "rev-parse", "HEAD").strip(), dirty=any(edited),
                    dependencies=found, source_digest=inputs.digest([own, {path: item["digest"] for path, item in found.items()}]))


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
    for name, value in sources(root).items():
        if record[name] != value:
            raise ValueError(f"The source has changed since this build ({name}). {remedy}")
    if release and record["dirty"]:
        raise ValueError("This build includes local edits, so it cannot stand for a released revision")
    return record
