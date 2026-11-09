"""Decode local PNG/JPEG files into bounded, metadata-free PNG assets.

This module deliberately does not perform ICC colour management. Its output is
normalised for dimensions, orientation, encoding and metadata, not colourimetry.
"""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path, PureWindowsPath
import stat
import struct
from typing import TYPE_CHECKING
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

if TYPE_CHECKING:
    from .models import ImageAsset

MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_SOURCE_PIXELS = 16_000_000
MAX_DIMENSION = 1600
MAX_PNG_BYTES = 2 * 1024 * 1024
MAX_BANK_IMAGE_BYTES = 16 * 1024 * 1024


class MediaError(ValueError):
    """A safe diagnostic, containing neither source path nor codec exception."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _path_matches_descriptor(path_info: os.stat_result, descriptor_info: os.stat_result) -> bool:
    """Compare fields with compatible meanings across path and fd APIs.

    Windows Python 3.14 may report creation time through lstat's ctime and
    change time through fstat's ctime for the same file:
    https://github.com/python/cpython/issues/157671
    Complete identities, including ctime, are still checked before/after
    reading through each individual API below.
    """
    return (
        os.path.samestat(path_info, descriptor_info)
        and stat.S_IFMT(path_info.st_mode) == stat.S_IFMT(descriptor_info.st_mode)
        and path_info.st_size == descriptor_info.st_size
        and path_info.st_mtime_ns == descriptor_info.st_mtime_ns
    )


def _read_checked_fallback(parts: list[str], base_dir: Path) -> bytes:
    """Portable checks; not a sandbox against hostile concurrent FS changes.

    On systems without descriptor traversal, reject symlinks in every relative
    component and compare identities before/after reading, including directories.
    """
    snapshots: list[tuple[Path, tuple[int, ...]]] = []
    current = base_dir
    try:
        base = base_dir.resolve(strict=True)
        for index, part in enumerate([None, *parts]):
            if part is not None:
                current = current / part
            info = current.lstat()
            final = index == len(parts)
            if stat.S_ISLNK(info.st_mode) or (not final and not stat.S_ISDIR(info.st_mode)):
                raise MediaError("image.file", "Não foi possível abrir a mídia com segurança; verifique arquivo e links simbólicos.")
            if final and not stat.S_ISREG(info.st_mode):
                raise MediaError("image.file", "A mídia deve ser um arquivo regular acessível.")
            snapshots.append((current, _identity(info)))
        current.resolve(strict=True).relative_to(base)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(current, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or not _path_matches_descriptor(info, opened):
                raise MediaError("image.changed", "O arquivo de mídia mudou durante a leitura.")
            if opened.st_size > MAX_SOURCE_BYTES:
                raise MediaError("image.source_size", "A mídia excede o limite de 8 MiB.")
            data = stream.read(MAX_SOURCE_BYTES + 1)
            if len(data) > MAX_SOURCE_BYTES:
                raise MediaError("image.source_size", "A mídia excede o limite de 8 MiB.")
            if _identity(os.fstat(stream.fileno())) != _identity(opened):
                raise MediaError("image.changed", "O arquivo de mídia mudou durante a leitura.")
        for item, identity in snapshots:
            if _identity(item.lstat()) != identity:
                raise MediaError("image.changed", "O caminho de mídia mudou durante a leitura.")
        current.resolve(strict=True).relative_to(base)
        return data
    except (OSError, ValueError) as exc:
        if isinstance(exc, MediaError):
            raise
        raise MediaError("image.file", "Não foi possível abrir a mídia com segurança; verifique arquivo e links simbólicos.") from None


def _read_relative(path: str, base_dir: Path) -> bytes:
    parts = path.split("/")
    if (
        not path
        or "\\" in path
        or "\x00" in path
        or Path(path).is_absolute()
        or PureWindowsPath(path).drive
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise MediaError("image.path", "Use caminho relativo, sem segmentos vazios, ponto ou links simbólicos.")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY") or os.open not in os.supports_dir_fd:
        return _read_checked_fallback(parts, base_dir)
    descriptor: int | None = None
    try:
        descriptor = os.open(base_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        file_descriptor = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
        )
        with os.fdopen(file_descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise MediaError("image.file", "A mídia deve ser um arquivo regular acessível.")
            if info.st_size > MAX_SOURCE_BYTES:
                raise MediaError("image.source_size", "A mídia excede o limite de 8 MiB.")
            data = stream.read(MAX_SOURCE_BYTES + 1)
            if len(data) > MAX_SOURCE_BYTES:
                raise MediaError("image.source_size", "A mídia excede o limite de 8 MiB.")
            if _identity(os.fstat(stream.fileno())) != _identity(info):
                raise MediaError("image.changed", "O arquivo de mídia mudou durante a leitura.")
            return data
    except (OSError, ValueError) as exc:
        if isinstance(exc, MediaError):
            raise
        raise MediaError("image.file", "Não foi possível abrir a mídia com segurança; verifique arquivo e links simbólicos.") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def load_image(path: str, alt: str, *, base_dir: Path) -> ImageAsset:
    """Read without following symlinks, decode fully and strip all metadata."""
    from .models import ImageAsset

    source = _read_relative(path, base_dir)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            # verify() checks the container (including PNG CRCs); load() below
            # independently decodes the full pixel stream, including JPEG data.
            with Image.open(BytesIO(source)) as probe:
                if probe.format not in {"PNG", "JPEG"}:
                    raise MediaError("image.format", "A mídia deve ser PNG ou JPEG.")
                if probe.width * probe.height > MAX_SOURCE_PIXELS:
                    raise MediaError("image.pixels", "A mídia excede o limite de 16 megapixels.")
                if getattr(probe, "n_frames", 1) != 1:
                    raise MediaError("image.animation", "Use uma imagem estática com um único quadro.")
                probe.verify()
            with Image.open(BytesIO(source)) as decoded:
                decoded.load()
                oriented = ImageOps.exif_transpose(decoded)
                mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
                converted = oriented.convert(mode)
                # A new image avoids metadata implicitly carried by Pillow's
                # copy/convert, including EXIF, ICC, textual chunks and DPI.
                clean = Image.frombytes(mode, converted.size, converted.tobytes())
                clean.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)
                output = BytesIO()
                clean.save(output, format="PNG", compress_level=9)
                data = output.getvalue()
                width, height = clean.size
    except MediaError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError, TypeError, KeyError, IndexError, OverflowError, struct.error, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise MediaError("image.decode", "Não foi possível decodificar integralmente uma imagem PNG/JPEG válida.") from None
    if len(data) > MAX_PNG_BYTES:
        raise MediaError("image.output_size", "O PNG normalizado excede o limite de 2 MiB.")
    digest = sha256(data).hexdigest()
    return ImageAsset(f"{digest}.png", alt, data, width, height, digest)
