"""Generate offline redistribution notices from the PyInstaller build records."""

import ast
import platform
import re
import subprocess
import sys
import sysconfig
from importlib.metadata import distributions
from pathlib import Path

SOURCES = Path(__file__).resolve().with_name("notices")
DIRECTORY = "THIRD-PARTY-NOTICES"


def build_inputs(work):
    """Use sources, not import names (WinRT shares a namespace across wheels)."""
    sources = set()
    native = {}
    for table, index in (("PYZ", 1), ("COLLECT", 0)):
        records = ast.literal_eval(
            (work / f"{table}-00.toc").read_text(encoding="utf-8")
        )
        for name, source, kind in records[index]:
            if not source or kind == "SYMLINK":
                continue
            path = Path(source)
            if "site-packages" in path.parts:
                sources.add(path)
            elif kind in ("BINARY", "EXTENSION"):
                native[name] = path.resolve()
    return sources, native


def wheel_notices(sources, files):
    required = {
        "bleak",
        "pyqtgraph",
        "qasync",
        "numpy",
        "pyside6-essentials",
        "shiboken6",
        "pyserial",
        "pyinstaller",
    }
    required.add("winrt-runtime" if sys.platform == "win32" else "dbus-fast")
    versions = {}
    for dist in distributions():
        name = re.sub(r"[-_.]+", "-", dist.name.lower())
        paths = {Path(p.locate()): p for p in dist.files or []}
        used = sources.intersection(paths)
        if not used and name != "pyinstaller":
            continue
        sources.difference_update(used)
        versions[name] = dist.version
        binaries = sorted(
            paths[p].as_posix()
            for p in used
            if re.search(r"\.(dll|pyd|so)(\.|$)", p.name, re.IGNORECASE)
        )
        if binaries:
            files[f"{name}/native-files.txt"] = ("\n".join(binaries) + "\n").encode()
        notices = {}
        for path, relative in paths.items():
            if ".." in relative.parts or relative.is_absolute():
                continue
            if (
                re.match(
                    r"(?i)^(licen[cs]e|copying|notice|copyright)([._-]|$)", path.name
                )
                or "licenses" in relative.parts
                or path.name.endswith(".spdx.json")
                or "CC-BY license" in path.name
            ):
                notices[f"{name}/{relative}"] = path.read_bytes()
        if name in {"pyside6-essentials", "shiboken6"}:
            if not dist.version.startswith("6.12."):
                raise ValueError(f"Refresh Qt 6.12 attributions for {dist.version}")
            notices[f"{name}/METADATA"] = dist.read_text("METADATA").encode()
        elif name == "pyserial" and dist.version == "3.5":
            notices["pyserial/LICENSE.txt"] = (
                SOURCES / "pyserial-3.5.txt"
            ).read_bytes()
        elif name.startswith("winrt-"):
            notices[f"{name}/LICENSE.txt"] = (SOURCES / "pywinrt.txt").read_bytes()
        elif not any(
            Path(p).name.lower().startswith(("license", "copying", "licence"))
            for p in notices
        ):
            raise ValueError(f"No license for bundled distribution {name}")
        files.update(notices)
    if sources or required - versions.keys():
        raise ValueError(
            f"Unmatched frozen files {sources}, missing distributions {required - versions.keys()}"
        )
    return versions


def linux_notices(native, files):
    paths = sorted(set(map(str, native.values())))
    result = subprocess.check_output(["dpkg-query", "-S", *paths], text=True)
    owners = {}
    for line in result.splitlines():
        package, path = line.split(": ", 1)
        owners[path] = package.split(":")[0]
    for package in set(owners.values()):
        files[f"system/{package}/copyright"] = (
            Path("/usr/share/doc") / package / "copyright"
        ).read_bytes()
    for path in Path("/usr/share/common-licenses").iterdir():
        files[f"common-licenses/{path.name}"] = path.read_bytes()
    return [f"{name}  ({owners[str(path)]})" for name, path in sorted(native.items())]


def collect(work):
    sources, native = build_inputs(work)
    files = {}
    versions = wheel_notices(sources, files)
    extras = [
        "GPL-3",
        "LGPL-3",
        "Qt-6.12-attributions.txt",
        "OpenSSL-3.txt",
        "libffi.txt",
    ]
    if sys.platform == "win32":
        python_license = Path(sys.base_prefix) / "LICENSE.txt"
        libraries = sorted(native)
    else:
        python_license = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
        libraries = linux_notices(native, files)
        extras.extend(
            [
                "ICU-73.txt",
                "AppImage-20251108.txt",
                "musl.txt",
                "libfuse.txt",
                "squashfuse.txt",
                "zstd.txt",
                "zlib.txt",
            ]
        )
    files["Python/LICENSE.txt"] = python_license.read_bytes()
    for name in extras:
        files[name] = (SOURCES / name).read_bytes()
    index = [
        f"Python {platform.python_version()}",
        *(f"{name} {version}" for name, version in sorted(versions.items())),
        "",
        "Qt, PySide6 and Shiboken6 are used under the GNU LGPL version 3.",
        "Copyright (C) The Qt Company Ltd. and contributors. See LGPL-3 and GPL-3.",
        "https://download.qt.io/official_releases/QtForPython/ and https://download.qt.io/official_releases/qt/",
        "The Qt attributions include optional components. AppImage notices apply only to AppImage.",
        "",
        "Native files outside Python wheels (includes Python runtime dependencies)",
        *libraries,
    ]
    files["INDEX.txt"] = ("\n".join(index) + "\n").encode()
    if not all(files.values()):
        raise ValueError("Empty third-party notice")
    return files


def write(app, files):
    for name, data in files.items():
        dest = app / DIRECTORY / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def verify(app, files):
    for name, data in files.items():
        if (app / DIRECTORY / name).read_bytes() != data:
            raise ValueError(f"Incorrect third-party notice: {name}")


if __name__ == "__main__":
    action, work, app = sys.argv[1:]
    notices = collect(Path(work))
    if action == "generate":
        write(Path(app), notices)
    verify(Path(app), notices)
    print(f"Verified {len(notices)} third-party notices and metadata files")
