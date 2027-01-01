"""Run the tag publishing script against simulated assets and a local gh stub."""

import hashlib
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion import __version__

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/release.sh"


@pytest.mark.skipif(os.name != "posix", reason="Linux release job")
@pytest.mark.parametrize(
    "case",
    [
        "ok",
        "mismatch",
        "missing",
        "corrupt",
        "moved",
        "zip-corrupt",
        "no-linux",
        "no-windows",
        "no-arm-linux",
        "no-arm-windows",
        "swapped-arch",
        "arm-corrupt",
        "partial",
        "duplicate",
        "extra",
        "swapped",
    ],
)
def test_release_assets(tmp_path, case):
    version = __version__
    files = [
        f"t3-companion-{version}-x86_64.AppImage",
        f"t3-companion_{version}-1_amd64.deb",
        f"t3-companion-{version}-1.x86_64.rpm",
        f"t3-companion-{version}-x86_64.flatpak",
        f"t3-companion-{version}-aarch64.AppImage",
        f"t3-companion_{version}-1_arm64.deb",
        f"t3-companion-{version}-1.aarch64.rpm",
        f"t3-companion-{version}-aarch64.flatpak",
        f"t3-companion-{version}-windows-x64.zip",
        f"t3-companion-{version}-windows-arm64.zip",
    ]
    for name in files:
        (tmp_path / name).write_bytes(name.encode())
    sums = tmp_path / "SHA256SUMS"
    expected = [f"{hashlib.sha256(n.encode()).hexdigest()}  {n}" for n in files]
    linux, arm, windows, win_arm = (
        expected[:4],
        expected[4:8],
        expected[8:9],
        expected[9:],
    )
    if case == "swapped-arch":
        linux[0], arm[0] = arm[0], linux[0]
    if case == "arm-corrupt":
        (tmp_path / files[4]).write_bytes(b"bad")
    if case == "partial":
        linux.pop()
    if case == "duplicate":
        windows *= 2
    if case == "extra":
        linux.extend(windows)
    if case == "swapped":
        linux[0], windows[0] = windows[0], linux[0]
    for target, entries, skip in [
        ("linux-x86_64", linux, "no-linux"),
        ("linux-aarch64", arm, "no-arm-linux"),
        ("windows-x64", windows, "no-windows"),
        ("windows-arm64", win_arm, "no-arm-windows"),
    ]:
        if case != skip:
            (tmp_path / f"SHA256SUMS.{target}").write_text(
                "\n".join(reversed(entries)) + "\n"
            )
    if case == "zip-corrupt":
        (tmp_path / files[-1]).write_bytes(b"bad")
    if case == "missing":
        (tmp_path / files[-1]).unlink()
    if case == "corrupt":
        (tmp_path / files[0]).write_bytes(b"bad")
    stub = tmp_path / "gh"
    stub.write_text("""#!/bin/sh
if [ "$1" = api ]; then echo test-sha; else printf '%s\\n' "$@" > published; fi
""")
    stub.chmod(0o755)
    result = subprocess.run(
        [str(SCRIPT), version],
        cwd=tmp_path,
        check=False,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "GITHUB_REPOSITORY": "example/project",
            "GITHUB_REF_NAME": "vwrong" if case == "mismatch" else f"v{version}",
            "GITHUB_SHA": "other" if case == "moved" else "test-sha",
        },
    )
    published = tmp_path / "published"
    if case != "ok":
        assert result.returncode and not published.exists()
        return
    assert result.returncode == 0
    args = published.read_text().splitlines()
    assert args[:3] == ["release", "create", f"v{version}"]
    assert "--generate-notes" in args and "--verify-tag" in args
    assert args[-11:] == [*files, "SHA256SUMS"]
    assert sums.read_text().splitlines() == expected


@pytest.mark.parametrize("failure", [None, "simulator", "notice"])
@pytest.mark.parametrize("arch", ["x64", "arm64"])
def test_windows_manifest_after_smoke_tests(tmp_path, monkeypatch, failure, arch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    main = runpy.run_path(str(SCRIPT.with_name("windows.py")))["main"]
    monkeypatch.setattr(
        main.__globals__["third_party"], "collect", lambda _: {"bleak/LICENSE": b"test"}
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXPECTED_ARCH", arch)
    main.__globals__["sysconfig"] = SimpleNamespace(
        get_platform=lambda: "win-amd64" if arch == "x64" else "win-arm64"
    )
    main.__globals__["sys"] = SimpleNamespace(
        platform="win32", maxsize=2**63 - 1, executable=sys.executable
    )
    Path("LICENSE").write_text("test license")
    out = Path("dist/windows")
    app = out / "T3-Companion"
    app.mkdir(parents=True)
    manifest = out / f"SHA256SUMS.windows-{arch}"
    manifest.write_text("stale")
    models = []

    def run(args, **kwargs):
        assert kwargs["check"] and not manifest.exists()
        if "PyInstaller" in args:
            (app / "T3-Companion.exe").write_bytes(b"demo")
            return
        assert Path(args[0]).is_file() and args[2] == "--smoke-test"
        models.append(args[1])
        if failure == "simulator" and args[1] == "--demo-b50":
            raise subprocess.CalledProcessError(1, args)

    main.__globals__["subprocess"] = SimpleNamespace(run=run)
    if failure == "notice":
        unpack = shutil.unpack_archive

        def corrupt(archive, tmp):
            unpack(archive, tmp)
            (Path(tmp) / app.name / "THIRD-PARTY-NOTICES/bleak/LICENSE").write_bytes(
                b"bad"
            )

        monkeypatch.setattr(shutil, "unpack_archive", corrupt)
        with pytest.raises(ValueError, match="Incorrect third-party notice"):
            main()
        assert not manifest.exists() and not models
        return
    if failure == "simulator":
        with pytest.raises(subprocess.CalledProcessError):
            main()
        assert not manifest.exists()
    else:
        main()
        archive = out / f"t3-companion-{__version__}-windows-{arch}.zip"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert manifest.read_bytes() == f"{digest}  {archive.name}\n".encode()
    assert models == ["--demo", "--demo-xt369p", "--demo-b50"]


def test_wheel_missing_license(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from importlib.metadata import PathDistribution

    import third_party

    metadata = tmp_path / "pyqtgraph-1.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: pyqtgraph\nVersion: 1\n")
    (tmp_path / "module.py").touch()
    (metadata / "RECORD").write_text("module.py,,\nCC-BY license.txt,,\n")
    (tmp_path / "CC-BY license.txt").write_text("data only")
    monkeypatch.setattr(
        third_party, "distributions", lambda: [PathDistribution(metadata)]
    )
    with pytest.raises(
        ValueError, match="No license for bundled distribution pyqtgraph"
    ):
        third_party.wheel_notices({tmp_path / "module.py"}, {})


def test_build_inventory(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import third_party

    module = tmp_path / "site-packages/bleak/__init__.py"
    lib = tmp_path / "libfoo.so"
    (tmp_path / "PYZ-00.toc").write_text(
        repr(("archive", [("bleak", str(module), "PYMODULE")]))
    )
    (tmp_path / "COLLECT-00.toc").write_text(
        repr(([("libfoo", str(lib), "BINARY"), ("alias", "libfoo", "SYMLINK")],))
    )
    assert third_party.build_inputs(tmp_path) == ({module}, {"libfoo": lib.resolve()})


@pytest.mark.skipif(os.name != "posix", reason="Linux packaging")
@pytest.mark.parametrize(
    "kernel,deb,expected,valid",
    [
        ("x86_64", "amd64", "x86_64", True),
        ("aarch64", "arm64", "aarch64", True),
        ("aarch64", "armhf", "aarch64", False),
        ("armv7l", "armhf", "armv7l", False),
        ("x86_64", "amd64", "aarch64", False),
    ],
)
def test_linux_architecture(kernel, deb, expected, valid):
    result = subprocess.run(
        [
            "bash",
            "-ec",
            """
            uname() { if [[ $1 == -m ]]; then echo "$KERNEL"; else echo Linux; fi; }
            dpkg() { echo "$DEB"; }
            source "$1"
            echo "$arch $deb_arch"
            """,
            "bash",
            str(SCRIPT.parent / "linux/arch.sh"),
        ],
        check=False,
        env={**os.environ, "KERNEL": kernel, "DEB": deb, "EXPECTED_ARCH": expected},
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) == valid
    if valid:
        assert result.stdout.strip() == f"{kernel} {deb}"
