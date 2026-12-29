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
