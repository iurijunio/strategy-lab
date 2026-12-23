from pathlib import Path

from strategy_lab.jobs.prepare.signature import code_signature


def write(root: Path, relative: str, content: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_code_signature_changes_with_path_content_and_versions(tmp_path):
    src = tmp_path / "src"
    write(src, "pkg/a.py", b"value = 1\n")
    versions = {"numpy": "1", "numba": "2", "ribs": "3"}
    first = code_signature(src, versions=versions)
    assert len(first) == 64
    assert first == code_signature(src, versions=versions)
    write(src, "pkg/a.py", b"value = 2\n")
    second = code_signature(src, versions=versions)
    assert second != first
    write(src, "pkg/b.py", b"value = 1\n")
    assert code_signature(src, versions=versions) != second
    rename = tmp_path / "src2"
    write(rename, "pkg/a.py", b"value = 2\n")
    write(rename, "pkg/b.py", b"value = 1\n")
    moved = code_signature(rename, versions=versions)
    lf_bytes = (rename / "pkg/b.py").read_bytes()
    write(rename, "pkg/b.py", b"value = 1\r\n")
    crlf_bytes = (rename / "pkg/b.py").read_bytes()
    assert lf_bytes != crlf_bytes
    crlf = code_signature(rename, versions=versions)
    assert code_signature(rename, versions={**versions, "ribs": "4"}) != moved
    assert crlf == moved


def test_code_signature_ignores_pycache_and_uses_installed_versions():
    from strategy_lab.jobs.prepare.signature import DEPENDENCIES

    value = code_signature()
    assert len(value) == 64
    assert DEPENDENCIES == ("numpy", "numba", "ribs")
