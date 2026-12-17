"""Discover installed skills and stage verified copies for isolated experiments."""

import hashlib
import os
import re
import shutil
import stat
from collections.abc import Iterable, Iterator
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


class Skill(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    path: Path
    sha256: str


def default_roots() -> list[Path]:
    """Local project scopes (up to its Git root), then user scopes."""
    cwd = Path.cwd()
    project: list[Path] = []
    for parent in (cwd, *cwd.parents):
        project.append(parent)
        if (parent / ".git").exists():
            break
    else:
        project = [cwd]
    roots = [p / folder / "skills" for p in project for folder in (".agents", ".codex")]
    home = Path.home()
    codex = Path(os.environ.get("CODEX_HOME") or home / ".codex").expanduser()
    roots.extend((home / ".agents" / "skills", codex / "skills"))
    return [root for root in roots if root.is_dir()]


def _metadata(manifest: Path) -> tuple[str, str]:
    if not stat.S_ISREG(manifest.lstat().st_mode):
        raise ValueError("SKILL.md must be a regular file")
    text = manifest.read_text(encoding="utf-8-sig")
    front = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*$", text, flags=re.MULTILINE | re.DOTALL)
    if not front:
        raise ValueError("missing YAML front matter in SKILL.md")
    try:
        data = yaml.safe_load(front[1])
    except yaml.YAMLError as error:
        raise ValueError("invalid YAML in SKILL.md") from error
    if not isinstance(data, dict):
        raise ValueError("expected a YAML mapping in SKILL.md")
    name, description = data.get("name"), data.get("description")
    if not isinstance(name, str) or not re.fullmatch(r"[\w][\w.-]*", name):
        raise ValueError("invalid or missing skill name")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("invalid or missing skill description")
    return name, description.strip()


def _entries(root: Path) -> Iterator[tuple[Path, bytes]]:
    """Keep the original sorted, depth-first package fingerprint order."""

    def visit(folder: Path) -> Iterator[tuple[Path, bytes]]:
        for child in sorted(folder.iterdir(), key=lambda p: p.name):
            mode = child.lstat().st_mode
            relative = child.relative_to(root)
            if stat.S_ISDIR(mode) and not child.is_junction():
                yield relative, b"d"
                yield from visit(child)
            elif stat.S_ISREG(mode):
                flag = b"x" if mode & 0o111 else b"f"
                with child.open("rb") as stream:
                    yield relative, flag + hashlib.file_digest(stream, "sha256").digest()
            else:
                raise ValueError(f"link or special file in package: {relative}")

    yield from visit(root)


def _digest(entries: Iterable[tuple[Path, bytes]]) -> str:
    digest = hashlib.sha256()
    for path, signature in entries:
        digest.update(path.as_posix().encode() + b"\0" + signature)
    return digest.hexdigest()


def _load(root: Path) -> Skill:
    name, description = _metadata(root / "SKILL.md")
    return Skill(name=name, description=description, path=root, sha256=_digest(_entries(root)))


def _canonical(path: Path) -> Path:
    try:
        return path.expanduser().resolve(strict=True)
    except RuntimeError as error:  # Python 3.12 reports symlink loops as RuntimeError.
        raise ValueError(f"cannot resolve {path}") from error


def scan(roots: list[Path]) -> tuple[list[Skill], list[str]]:
    """Walk collections until a manifest is found. Never merge distinct packages by name."""
    seen: set[Path] = set()
    skills: list[Skill] = []
    warnings: list[str] = []
    pending = list(roots)
    while pending:
        entry = pending.pop()
        try:
            root = _canonical(entry)
            if root in seen:
                continue
            seen.add(root)
            if (root / "SKILL.md").exists(follow_symlinks=False):
                skills.append(_load(root))
            else:
                for child in root.iterdir():
                    if child.is_symlink() or child.is_junction():
                        # Aliases to a skill are common. Avoid walking arbitrary linked trees.
                        if (child / "SKILL.md").is_file():
                            pending.append(child)
                    elif child.is_dir():
                        pending.append(child)
        except (OSError, ValueError) as error:
            warnings.append(f"{entry}: {error}")
    return sorted(skills, key=lambda s: (s.name, str(s.path))), sorted(warnings)


def resolve_skill(ref: str, roots: list[Path]) -> Skill:
    """Select an explicit package or a unique exact name."""
    try:
        path = Path(ref).expanduser()
    except RuntimeError as error:
        raise ValueError(f"cannot expand {ref}") from error
    if path.name == "SKILL.md":
        return _load(_canonical(path.parent))
    if path.is_dir():
        return _load(_canonical(path))
    matches = [s for s in scan(roots)[0] if s.name == ref]
    if not matches:
        raise ValueError(f"skill not found: {ref}")
    if len(matches) > 1:
        choices = ", ".join(str(s.path) for s in matches)
        raise ValueError(f"ambiguous skill {ref!r}, provide a path: {choices}")
    return matches[0]


def _private_files(
    skill: Skill, entries: dict[Path, bytes], private_sha256: frozenset[str]
) -> set[Path]:
    """Hide bundled evaluations, and recognize renamed copies by bytes alone."""
    private = {p for p in entries if p.parts[0].casefold() in {"evals", "evals.json"}}
    # A frozen suite can outlive its external dataset.
    keys = {bytes.fromhex(value) for value in private_sha256}
    keys.update(
        entries[p][1:]
        for p in private
        if p.suffix.casefold() in {".json", ".yaml", ".yml"} and entries[p] != b"d"
    )
    if any(p.as_posix().casefold() == "evals.json" and entries[p] != b"d" for p in private):
        private.update(p for p in entries if p.parts[0].casefold() in {"files", "fixtures"})
    if skill.path.parent.name == "skills":
        from .author_source import discover, read_dataset_bytes

        for path in discover(skill):
            if not path.is_relative_to(skill.path):
                keys.add(hashlib.sha256(read_dataset_bytes(path)).digest())
    private.update(p for p, sig in entries.items() if sig != b"d" and sig[1:] in keys)
    if Path("SKILL.md") in private:
        raise ValueError("Skill manifest duplicates a private evaluation")
    return private


def copy_skill(
    skill: Skill, destination: Path, *, private_sha256: frozenset[str] = frozenset()
) -> None:
    """Verify the full source and the exact projection visible to the enabled arm."""
    if destination.resolve().is_relative_to(skill.path):
        raise ValueError("destination cannot be inside the source skill")
    if skill.path.is_symlink() or skill.path.is_junction():
        raise ValueError(f"skill changed since scan: {skill.path}")
    entries = dict(_entries(skill.path))
    if _digest(entries.items()) != skill.sha256 or _metadata(skill.path / "SKILL.md") != (
        skill.name,
        skill.description,
    ):
        raise ValueError(f"skill changed since scan: {skill.path}")
    private = _private_files(skill, entries, private_sha256)
    expected = _digest((p, sig) for p, sig in entries.items() if p not in private)

    def ignore(folder: str, names: list[str]) -> set[str]:
        relative = Path(folder).relative_to(skill.path)
        return {name for name in names if relative / name in private}

    destination.mkdir(parents=True)
    try:
        shutil.copytree(skill.path, destination, symlinks=True, dirs_exist_ok=True, ignore=ignore)
        if _digest(_entries(destination)) != expected or (private and _load(skill.path) != skill):
            raise ValueError(f"skill changed during copy: {skill.path}")
    except BaseException:
        shutil.rmtree(destination)
        raise
