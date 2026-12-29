"""Publish a complete file without replacing an existing directory entry."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _windows_move(staged: Path, path: Path) -> None:
    import ctypes
    from ctypes import wintypes

    move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    move.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
    move.restype = wintypes.BOOL
    # MOVEFILE_WRITE_THROUGH only. No replacement or cross-volume copying.
    if not move(str(staged), str(path), 0x8):
        raise ctypes.WinError(ctypes.get_last_error())


def sync_directory(path: Path) -> None:
    """Commit a POSIX backup name after publication and staging cleanup."""
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    if sys.platform == "darwin":
        # Request a hardware cache flush after the directory metadata sync.
        import fcntl

        with path.open("r+b") as stream:
            fcntl.fcntl(stream.fileno(), fcntl.F_FULLFSYNC)


def publish(path: Path, data: bytes | bytearray, *, durable=False) -> None:
    # Same directory ensures the publication operation stays on one filesystem.
    with TemporaryDirectory(dir=path.parent, prefix=".t3-") as directory:
        staged = Path(directory) / "data"
        with staged.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            # Windows rename fails when the destination already exists.
            if durable:
                _windows_move(staged, path)
            else:
                os.rename(staged, path)
        else:
            # POSIX rename would replace the destination. Fail closed if
            # this volume cannot create hard links.
            os.link(staged, path)
    if durable and os.name != "nt":
        sync_directory(path)
