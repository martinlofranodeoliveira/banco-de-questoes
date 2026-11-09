"""Exercite o wheel instalado fora da árvore fonte, com recursos reais."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import venv
import xml.etree.ElementTree as ET
from zipfile import ZipFile


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path, required=True)
    wheel = parser.parse_args().wheel.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="banco-installed-") as temporary:
        work = Path(temporary)
        environment = work / "environment"
        venv.EnvBuilder(with_pip=True).create(environment)
        binaries = environment / ("Scripts" if os.name == "nt" else "bin")
        python = binaries / ("python.exe" if os.name == "nt" else "python")
        entry = binaries / ("banco-questoes.exe" if os.name == "nt" else "banco-questoes")
        env = dict(os.environ, PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        subprocess.run([str(python), "-I", "-m", "pip", "install", "--disable-pip-version-check", str(wheel)], cwd=work, env=env, check=True, timeout=180)
        probe = subprocess.run([str(python), "-I", "-c", "import pathlib,sys,banco_questoes; assert pathlib.Path(banco_questoes.__file__).is_relative_to(pathlib.Path(sys.prefix)); print(banco_questoes.__version__)"], cwd=work, env=env, capture_output=True, check=True, timeout=30)
        assert probe.stdout.strip() == b"1.0.0"

        def command(*args):
            return subprocess.run([str(entry), *args], cwd=work, env=env, capture_output=True, timeout=30)

        assert command("--version").stdout.strip() == b"banco-questoes 1.0.0"
        assert command("init", "--directory", "curso").returncode == 0
        source = work / "curso/banco.json"
        before = source.read_bytes()
        result = command("validate", "curso/banco.json")
        assert result.returncode == 0 and not result.stderr
        assert json.loads(result.stdout)["summary"]["questions"] == 8
        result = command("compile", "curso/banco.json", "--output", "pacote.zip")
        assert result.returncode == 0 and not result.stderr
        destination = work / "pacote.zip"
        package_bytes = destination.read_bytes()
        with ZipFile(destination) as package:
            manifest = json.loads(package.read("manifest.json"))
            assert len(manifest["files"]) == 6
            for item in manifest["files"]:
                data = package.read(item["path"])
                assert item["bytes"] == len(data) and item["sha256"] == sha256(data).hexdigest()
            xml = ET.fromstring(package.read("questions.xml"))
            assert len([q for q in xml if q.attrib["type"] != "category"]) == 8
            assert len(xml.findall(".//file")) == 1
        repeat = command("compile", "curso/banco.json", "--output", "pacote.zip")
        assert repeat.returncode == 2 and destination.read_bytes() == package_bytes
        assert command("preview", "curso/banco.json", "--output", "aluno.html", "--student").returncode == 0
        assert source.read_bytes() == before
        print(json.dumps({"installedDistribution": True, "outsideCheckout": True, "sampleResources": 2, "questions": 8, "xmlImages": 1, "manifestVerified": True, "existingOutputPreserved": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
