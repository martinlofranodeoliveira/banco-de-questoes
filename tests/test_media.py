"""Exercise real Pillow PNG/JPEG codecs and filesystem boundary conditions."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import random
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from banco_questoes.media import (
    MAX_PNG_BYTES,
    MAX_SOURCE_BYTES,
    MediaError,
    _read_checked_fallback,
    load_image,
)
from banco_questoes.models import ValidationError, parse_bank


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.base = Path(self.directory.name)

    def image(self, name="image.png", *, size=(64, 32), mode="RGB", format="PNG", **options):
        path = self.base / name
        Image.new(mode, size, "red").save(path, format=format, **options)
        return path

    def assertMediaError(self, name, code):
        with self.assertRaises(MediaError) as caught:
            load_image(name, "Descrição sintética", base_dir=self.base)
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn(str(self.base), str(caught.exception))
        return caught.exception

    def test_real_png_roundtrip_alpha_metadata_hash_and_determinism(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("secret", "PRIVATE_METADADOS")
        self.image(mode="RGBA", pnginfo=info, dpi=(144, 144), icc_profile=b"synthetic-private-profile")
        asset = load_image("image.png", "Um retângulo", base_dir=self.base)
        again = load_image("image.png", "Outro alt", base_dir=self.base)
        self.assertEqual(asset.data, again.data)
        self.assertEqual((asset.width, asset.height), (64, 32))
        self.assertEqual(asset.sha256, sha256(asset.data).hexdigest())
        self.assertEqual(asset.filename, f"{asset.sha256}.png")
        self.assertEqual(asset.alt, "Um retângulo")
        self.assertNotIn(b"PRIVATE_METADADOS", asset.data)
        with Image.open(BytesIO(asset.data)) as normalized:
            normalized.load()
            self.assertEqual(normalized.mode, "RGBA")
            self.assertEqual(normalized.getpixel((0, 0)), (255, 0, 0, 255))
            self.assertEqual(normalized.info, {})

    def test_real_jpeg_exif_transpose_and_metadata_removal(self):
        image = Image.new("RGB", (20, 10), "red")
        for x in range(10, 20):
            for y in range(10):
                image.putpixel((x, y), (0, 0, 255))
        exif = Image.Exif()
        exif[274] = 6  # Rotate 90 degrees clockwise.
        exif[315] = "PRIVATE_AUTHOR"
        image.save(self.base / "camera.jpg", format="JPEG", exif=exif, quality=100, subsampling=0)
        asset = load_image("camera.jpg", "Bicolor", base_dir=self.base)
        self.assertEqual((asset.width, asset.height), (10, 20))
        self.assertNotIn(b"PRIVATE_AUTHOR", asset.data)
        with Image.open(BytesIO(asset.data)) as normalized:
            normalized.load()
            self.assertEqual(normalized.info, {})
            self.assertGreater(normalized.getpixel((5, 2))[0], 240)
            self.assertGreater(normalized.getpixel((5, 17))[2], 240)

    def test_resize_never_upscales_and_preserves_aspect(self):
        self.image("large.png", size=(3200, 800))
        asset = load_image("large.png", "grande", base_dir=self.base)
        self.assertEqual((asset.width, asset.height), (1600, 400))
        self.image("small.png", size=(16, 32))
        asset = load_image("small.png", "pequena", base_dir=self.base)
        self.assertEqual((asset.width, asset.height), (16, 32))

    def test_palette_transparency_survives_without_source_metadata(self):
        image = Image.new("P", (2, 2), 0)
        image.putpalette([255, 0, 0, 0, 0, 255] + [0] * (768 - 6))
        image.putpixel((1, 1), 1)
        image.save(self.base / "palette.png", transparency=0)
        asset = load_image("palette.png", "paleta", base_dir=self.base)
        with Image.open(BytesIO(asset.data)) as normalized:
            self.assertEqual(normalized.mode, "RGBA")
            self.assertEqual(normalized.getpixel((0, 0))[3], 0)
            self.assertEqual(normalized.getpixel((1, 1)), (0, 0, 255, 255))
            self.assertEqual(normalized.info, {})

    def test_rejects_non_images_wrong_formats_and_truncated_real_files(self):
        (self.base / "secret.png").write_bytes(b"not image PRIVATE_BYTES")
        self.assertMediaError("secret.png", "image.decode")
        self.image("image.gif", format="GIF")
        self.assertMediaError("image.gif", "image.format")
        png = self.image()
        png.write_bytes(png.read_bytes()[:-12])
        self.assertMediaError("image.png", "image.decode")
        jpeg = self.image("image.jpg", format="JPEG", size=(128, 128))
        jpeg.write_bytes(jpeg.read_bytes()[:-20])
        self.assertMediaError("image.jpg", "image.decode")

    def test_rejects_animated_png_instead_of_silently_selecting_first_frame(self):
        first = Image.new("RGB", (8, 8), "red")
        second = Image.new("RGB", (8, 8), "blue")
        first.save(self.base / "animated.png", save_all=True, append_images=[second], duration=100, loop=0)
        self.assertMediaError("animated.png", "image.animation")

    def test_source_bytes_pixels_and_normalized_png_limits(self):
        path = self.base / "oversized.png"
        with path.open("wb") as stream:
            stream.truncate(MAX_SOURCE_BYTES + 1)
        self.assertMediaError("oversized.png", "image.source_size")
        # A compact actual PNG exceeds the pixel limit without a large source.
        self.image("pixels.png", size=(4001, 4000))
        self.assertMediaError("pixels.png", "image.pixels")
        # Random pixels resist PNG compression, so this tests the real output
        # limit rather than replacing either decoder or encoder with a mock.
        noisy = Image.frombytes("RGB", (1000, 1000), random.Random(7).randbytes(3_000_000))
        noisy.save(self.base / "noisy.png")
        self.assertGreater((self.base / "noisy.png").stat().st_size, MAX_PNG_BYTES)
        self.assertMediaError("noisy.png", "image.output_size")

    def test_relative_paths_symlinks_directories_and_nonregular_files(self):
        self.image()
        for name in ("", "../image.png", "/image.png", "images\\image.png", "C:/image.png", "./image.png", "a//image.png", "a/../image.png", "a\x00.png"):
            with self.subTest(name=name):
                self.assertMediaError(name, "image.path")
        self.assertMediaError("missing.png", "image.file")
        (self.base / "folder").mkdir()
        self.assertMediaError("folder", "image.file")
        try:
            (self.base / "link.png").symlink_to(self.base / "image.png")
            (self.base / "linked-folder").symlink_to(self.base / "folder", target_is_directory=True)
        except (OSError, NotImplementedError):
            pass  # Windows runners may not permit creation of symlinks.
        else:
            self.assertMediaError("link.png", "image.file")
            self.assertMediaError("linked-folder/image.png", "image.file")
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.base / "pipe")
            self.assertMediaError("pipe", "image.file")

    def test_portable_fallback_decodes_real_image_and_rejects_links(self):
        path = self.image()
        self.assertEqual(_read_checked_fallback(["image.png"], self.base), path.read_bytes())
        # Force dispatch to the portable implementation, with real codecs.
        with patch("banco_questoes.media.os.supports_dir_fd", set()):
            asset = load_image("image.png", "portátil", base_dir=self.base)
        self.assertEqual((asset.width, asset.height), (64, 32))
        try:
            (self.base / "link.png").symlink_to(path)
        except (OSError, NotImplementedError):
            return
        with self.assertRaises(MediaError):
            _read_checked_fallback(["link.png"], self.base)

    @staticmethod
    def changed_stat(info, **changes):
        fields = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
        fields.update(changes)
        return SimpleNamespace(**fields)

    def test_portable_fallback_accepts_api_ctime_difference_with_real_png(self):
        self.image()
        real_fstat = os.fstat

        def descriptor_stat(fd):
            info = real_fstat(fd)
            return self.changed_stat(info, st_ctime_ns=info.st_ctime_ns + 1_000_000_000)

        # Model the Windows 3.14 discrepancy by changing only fstat's ctime,
        # consistently across its before/after calls. Read/decode actual PNG
        # bytes, rather than mocking the filesystem reader or Pillow codecs.
        with patch("banco_questoes.media.os.supports_dir_fd", set()), patch("banco_questoes.media.os.fstat", side_effect=descriptor_stat) as probe:
            asset = load_image("image.png", "portátil", base_dir=self.base)
        self.assertGreaterEqual(probe.call_count, 2)
        self.assertEqual((asset.width, asset.height), (64, 32))
        with Image.open(BytesIO(asset.data)) as normalized:
            normalized.load()
            self.assertEqual(normalized.getpixel((0, 0)), (255, 0, 0))

    def test_portable_fallback_rejects_path_descriptor_identity_or_version_difference(self):
        self.image()
        real_fstat = os.fstat
        for field in ("st_ino", "st_dev", "st_size", "st_mtime_ns", "st_mode"):
            with self.subTest(field=field):
                def descriptor_stat(fd):
                    info = real_fstat(fd)
                    altered = stat.S_IFDIR | stat.S_IMODE(info.st_mode) if field == "st_mode" else getattr(info, field) + 1
                    return self.changed_stat(info, **{field: altered})

                with patch("banco_questoes.media.os.supports_dir_fd", set()), patch("banco_questoes.media.os.fstat", side_effect=descriptor_stat):
                    self.assertMediaError("image.png", "image.changed")

    def test_portable_fallback_still_rejects_ctime_change_within_each_api(self):
        image = self.image()
        real_fstat = os.fstat
        real_lstat = Path.lstat
        calls = 0

        def descriptor_stat(fd):
            nonlocal calls
            calls += 1
            info = real_fstat(fd)
            return self.changed_stat(info, st_ctime_ns=info.st_ctime_ns + (1 if calls > 1 else 0))

        with patch("banco_questoes.media.os.supports_dir_fd", set()), patch("banco_questoes.media.os.fstat", side_effect=descriptor_stat):
            self.assertMediaError("image.png", "image.changed")

        path_calls = 0

        def path_stat(path, *args, **kwargs):
            nonlocal path_calls
            info = real_lstat(path, *args, **kwargs)
            if path == image:
                path_calls += 1
                if path_calls > 1:
                    return self.changed_stat(info, st_ctime_ns=info.st_ctime_ns + 1)
            return info

        with patch("banco_questoes.media.os.supports_dir_fd", set()), patch.object(Path, "lstat", path_stat):
            self.assertMediaError("image.png", "image.changed")

    def test_nested_safe_path_and_bank_asset_integration(self):
        folder = self.base / "images"
        folder.mkdir()
        Image.new("RGB", (10, 20), "blue").save(folder / "figure.png")
        item = self.bank_question("images/figure.png")
        data = json.dumps({"schema_version": 1, "title": "Banco", "questions": [item]}).encode()
        bank = parse_bank(data, base_dir=self.base)
        self.assertEqual(bank.questions[0].image.alt, "Descrição")
        self.assertEqual((bank.questions[0].image.width, bank.questions[0].image.height), (10, 20))

    @staticmethod
    def bank_question(image, identifier="q"):
        return {"id": identifier, "type": "single_choice", "category": ["Sintético"], "name": "nome", "text": "enunciado", "answers": [{"text": "a", "fraction": "100"}, {"text": "b", "fraction": "0"}], "image": {"path": image, "alt": "Descrição"}}

    def test_cumulative_bank_limit_uses_real_normalized_images(self):
        # 9 * about 1.83 MiB exceeds the 16 MiB bank limit, while each
        # source and normalized PNG fits its own limit. Repeated references
        # count separately, matching their per-question embedded XML payloads.
        image = Image.frombytes("RGB", (800, 800), random.Random(42).randbytes(1_920_000))
        image.save(self.base / "noise.png")
        asset = load_image("noise.png", "ruído", base_dir=self.base)
        self.assertLess(len(asset.data), MAX_PNG_BYTES)
        self.assertGreater(len(asset.data) * 9, 16 * 1024 * 1024)
        questions = [self.bank_question("noise.png", f"q{i}") for i in range(9)]
        data = json.dumps({"schema_version": 1, "title": "Banco", "questions": questions}).encode()
        with self.assertRaises(ValidationError) as caught:
            parse_bank(data, base_dir=self.base)
        self.assertEqual(caught.exception.diagnostics[0].code, "image.bank_size")
        self.assertEqual(caught.exception.diagnostics[0].path, "questions[8].image")


if __name__ == "__main__":
    unittest.main()
