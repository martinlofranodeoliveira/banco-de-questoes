"""Publicação local sem truncar ou substituir um destino existente."""
from __future__ import annotations

from importlib.resources import files
import os
from pathlib import Path
import tempfile

SAMPLE_FILES = ("banco.json", "images/triangulo.png")


def write_new(path: Path, data: bytes) -> None:
    """Publique bytes completos com link exclusivo no mesmo filesystem.

    A escrita temporária é sincronizada antes do link. Filesystems sem suporte
    a hard links retornam erro, sem fallback que exponha conteúdo parcial.
    """
    path = Path(path)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, prefix=".banco-questoes-", delete=False) as handle:
            temporary = handle.name
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def create_sample(directory: Path) -> None:
    """Crie apenas os dois arquivos explícitos do exemplo numa pasta nova."""
    directory = Path(directory)
    directory.mkdir()
    created: list[Path] = []
    image_dir = directory / "images"
    try:
        image_dir.mkdir()
        resource = files("banco_questoes").joinpath("sample")
        for relative in SAMPLE_FILES:
            destination = directory.joinpath(*relative.split("/"))
            write_new(destination, resource.joinpath(*relative.split("/")).read_bytes())
            created.append(destination)
    except BaseException:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        for path in (image_dir, directory):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
