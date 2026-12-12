import os
from pathlib import Path

import pytest

from skillabl8.skills import copy_skill, default_roots, resolve_skill, scan


def create(path: Path, name: str = "sample") -> Path:
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: >-\n  A sample\n  task.\n---\nDo a thing.\n",
        encoding="utf-8",
    )
    return path


def test_default_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    repo = tmp_path / "project"
    sub = repo / "src"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CODEX_HOME", str(home / "codex"))
    paths = [home / ".agents", home / "codex", repo / ".agents", sub / ".agents"]
    for index, path in enumerate(paths):
        create(path / "skills" / str(index), f"skill-{index}")
    (repo / ".git").mkdir()
    create(tmp_path / ".agents" / "skills" / "outside")
    monkeypatch.chdir(sub)
    skills, warnings = scan(default_roots())
    assert not warnings
    assert sorted(skill.name for skill in skills) == [f"skill-{i}" for i in range(4)]


def test_collision_alias_and_cycle(tmp_path: Path):
    root = tmp_path / "skills"
    first = create(root / "group" / "one")
    other = create(tmp_path / "outside")
    (root / "alias").symlink_to(first, target_is_directory=True)
    (root / "external").symlink_to(other, target_is_directory=True)
    (root / "loop").symlink_to(root, target_is_directory=True)
    skills, _ = scan([root, first])
    assert {s.path for s in skills} == {first.resolve(), other.resolve()}
    assert len(skills) == 2
    assert skills[0].description == "A sample task."
    assert skills[0].sha256 == skills[1].sha256
    with pytest.raises(ValueError, match="(?i)ambiguous"):
        resolve_skill("sample", [root])
    assert resolve_skill(str(first / "SKILL.md"), []) == resolve_skill(str(first), [])
    assert resolve_skill("sample", [first]).path == first.resolve()
    with pytest.raises(ValueError):
        resolve_skill("sam", [first])


@pytest.mark.parametrize(
    "text",
    [
        "no metadata",
        "---\nname: broken\ndescription: missing delimiter",
        "---\nname: [bad yaml\n---",
        "---\nname: ../../outside\ndescription: invalid\n---",
        "---\nname: okay\n---",
    ],
)
def test_bad_package_does_not_mask_valid_ones(tmp_path: Path, text: str):
    create(tmp_path / "ok")
    (create(tmp_path / "bad") / "SKILL.md").write_text(text, encoding="utf-8")
    skills, warnings = scan([tmp_path])
    assert [s.name for s in skills] == ["sample"]
    assert len(warnings) == 1 and "bad" in warnings[0]


def test_copy_is_independent_and_detects_package_drift(tmp_path: Path):
    src = create(tmp_path / "src")
    script = src / "scripts" / "run.py"
    script.parent.mkdir()
    script.write_text("print(42)", encoding="utf-8")
    script.chmod(0o755)
    original = resolve_skill(str(src), [])
    dest = tmp_path / "nested" / "target"
    copy_skill(original, dest)
    assert resolve_skill(str(dest), []).sha256 == original.sha256
    (dest / "scripts" / "run.py").write_text("changed", encoding="utf-8")
    assert script.read_text(encoding="utf-8") == "print(42)"
    with pytest.raises(FileExistsError):
        copy_skill(original, dest)
    assert (dest / "scripts" / "run.py").read_text(encoding="utf-8") == "changed"
    with pytest.raises(ValueError):
        copy_skill(original, src / "inner")
    assert not (src / "inner").exists()
    script.write_text("print(43)", encoding="utf-8")
    assert resolve_skill(str(src), []).sha256 != original.sha256
    with pytest.raises(ValueError, match="changed"):
        copy_skill(original, tmp_path / "stale")
    assert not (tmp_path / "stale").exists()


def test_internal_link_is_rejected_even_if_added_after_scan(tmp_path: Path):
    src = create(tmp_path / "src")
    original = resolve_skill(str(src), [])
    (src / "linked").symlink_to(tmp_path, target_is_directory=True)
    skills, warnings = scan([src])
    assert not skills and warnings
    with pytest.raises(ValueError):
        copy_skill(original, tmp_path / "dest")
    assert not (tmp_path / "dest").exists()


def test_copy_detects_staging_corruption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    skill = resolve_skill(str(create(tmp_path / "src")), [])
    destination = tmp_path / "dest"

    def fake_copy(src: Path, dst: Path, **options: bool):
        (dst / "SKILL.md").write_text("damaged", encoding="utf-8")

    monkeypatch.setattr("skillabl8.skills.shutil.copytree", fake_copy)
    with pytest.raises(ValueError, match="changed during copy"):
        copy_skill(skill, destination)
    assert not destination.exists()
    assert resolve_skill(str(skill.path), []) == skill


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="requires POSIX FIFOs")
def test_special_files_are_not_opened(tmp_path: Path):
    src = create(tmp_path / "src")
    os.mkfifo(src / "pipe")
    with pytest.raises(ValueError):
        resolve_skill(str(src), [])
