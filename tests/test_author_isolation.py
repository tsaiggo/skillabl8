"""Author-provided evals should be discoverable, but absent from the staged skill."""

import hashlib
import io
import stat
import zipfile
from pathlib import Path

import pytest

from skillabl8 import candidates, skills
from skillabl8.author_source import discover, read_author
from skillabl8.candidates import candidate_skill
from skillabl8.skills import copy_skill, resolve_skill

_MANIFEST = b"---\nname: routing\ndescription: Route tickets.\n---\nRead guide.txt\n"
_EVAL = (
    b'{"skill_name":"routing","evals":[{"id":1,"prompt":"route 123",'
    b'"expected_output":"private","files":["files/nested/test.txt"]}]}'
)
_REF = "github:owner/repo/skills/slug@rev"
_PACKAGE = "repo-rev/skills/slug/"
_EXTERNAL = "repo-rev/evals/routing/"


def _file(path: Path, body: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


@pytest.mark.parametrize("name", ["evals.json", "evals/evals.json", "evals/unit/evals.json"])
def test_remove_author_evals_and_byte_copies_only_from_staging(tmp_path: Path, name: str):
    source = tmp_path / "source"
    _file(source / "SKILL.md", _MANIFEST)
    _file(source / "guide.txt", b"normal guide")
    _file(source / "scripts/run", b"run").chmod(0o755)
    _file(source / "docs/evals/notes.txt", b"unrelated")
    original = resolve_skill(str(source), [])
    key = _file(source / name, _EVAL)
    if name != "evals.json":
        _file(source / "evals/fixtures/private.txt", b"input")
    _file(source / "scripts/renamed.bin", _EVAL).chmod(0o755)
    _file(source / "hidden", _EVAL)
    skill = resolve_skill(str(source), [])
    assert skill.sha256 != original.sha256
    dest = tmp_path / "dest"
    copy_skill(skill, dest)
    assert resolve_skill(str(dest), []).sha256 == original.sha256
    assert resolve_skill(str(source), []) == skill
    assert key.read_bytes() == _EVAL
    key.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed since scan"):
        copy_skill(skill, tmp_path / "stale")
    assert not (tmp_path / "stale").exists()


@pytest.mark.parametrize("tamper", ["source", "staged", "leak"])
def test_verify_source_and_filtered_stage(tmp_path: Path, monkeypatch, tamper: str):
    source, dest = tmp_path / "source", tmp_path / "stage"
    _file(source / "SKILL.md", _MANIFEST)
    key = _file(source / "evals/evals.json", _EVAL)
    skill = resolve_skill(str(source), [])
    copytree = skills.shutil.copytree

    def corrupt(src, dst, *args, **kwargs):
        result = copytree(src, dst, *args, **kwargs)
        if src == source:
            if tamper == "source":
                key.write_bytes(b"edited")
            elif tamper == "staged":
                (dest / "SKILL.md").write_bytes(b"edited")
            else:
                (dest / "leaked.bin").write_bytes(_EVAL)
        return result

    monkeypatch.setattr(skills.shutil, "copytree", corrupt)
    with pytest.raises(ValueError, match="changed during copy"):
        copy_skill(skill, dest)
    assert not dest.exists()


def _archive(monkeypatch, *files: tuple[str | zipfile.ZipInfo, bytes]) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files:
            archive.writestr(name, body)
        archive.writestr(_PACKAGE + "SKILL.md", _MANIFEST)
    calls = []

    def download(url):
        calls.append(url)
        assert calls == ["/owner/repo/zip/rev"]
        return buf.getvalue()

    monkeypatch.setattr(candidates, "_download", download)


def test_extract_external_evals_from_same_archive_by_manifest_name(tmp_path: Path, monkeypatch):
    files = {
        "evals.json": _EVAL,
        "files/nested/test.txt": b"input",
        "fixtures/config.json": b"{}",
        "suite/evals.json": b'{"evals":[]}',
        "suite/files/input": b"nested",
        "suite/fixtures/in/data": b"fixture",
    }
    _archive(
        monkeypatch,
        (_PACKAGE + "guide.txt", b"guide"),
        (_PACKAGE + "hidden.bin", _EVAL),
        *[(_EXTERNAL + name, body) for name, body in files.items()],
        (_EXTERNAL + "no-suite/files/no", b"no suite"),
        (_EXTERNAL + "too/deep/evals.json", b"too deep"),
        (_EXTERNAL + ".private/evals.json", b"hidden"),
        (_EXTERNAL + "suite/README.md", b"unrelated"),
        (_EXTERNAL + "README.md", b"unrelated"),
        ("repo-rev/evals/slug/evals.json", b"wrong name"),
        ("repo-rev/evals/routing-other/evals.json", b"another skill"),
        ("repo-rev/skills/other/SKILL.md", _MANIFEST),
    )
    with candidate_skill(_REF) as skill:
        assert skill.path.parts[-2:] == ("skills", "slug")
        repo = skill.path.parent.parent
        assert {
            p.relative_to(repo).as_posix(): p.read_bytes() for p in repo.rglob("*") if p.is_file()
        } == {
            "skills/slug/SKILL.md": _MANIFEST,
            "skills/slug/guide.txt": b"guide",
            "skills/slug/hidden.bin": _EVAL,
            **{"evals/routing/" + k: v for k, v in files.items()},
        }
        datasets = discover(skill)
        assert datasets == [
            repo / "evals/routing/evals.json",
            repo / "evals/routing/suite/evals.json",
        ]
        assert read_author(skill, datasets[0])[0].files == {"files/nested/test.txt": "input"}
        dest = tmp_path / "enabled"
        copy_skill(skill, dest)
        assert {p.name for p in dest.iterdir()} == {"SKILL.md", "guide.txt"}
    assert not repo.exists()


@pytest.mark.parametrize("field", ["_MAX_FILES", "_MAX_PACKAGE"])
def test_author_and_package_share_expansion_limits(monkeypatch, field):
    _archive(monkeypatch, (_EXTERNAL + "evals.json", _EVAL), (_EXTERNAL + "files/input", b"x"))
    monkeypatch.setattr(
        candidates, field, 2 if field == "_MAX_FILES" else len(_MANIFEST) + len(_EVAL)
    )
    with pytest.raises(ValueError, match="exceeds"):
        with candidate_skill(_REF):
            pytest.fail("combined budget not enforced")


@pytest.mark.parametrize("path", ["evals.json", "unit/fixtures/link", "unit/", "files/"])
def test_refuse_archive_author_links_and_clean_up(tmp_path: Path, monkeypatch, path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    link = zipfile.ZipInfo(_EXTERNAL + path)
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    files = [(_EXTERNAL + n, _EVAL) for n in ("evals.json", "unit/evals.json") if path != n]
    _archive(monkeypatch, (link, b"../../outside"), *files)
    with pytest.raises(ValueError, match="Link or special"):
        with candidate_skill(_REF):
            pytest.fail("link in a selected author path")
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    "invalid",
    ["files/../escape", "files/another\\drive", "files/item/sub", "evals.json/child"],
)
def test_author_archive_path_conflicts(monkeypatch, invalid: str):
    _archive(
        monkeypatch,
        (_EXTERNAL + "evals.json", _EVAL),
        (_EXTERNAL + "files/item", b"file"),
        (_EXTERNAL + invalid, b"overlap"),
    )
    with pytest.raises(ValueError):
        with candidate_skill(_REF):
            pytest.fail("unsafe archive path")


def test_reject_duplicate_author_manifests(monkeypatch):
    record = (_EXTERNAL + "evals.json", _EVAL)
    with pytest.warns(UserWarning, match="Duplicate"):
        _archive(monkeypatch, record, record)
    with pytest.raises(ValueError, match="Duplicate"):
        with candidate_skill(_REF):
            pytest.fail("duplicate evals were accepted")


@pytest.mark.parametrize("root_manifest", [True, False])
def test_root_fixture_folders_are_private_only_with_root_evals(tmp_path: Path, root_manifest):
    source, dest = tmp_path / "source", tmp_path / "stage"
    _file(source / "SKILL.md", _MANIFEST)
    _file(source / ("evals.json" if root_manifest else "evals/evals.json"), _EVAL)
    for name in ("files", "fixtures"):
        _file(source / name / "test.txt", b"independent input")
    _file(source / "guide.txt", b"independent input")
    copy_skill(resolve_skill(str(source), []), dest)
    assert (dest / "guide.txt").read_bytes() == b"independent input"
    for name in ("files", "fixtures"):
        assert (dest / name).exists() != root_manifest


def test_external_evals_do_not_change_skill_fingerprint_or_copy_executable_flags(
    tmp_path: Path, monkeypatch
):
    source = tmp_path / "local"
    _file(source / "SKILL.md", _MANIFEST)
    item = zipfile.ZipInfo(_EXTERNAL + "files/private.sh")
    item.external_attr = (stat.S_IFREG | 0o755) << 16
    _archive(monkeypatch, (_EXTERNAL + "evals.json", _EVAL), (item, b"input"))
    with candidate_skill(_REF) as skill:
        assert skill.sha256 == resolve_skill(str(source), []).sha256
        fixture = skill.path.parent.parent / "evals/routing/files/private.sh"
        assert fixture.read_bytes() == b"input"
        assert not fixture.stat().st_mode & 0o111


def test_replay_excludes_copies_even_after_external_dataset_disappears(tmp_path: Path):
    source = tmp_path / "skills" / "slug"
    _file(source / "SKILL.md", _MANIFEST)
    _file(source / "guide.txt", b"guide")
    _file(source / "hidden.bin", _EVAL).chmod(0o755)
    dataset = _file(tmp_path / "evals/routing/evals.json", _EVAL)
    skill = resolve_skill(str(source), [])
    frozen = frozenset({hashlib.sha256(dataset.read_bytes()).hexdigest()})
    dataset.unlink()
    dest = tmp_path / "enabled"
    copy_skill(skill, dest, private_sha256=frozen)
    assert {p.name for p in dest.iterdir()} == {"SKILL.md", "guide.txt"}
    assert resolve_skill(str(source), []) == skill
