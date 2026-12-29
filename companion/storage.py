"""Publish a complete file without replacing an existing directory entry."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory


def publish(path: Path, data: bytes | bytearray) -> None:
    # Same directory ensures the publication operation stays on one filesystem.
    with TemporaryDirectory(dir=path.parent, prefix=".t3-") as directory:
        staged = Path(directory) / "data"
        with staged.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            # Windows rename fails when the destination already exists.
            os.rename(staged, path)
        else:
            # POSIX rename would replace the destination. Fail closed if
            # this volume cannot create hard links.
            os.link(staged, path)
