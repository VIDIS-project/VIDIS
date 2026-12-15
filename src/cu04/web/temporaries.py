"""Superficie de almacenamiento privado compartida por el piloto local."""

import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    from .windows_storage import default_root, exclusive_root
else:
    import fcntl

    def default_root() -> Path:
        return Path(tempfile.gettempdir()) / f"cu04-web-{os.getuid()}"

    @contextmanager
    def exclusive_root(root: Path):
        root.mkdir(mode=0o700, exist_ok=True)
        try:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            raise RuntimeError("La raíz temporal debe ser un directorio privado sin enlaces.") from None
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise RuntimeError("La raíz temporal debe pertenecer al usuario y tener permisos 0700.")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Ya hay un servidor del piloto usando el directorio temporal.") from None
            yield
        finally:
            os.close(fd)


@contextmanager
def private_root(root: Path):
    with exclusive_root(root):
        for path in root.glob("run-*"):
            info = path.lstat()
            reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            if stat.S_ISDIR(info.st_mode) and not reparse:
                shutil.rmtree(path)
        yield


def create_run_directory(path: Path):
    if os.name == "nt":
        # La DACL protegida de la raíz se hereda de forma íntegra.
        path.mkdir()
    else:
        path.mkdir(mode=0o700)


def write_private_file(path: Path, data: bytes):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(data)
