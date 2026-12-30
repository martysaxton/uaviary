"""Collect the licences of everything in a built flight controller.

What is in it is found, not listed by hand: PX4's libraries from what the build compiled, and Cygwin's packages from
Cygwin's own record of which package installed each file. An unknown part stops the build, so nothing is included
without its licence.
"""

import gzip
import hashlib
from pathlib import Path
import re
import shutil
import urllib.parse
import urllib.request

OWN = Path(__file__).resolve().parent / "licenses"

# (what it is, licence, folder for its texts, files with the texts)
ALWAYS = [
    ("PX4 Autopilot (https://px4.io), with changes for Uaviary", "BSD-3-Clause", "PX4", ["LICENSE"]),
    ("MAVLink generated code", "MIT (the generated code, not the generator)", "MAVLink",
     ["src/modules/mavlink/mavlink/COPYING"]),
]
# PX4's nested libraries. Where one offers a choice of licence, the permissive one is taken.
LIBRARIES = {
    "src/drivers/gps/devices": ("PX4 GPS drivers", "BSD-3-Clause", "PX4-GPS-drivers", ["LICENSE.md"]),
    "src/lib/cdrstream/cyclonedds": ("Eclipse Cyclone DDS", "Eclipse Distribution License 1.0 (BSD-3-Clause)",
                                     "cyclonedds", ["LICENSE", "NOTICE.md"]),
    "src/lib/heatshrink/heatshrink": ("heatshrink", "ISC", "heatshrink", ["LICENSE"]),
    "src/modules/zenoh/zenoh-pico": ("zenoh-pico", "Apache-2.0", "zenoh-pico", ["LICENSE", "NOTICE.md"]),
}
# Cygwin packages. The last item says whether the licence asks for the source to go along.
# "own:" texts are in uaviary/licenses, because Cygwin does not install them.
GCC = ["usr/share/doc/common-licenses/GPL-3.0", "own:GCC-RUNTIME-LIBRARY-EXCEPTION-3.1.txt"]
PACKAGES = {
    "cygwin": ("The Cygwin library", "LGPL-3.0-or-later with the Cygwin linking exception",
               ["usr/share/doc/Cygwin/CYGWIN_LICENSE", "usr/share/doc/common-licenses/LGPL-3.0",
                "usr/share/doc/common-licenses/GPL-3.0"], True),
    "libiconv2": ("GNU libiconv", "LGPL-2.1-or-later", ["usr/share/doc/libiconv/COPYING.LIB"], True),
    "libintl8": ("GNU gettext's libintl", "LGPL-2.1-or-later", ["usr/share/doc/gettext/COPYING.LIB"], True),
    "libgcc1": ("GCC's runtime library", "GPL-3.0-or-later with the GCC Runtime Library Exception 3.1", GCC, False),
    "libstdc++6": ("GCC's C++ library", "GPL-3.0-or-later with the GCC Runtime Library Exception 3.1", GCC, False),
    "mksh": ("mksh, the MirBSD Korn Shell (sh.exe)", "MirOS licence", ["own:mksh.txt"], False),
}


def used_libraries(checkout, used, prefix):
    """The nested repositories that any compiled file came from. ``prefix`` is the checkout as ``used`` spells it."""
    nested = {git.parent.relative_to(checkout).as_posix() for git in Path(checkout).rglob(".git")} - {"."}
    found = set()
    for file in used:
        if file.startswith(prefix + "/"):
            folder = Path(file[len(prefix) + 1:])
            owner = next((parent.as_posix() for parent in folder.parents if parent.as_posix() in nested), None)
            if owner:
                found.add(owner)
    if unknown := found - LIBRARIES.keys():
        raise RuntimeError(f"PX4 now includes code from {', '.join(sorted(unknown))}. Add its licence to uaviary/notices.py.")
    return sorted(found)


def owners(root, names):
    """The Cygwin packages that installed these files in /usr/bin."""
    wanted, found = {f"usr/bin/{name}": name for name in names}, {}
    for listing in (root / "etc/setup").glob("*.lst.gz"):
        with gzip.open(listing, "rt", errors="replace") as lines:
            for line in lines:
                if line.strip() in wanted:
                    found[wanted[line.strip()]] = listing.name.removesuffix(".lst.gz")
    if missing := set(names) - found.keys():
        raise RuntimeError(f"No Cygwin package installed {', '.join(sorted(missing))}")
    if unknown := set(found.values()) - PACKAGES.keys():
        raise RuntimeError(f"PX4 now needs Cygwin's {', '.join(sorted(unknown))}. Add its licence to uaviary/notices.py.")
    return sorted(set(found.values()))


def installed_version(root, package):
    found = re.search(rf"^{re.escape(package)} {re.escape(package)}-(\S+)\.tar\.", (root / "etc/setup/installed.db").read_text(), re.M)
    if not found:
        raise RuntimeError(f"Cygwin has no record of the version of {package}")
    return found[1]


def source_package(root, package, version):
    """The source of exactly the installed version, from Cygwin's download folder or the mirror it was installed from."""
    setup = dict(re.findall(r"^(\S+)\n\t(.+)$", (root / "etc/setup/setup.rc").read_text(), re.M))
    mirror = setup["last-mirror"]
    folder = next((item for item in Path(setup["last-cache"]).glob("*") if urllib.parse.unquote(item.name) == mirror), None)
    listing = folder / "x86_64/setup.ini" if folder else None
    if not listing or not listing.is_file():
        raise RuntimeError("Cygwin's package list is missing. Run Cygwin's setup program once, then build again.")
    entry = re.search(rf"^@ {re.escape(package)}\n(.*?)(?=^@ |\Z)", listing.read_text(errors="replace"), re.M | re.S)
    for block in re.split(r"^\[\w+\]\n", entry[1], flags=re.M) if entry else []:
        source = re.search(r"^source: (\S+) \d+ ([0-9a-f]+)$", block, re.M)
        if source and re.search(rf"^version: {re.escape(version)}$", block, re.M):
            break
    else:
        raise RuntimeError(f"Cygwin's package list has no source for {package} {version}. Update Cygwin with its setup "
                           "program, then build again.")
    path, sha512 = source.groups()
    local = folder / path
    if not local.is_file() or hashlib.sha512(local.read_bytes()).hexdigest() != sha512:
        with urllib.request.urlopen(mirror.rstrip("/") + "/" + path, timeout=120) as answer:
            data = answer.read()
        if hashlib.sha512(data).hexdigest() != sha512:
            raise RuntimeError(f"{path} from {mirror} does not match its checksum")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
    return local


def write(staged, checkout, used, prefix, cygwin=None):
    """Write LICENSES into the staged controller. ``used`` lists the files PX4 was compiled from."""
    out = Path(staged) / "LICENSES"
    parts = [(*part[:3], [Path(checkout) / name for name in part[3]]) for part in ALWAYS]
    for path in used_libraries(checkout, used, prefix):
        what, licence, folder, texts = LIBRARIES[path]
        parts.append((what, licence, folder, [Path(checkout) / path / name for name in texts]))
    sources = []
    if cygwin:
        names = [file.name for file in (Path(staged) / "bin").glob("*.dll")] + ["mksh.exe"]
        for package in owners(cygwin, names):
            what, licence, texts, with_source = PACKAGES[package]
            version = installed_version(cygwin, package)
            parts.append((what, licence, f"{package}-{version}",
                          [OWN / name[4:] if name.startswith("own:") else cygwin / name for name in texts]))
            if with_source:
                sources.append(source_package(cygwin, package, version))
    lines = ["Licences of the PX4 flight controller in this folder", ""]
    for what, licence, folder, texts in parts:
        (out / folder).mkdir(parents=True)
        for text in texts:
            shutil.copyfile(text, out / folder / text.name)
        lines += [what, f"    Licence: {licence}", f"    Texts: {folder}/ ({', '.join(text.name for text in texts)})", ""]
    if sources:
        (out / "source").mkdir()
        lines += ["The parts under the LGPL are separate files that you may replace. Their complete source is in source/:", ""]
        for source in sources:
            shutil.copyfile(source, out / "source" / source.name)
            lines.append(f"    {source.name}")
    (out / "README.txt").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
