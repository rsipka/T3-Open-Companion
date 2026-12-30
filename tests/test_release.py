"""Run the tag publishing script against simulated assets and a local gh stub."""

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from companion import __version__

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/release.sh"


@pytest.mark.skipif(os.name != "posix", reason="Linux release job")
@pytest.mark.parametrize("case", ["ok", "mismatch", "missing", "corrupt", "moved"])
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
    sums.write_text("\n".join(expected[:-1]) + "\n")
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
