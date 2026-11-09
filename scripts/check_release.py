"""Confira a árvore pública e as distribuições já construídas."""
from __future__ import annotations

import base64
import csv
from email.parser import BytesParser
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    actual_root = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=ROOT, text=True).strip()
    assert Path(actual_root).resolve() == ROOT, "Use o checkout Git próprio deste projeto."
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().rstrip("\0").split("\0")
    assert tracked and tracked != [""], "Adicione os arquivos públicos ao índice antes da checagem."
    forbidden_path = re.compile(r"(?:^|/)(?:local|\.venv|dist|build|node_modules|\.codex|\.ssh|\.env(?:\.[^/]*)?|auth\.json|credentials\.json)(?:/|$)|\.pyc$", re.I)
    credential = re.compile(r"github_pat_[A-Za-z0-9_]{25,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
    personal_path = re.compile(r"/(?:home|Users)/[^/\s<>]+/|[A-Za-z]:\\Users\\", re.I)
    sources = {}
    for name in tracked:
        path = ROOT / name
        assert not forbidden_path.search(name), f"Caminho privado/gerado rastreado: {name}"
        assert path.is_file() and not path.is_symlink(), f"Arquivo irregular: {name}"
        assert path.resolve() == path, f"Diretório simbólico: {name}"
        data = path.read_bytes()
        assert len(data) <= 2 * 1024 * 1024, f"Arquivo público inesperadamente grande: {name}"
        if path.suffix != ".png":
            text = data.decode("utf-8")
            assert not credential.search(text), f"Padrão de credencial: {name}"
            assert not personal_path.search(text), f"Caminho pessoal: {name}"
        sources[name] = data
    required = {"README.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md", "CONTRACT.md", "THIRD_PARTY_NOTICES.md", "docs/INTEROPERABILIDADE.md", "scripts/integration/versions.json", "tests/integration/evidence.json"}
    assert required <= sources.keys(), "Documentação/evidência obrigatória ausente."
    for relative in ("banco.json", "images/triangulo.png"):
        assert sources[f"examples/{relative}"] == sources[f"src/banco_questoes/sample/{relative}"], "Exemplo distribuído diverge da fonte."
    wheels = list((ROOT / "dist").glob("*.whl"))
    sdists = list((ROOT / "dist").glob("*.tar.gz"))
    assert len(wheels) == len(sdists) == 1, "dist deve conter exatamente um wheel e um sdist."
    with ZipFile(wheels[0]) as wheel:
        names = wheel.namelist()
        assert len(set(names)) == len(names)
        for entry in wheel.infolist():
            assert not stat.S_ISLNK(entry.external_attr >> 16)
            assert not PurePosixPath(entry.filename).is_absolute() and ".." not in PurePosixPath(entry.filename).parts
        runtime = {name.removeprefix("src/"): data for name, data in sources.items() if name.startswith("src/")}
        assert {name for name in names if name.startswith("banco_questoes/")} == runtime.keys(), "Conteúdo do wheel não coincide com a fonte explícita."
        for name, data in runtime.items():
            assert wheel.read(name) == data
        metadata_name = next(name for name in names if name.endswith(".dist-info/METADATA"))
        metadata = BytesParser().parsebytes(wheel.read(metadata_name))
        assert metadata["Version"] == "1.0.0"
        assert metadata["Name"] == "lofrano-banco-questoes"
        assert metadata["License-Expression"] == "MIT"
        assert metadata.get_all("Requires-Dist") == ["Pillow==13.0.0"]
        record_name = next(name for name in names if name.endswith(".dist-info/RECORD"))
        rows = list(csv.reader(StringIO(wheel.read(record_name).decode())))
        assert {row[0] for row in rows} == set(names)
        for name, digest, size in rows:
            if name == record_name:
                assert digest == size == ""
                continue
            data = wheel.read(name)
            expected = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
            assert digest == "sha256=" + expected and int(size) == len(data)
    with tarfile.open(sdists[0], "r:gz") as archive:
        members = archive.getmembers()
        assert len({m.name for m in members}) == len(members)
        prefix = members[0].name.split("/")[0] + "/"
        content = {}
        for member in members:
            parts = PurePosixPath(member.name).parts
            assert not PurePosixPath(member.name).is_absolute() and ".." not in parts
            assert member.isfile() or member.isdir(), "sdist não deve ter links."
            if member.isfile():
                relative = member.name.removeprefix(prefix)
                assert not forbidden_path.search(relative)
                content[relative] = archive.extractfile(member).read()
        must_include = {name for name in sources if name.startswith(("src/", "tests/", "scripts/", "docs/", "examples/"))} | required | {"pyproject.toml", "MANIFEST.in", "CHANGELOG.md"}
        for name in must_include:
            assert content.get(name) == sources[name], f"sdist diverge ou omite {name}"
    evidence = json.loads(sources["tests/integration/evidence.json"])
    assert evidence.get("cleanup_verified") is True
    print(json.dumps({"publicFiles": len(tracked), "wheelRuntimeFiles": len(runtime), "wheelRecordVerified": True, "sdistSourceBytesMatch": True, "sampleBytesMatch": True, "patternScanOnly": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
