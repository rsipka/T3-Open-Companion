"""Build and smoke-test the portable Windows x64 or ARM64 ZIP from the repository root."""

import hashlib
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

import third_party

from companion import __version__


def main():
    arch = {"win-amd64": "x64", "win-arm64": "arm64"}.get(sysconfig.get_platform())
    if (
        not arch
        or os.environ.get("EXPECTED_ARCH", arch) != arch
        or sys.platform != "win32"
        or sys.maxsize < 2**32
    ):
        raise SystemExit("Use matching x64 or ARM64 Windows Python.")
    out = Path("dist/windows").resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / f"SHA256SUMS.windows-{arch}"
    manifest.unlink(missing_ok=True)
    name = "T3-Companion"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--windowed",
            "--onedir",
            "--name",
            name,
            "--collect-submodules",
            "bleak",
            "--distpath",
            str(out),
            "companion/__main__.py",
        ],
        check=True,
    )
    shutil.copyfile("LICENSE", out / name / "LICENSE")
    notices = third_party.collect(Path("build") / name)
    third_party.write(out / name, notices)
    archive = shutil.make_archive(
        str(out / f"t3-companion-{__version__}-windows-{arch}"), "zip", out, name
    )
    # Exercise the actual archive from outside the source tree.
    with tempfile.TemporaryDirectory() as tmp:
        shutil.unpack_archive(archive, tmp)
        exe = Path(tmp) / name / (name + ".exe")
        if (exe.parent / "LICENSE").read_bytes() != Path("LICENSE").read_bytes():
            raise SystemExit("Missing or incorrect license in Windows ZIP")
        third_party.verify(exe.parent, notices)
        for model in ("--demo", "--demo-xt369p", "--demo-b50"):
            subprocess.run(
                [str(exe), model, "--smoke-test"],
                cwd=tmp,
                check=True,
                timeout=60,
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            )
    with open(archive, "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest.write_text(
        f"{digest}  {Path(archive).name}\n", encoding="ascii", newline="\n"
    )
    print(archive)


if __name__ == "__main__":
    main()
