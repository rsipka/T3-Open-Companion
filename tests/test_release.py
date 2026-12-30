"""Run the tag publishing script against simulated assets and a local gh stub."""

import hashlib
import os
import runpy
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
        f"t3-companion-{version}-windows-x64.zip",
    ]
    for name in files:
        (tmp_path / name).write_bytes(name.encode())
    sums = tmp_path / "SHA256SUMS"
    expected = [f"{hashlib.sha256(n.encode()).hexdigest()}  {n}" for n in files]
    win_sums = tmp_path / "SHA256SUMS.windows"
    linux = expected[:-1]
    windows = expected[-1:]
    if case == "partial":
        linux.pop()
    if case == "duplicate":
        windows *= 2
    if case == "extra":
        linux.extend(windows)
    if case == "swapped":
        linux[0], windows[0] = windows[0], linux[0]
    if case != "no-linux":
        sums.write_text("\n".join(reversed(linux)) + "\n")
    if case != "no-windows":
        win_sums.write_text("\n".join(windows) + "\n")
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
    assert args[-6:] == [*files, "SHA256SUMS"]
    assert sums.read_text().splitlines() == expected


@pytest.mark.parametrize("fail_second", [False, True])
def test_windows_manifest_after_smoke_tests(tmp_path, monkeypatch, fail_second):
    main = runpy.run_path(str(SCRIPT.with_name("windows.py")))["main"]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "AMD64")
    main.__globals__["sys"] = SimpleNamespace(
        platform="win32", maxsize=2**63 - 1, executable=sys.executable
    )
    Path("LICENSE").write_text("test license")
    out = Path("dist/windows")
    app = out / "T3-Companion"
    app.mkdir(parents=True)
    manifest = out / "SHA256SUMS.windows"
    manifest.write_text("stale")
    models = []

    def run(args, **kwargs):
        assert kwargs["check"] and not manifest.exists()
        if "PyInstaller" in args:
            (app / "T3-Companion.exe").write_bytes(b"demo")
            return
        assert Path(args[0]).is_file() and args[2] == "--smoke-test"
        models.append(args[1])
        if fail_second and len(models) == 2:
            raise subprocess.CalledProcessError(1, args)

    main.__globals__["subprocess"] = SimpleNamespace(run=run)
    if fail_second:
        with pytest.raises(subprocess.CalledProcessError):
            main()
        assert not manifest.exists()
    else:
        main()
        archive = out / f"t3-companion-{__version__}-windows-x64.zip"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert manifest.read_bytes() == f"{digest}  {archive.name}\n".encode()
    assert models == ["--demo", "--demo-xt369p"]
