from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from banco_questoes.bundle import bundle_bytes
from banco_questoes.files import create_sample, write_new
from banco_questoes.models import load_bank

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        environment = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1")
        return subprocess.run([sys.executable, "-m", "banco_questoes", *map(str, args)], cwd=cwd, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_installed_style_init_compile_and_independent_zip_manifest(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            example = directory / "curso"
            result = self.run_cli("init", "--directory", example, cwd=directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["files"], 2)
            bank = load_bank(example / "banco.json")
            self.assertEqual(len(bank.questions), 8)
            destination = directory / "pacote.zip"
            result = self.run_cli("compile", example / "banco.json", "--output", destination, cwd=directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["contains_answers"])
            self.assertNotIn(bank.questions[0].answers[0].text, result.stdout)
            with ZipFile(destination) as package:
                self.assertEqual(set(package.namelist()), {"questions.xml", "teacher.html", "student.html", "report.json", "report.md", "manifest.json", "LEIA-ME.txt"})
                manifest = json.loads(package.read("manifest.json"))
                self.assertEqual(len(manifest["files"]), 6)
                for item in manifest["files"]:
                    data = package.read(item["path"])
                    self.assertEqual(len(data), item["bytes"])
                    self.assertEqual(sha256(data).hexdigest(), item["sha256"])
                xml = ET.fromstring(package.read("questions.xml"))
                questions = [q for q in xml.findall("question") if q.attrib["type"] != "category"]
                self.assertEqual([q.findtext("idnumber") for q in questions], [q.id for q in bank.questions])
                self.assertEqual(len(xml.findall(".//file")), 1)
                self.assertIn(b"GABARITO", package.read("LEIA-ME.txt"))

    def test_validate_summary_does_not_echo_content_or_answer(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            create_sample(directory / "curso")
            path = directory / "curso/banco.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["title"] = "PRIVATE_TITLE_SENTINEL"
            data["questions"][0]["answers"][0]["text"] = "PRIVATE_ANSWER_SENTINEL"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = self.run_cli("validate", path)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads(result.stdout)
            self.assertTrue(output["valid"])
            self.assertEqual(output["summary"]["questions"], 8)
            self.assertNotIn("PRIVATE_", result.stdout + result.stderr)
            self.assertNotIn(str(directory), result.stdout + result.stderr)

    def test_invalid_diagnostics_are_localized_and_content_free(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            path = directory / "input.json"
            data = json.loads((ROOT / "examples/banco.json").read_text(encoding="utf-8"))
            data["questions"][0]["answers"][0]["fraction"] = "PRIVATE_FRACTION_SENTINEL"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = self.run_cli("validate", path)
            self.assertEqual(result.returncode, 1, result.stderr)
            diagnostics = json.loads(result.stdout)["diagnostics"]
            self.assertTrue(any(d["path"] == "questions[0].answers[0].fraction" for d in diagnostics))
            self.assertNotIn("PRIVATE_", result.stdout + result.stderr)
            self.assertNotIn(str(directory), result.stdout + result.stderr)

    def test_invalid_bank_never_publishes_package(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            path = directory / "bad.json"
            path.write_bytes(b'{"schema_version":999}')
            destination = directory / "bad.zip"
            result = self.run_cli("compile", path, "--output", destination)
            self.assertEqual(result.returncode, 1)
            self.assertFalse(destination.exists())

    def test_existing_destination_and_input_are_preserved(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            destination = directory / "report.html"
            destination.write_bytes(b"owned-before-command")
            before = (ROOT / "examples/banco.json").read_bytes()
            result = self.run_cli("preview", ROOT / "examples/banco.json", "--output", destination)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "OUTPUT_EXISTS")
            self.assertEqual(destination.read_bytes(), b"owned-before-command")
            self.assertEqual((ROOT / "examples/banco.json").read_bytes(), before)
            self.assertEqual(list(directory.iterdir()), [destination])

    def test_student_preview_is_marked_and_does_not_contain_teacher_key(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            create_sample(directory / "curso")
            path = directory / "curso/banco.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["questions"][3]["answers"][0]["text"] = "HIDDEN_ANSWER_SENTINEL"
            path.write_text(json.dumps(data), encoding="utf-8")
            student = directory / "student.html"
            teacher = directory / "teacher.html"
            for destination, extra in [(student, ["--student"]), (teacher, [])]:
                result = self.run_cli("preview", path, "--output", destination, *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("HIDDEN_ANSWER_SENTINEL", student.read_text(encoding="utf-8"))
            self.assertIn("HIDDEN_ANSWER_SENTINEL", teacher.read_text(encoding="utf-8"))

    def test_io_error_has_exit_two_without_absolute_path(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "missing-private-file.json"
            result = self.run_cli("validate", path)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(str(path), result.stdout + result.stderr)

    def test_markdown_invalid_report_can_be_written_without_overwrite(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            path = directory / "bad.json"
            path.write_text("{not json}", encoding="utf-8")
            output = directory / "report.md"
            result = self.run_cli("validate", path, "--format", "markdown", "--output", output)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Banco inválido", output.read_text(encoding="utf-8"))
            self.assertEqual(result.stdout, "")

    def test_init_existing_directory_remains_untouched(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            sentinel = directory / "owned.txt"
            sentinel.write_text("preserve", encoding="utf-8")
            result = self.run_cli("init", "--directory", directory)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(list(directory.iterdir()), [sentinel])


class PublicationTests(unittest.TestCase):
    def test_competing_publishers_yield_one_complete_file(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "output.bin"
            barrier = threading.Barrier(2)
            candidates = [b"a" * 200_000, b"b" * 200_000]

            def publish(data):
                barrier.wait()
                try:
                    write_new(path, data)
                    return "written"
                except FileExistsError:
                    return "exists"

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(publish, candidates))
            self.assertCountEqual(results, ["written", "exists"])
            self.assertIn(path.read_bytes(), candidates)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_sample_creation_removes_only_owned_files(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw) / "new"
            calls = 0
            original = write_new

            def fail_on_second(path, data):
                nonlocal calls
                calls += 1
                if calls == 2:
                    (directory / "other-writer.txt").write_text("concurrent", encoding="utf-8")
                    raise OSError("synthetic failure")
                original(path, data)

            with patch("banco_questoes.files.write_new", side_effect=fail_on_second):
                with self.assertRaises(OSError):
                    create_sample(directory)
            self.assertEqual([p.name for p in directory.iterdir()], ["other-writer.txt"])

    def test_bundle_has_stable_bytes_for_identical_bank_and_runtime(self):
        bank = load_bank(ROOT / "examples/banco.json")
        self.assertEqual(bundle_bytes(bank), bundle_bytes(bank))


if __name__ == "__main__":
    unittest.main()
