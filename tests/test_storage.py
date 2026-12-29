import os
from pathlib import Path

import pytest

from companion.storage import publish


def test_publish(tmp_path):
    path = tmp_path / "log.bin"
    publish(path, b"recording")
    assert path.read_bytes() == b"recording"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("filename", ["graph.png", "view.csv", "meas.old"])
def test_concurrent_file_wins(tmp_path, monkeypatch, filename):
    path = tmp_path / filename
    operation = "rename" if os.name == "nt" else "link"
    original = getattr(os, operation)

    def race(staged, dest):
        assert Path(staged).read_bytes() == b"complete"
        assert not path.exists()
        path.write_bytes(b"other file")
        original(staged, dest)

    monkeypatch.setattr(os, operation, race)
    with pytest.raises(FileExistsError):
        publish(path, b"complete")
    assert path.read_bytes() == b"other file"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory sync")
def test_backup_sync_order(tmp_path, monkeypatch):
    path = tmp_path / "logs.zip"
    sync = os.fsync
    steps = []

    def observe(fd):
        if os.path.samestat(os.fstat(fd), tmp_path.stat()):
            assert list(tmp_path.iterdir()) == [path]
            assert path.read_bytes() == b"complete"
            steps.append("directory")
        else:
            assert not path.exists()
            steps.append("file")
        sync(fd)

    monkeypatch.setattr(os, "fsync", observe)
    publish(path, b"complete", durable=True)
    assert steps == ["file", "directory"]


def test_backup_no_replace(tmp_path):
    path = tmp_path / "logs.zip"
    path.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        publish(path, b"new", durable=True)
    assert path.read_bytes() == b"existing"
