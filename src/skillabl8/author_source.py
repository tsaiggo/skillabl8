"""Find and read local author evals as untrusted data. Never run an author's grader."""

import hashlib
import os
import re
import stat
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from .evaluators import parse_json
from .skills import Skill
from .suite import Expectations

_MAX_INPUT = 1 << 20
_MAX_FIXTURE = 256 << 10
_MAX_FILES = 4 << 20
_NAME = re.compile(r"[\w][\w.-]{0,127}")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}")
_DATA_TYPES = {".txt", ".csv", ".tsv", ".json", ".jsonl", ".md", ".yaml", ".yml", ".xml"}
_RESERVED = re.compile(
    r"(?:^|[_.-])(?:agents?|skill|claude|gemini|evals?|answers?|expected|solutions?|"
    r"gold(?:en)?|rubrics?|graders?|assertions?|expectations?|ground[_-]?truth)(?:$|[_.-])",
    re.I,
)
_SOURCE_FIELDS = {"split", "generator_model", "provenance"}
_CASE_FIELDS = _SOURCE_FIELDS | {
    "id",
    "prompt",
    "expected_output",
    "files",
    "assertions",
    "expectations",
    "expect",
}


@dataclass(frozen=True)
class AuthorCase:
    id: str
    prompt: str = ""
    files: dict[str, str] = field(default_factory=dict)
    expected_output: str = ""
    criteria: list[str] = field(default_factory=list)
    expect: Expectations | None = None
    split: str | None = None
    generator_model: str | None = None
    issue: str | None = None
    source_sha256: str = ""
    provenance: dict[str, str] = field(default_factory=dict)


def valid_dataset_name(name: str) -> bool:
    """A suite directory may not be a hidden directory or another suite's fixtures."""
    return (
        bool(_NAME.fullmatch(name))
        and not name.endswith(".")
        and name.casefold() not in {"files", "fixtures"}
    )


def _directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode) and not path.is_junction()
    except FileNotFoundError:
        return False


def _regular(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def discover(skill: Skill) -> list[Path]:
    """Only package evals and the matching sibling in a skills/<slug> collection."""
    found: list[Path] = []

    def include(folder: Path) -> None:
        path = folder / "evals.json"
        try:
            if _regular(path.lstat()):
                found.append(path)
        except FileNotFoundError:
            return
        if len(found) > 32:
            raise ValueError("Too many author datasets (maximum 32).")

    root = skill.path
    try:
        if not _directory(root) or root.resolve(strict=True) != root:
            return []
        if _directory(root / "evals"):
            include(root / "evals")
        include(root)
        if root.parent.name != "skills" or not _NAME.fullmatch(skill.name):
            return found
        shared = root.parent.parent / "evals"
        folder = shared / skill.name
        if _directory(shared) and _directory(folder):
            include(folder)
            suites = []
            with os.scandir(folder) as entries:
                for index, entry in enumerate(entries):
                    if index >= 128:
                        raise ValueError("Too many entries in author dataset directory.")
                    if valid_dataset_name(entry.name) and _directory(Path(entry.path)):
                        suites.append(Path(entry.path))
            for suite in sorted(suites):
                include(suite)
    except (OSError, RuntimeError):
        raise ValueError("Cannot inspect author dataset directories.") from None
    return found


def _read(path: Path, limit: int, *, fixture: bool = False) -> bytes:
    """Refuse redirected files, including parent links and special files, before reading."""
    with ExitStack() as stack:
        parent = None
        if os.open in os.supports_dir_fd:
            for part in path.parts[:-1]:
                parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                stack.callback(os.close, parent)
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        else:
            if path.resolve(strict=True) != path:
                raise ValueError
            info = path.lstat()
        if not _regular(info) or info.st_size > limit or (fixture and info.st_mode & 0o111):
            raise ValueError
        if os.open in os.supports_dir_fd:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            stream = stack.enter_context(os.fdopen(fd, "rb"))
        else:
            stream = stack.enter_context(path.open("rb"))
        opened = os.fstat(stream.fileno())
        if not _regular(opened) or not os.path.samestat(info, opened):
            raise ValueError
        raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError
        return raw


def read_dataset_bytes(path: Path) -> bytes:
    """Recheck a discovered path at open time, also when excluding private copies."""
    try:
        if not path.is_absolute() or path.name != "evals.json" or ".." in path.parts:
            raise ValueError
        return _read(path, _MAX_INPUT)
    except (OSError, ValueError, RuntimeError):
        raise ValueError("Cannot read an unsafe or oversized author dataset.") from None


def _fixture(name: str) -> Path:
    parts = name.removeprefix("evals/").split("/")
    if (
        not 2 <= len(parts) <= 8
        or parts[0] not in {"files", "fixtures"}
        or any(not _NAME.fullmatch(part) or _RESERVED.search(part) for part in parts)
        or Path(parts[-1]).suffix.casefold() not in _DATA_TYPES
    ):
        raise ValueError
    return Path(*parts)


@dataclass
class _Fixtures:
    directory: Path
    remaining: int = _MAX_FILES

    def load(self, names: object) -> dict[str, str]:
        if not isinstance(names, list) or len(names) > 8:
            raise ValueError
        files = {}
        seen = set()
        for name in names:
            if not isinstance(name, str):
                raise ValueError
            relative = _fixture(name)
            key = relative.as_posix().casefold()
            if key in seen:
                raise ValueError
            seen.add(key)
            data = _read(self.directory / relative, min(self.remaining, _MAX_FIXTURE), fixture=True)
            self.remaining -= len(data)
            if b"\0" in data:
                raise ValueError
            files[name] = data.decode("utf-8")
        return files


def _metadata(data: dict) -> tuple[str | None, str | None, dict[str, str]]:
    split = data.get("split")
    provenance = data.get("provenance", {})
    if not isinstance(provenance, dict):
        raise ValueError
    if split is not None and (not isinstance(split, str) or not _NAME.fullmatch(split)):
        raise ValueError
    model = data.get("generator_model")
    source = provenance.get("model")
    if model is not None and source is not None and model != source:
        raise ValueError
    if model is None:
        model = source
    if model is not None and (not isinstance(model, str) or not _MODEL.fullmatch(model)):
        raise ValueError
    # Retain private attribution without including generator prompts.
    details = {
        key: value
        for key in ("kind", "generator_task", "blinded_from", "reviewed_by")
        if isinstance(value := provenance.get(key), str) and 0 < len(value) <= 512
    }
    return split, model, details


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError
    return value


def _criteria(data: dict) -> list[str]:
    result = []
    for key in ("expectations", "assertions"):
        items = data.get(key, [])
        if not isinstance(items, list):
            raise ValueError
        for item in items:
            if isinstance(item, dict):
                kind = item.get("type", "")
                if (
                    item.keys() - {"name", "type", "check"}
                    or not isinstance(kind, str)
                    or re.search("command|shell|script|exec|python", kind, re.I)
                ):
                    raise ValueError
                item = item.get("check")
            result.append(_text(item))
    return result


def _expect(value: object) -> Expectations:
    if not isinstance(value, dict) or value.keys() - {"answer", "json_equals", "python_ast"}:
        raise ValueError
    for field_name in ("answer", "python_ast"):
        if field_name in value:
            _text(value[field_name])
    return Expectations.model_validate(value)


def _check_fixtures(case: AuthorCase) -> None:
    """Reject renamed datasets, standalone rubrics and already-solved inputs."""
    private = {s.strip() for s in [case.expected_output, *case.criteria] if s}
    for contents in case.files.values():
        text = contents.removeprefix("\ufeff")
        if (
            text.strip() in private
            or hashlib.sha256(contents.encode()).hexdigest() == case.source_sha256
            or (case.expect and any(case.expect.grade(text, {}).values()))
        ):
            raise ValueError


def _case(
    row: object,
    index: int,
    defaults: tuple[str | None, str | None, dict[str, str]],
    fixtures: _Fixtures,
    digest: str,
) -> AuthorCase:
    identifier = f"case-{index}"
    issue = "Invalid author case."
    try:
        if not isinstance(row, dict) or type(row.get("id")) not in (int, str):
            raise ValueError
        name = str(row["id"])
        if not name.strip() or len(name) > 128 or not name.isprintable():
            raise ValueError
        identifier = name
        if row.keys() - _CASE_FIELDS:
            raise ValueError
        prompt = _text(row.get("prompt"))
        split, model, details = _metadata(row)
        issue = "Missing or unsupported author grading criteria."
        expected = _text(row["expected_output"]) if "expected_output" in row else ""
        criteria = _criteria(row)
        expect = _expect(row["expect"]) if "expect" in row else None
        if not (expected or criteria or expect):
            raise ValueError
        issue = "Missing, unsafe or oversized author fixture."
        case = AuthorCase(
            id=identifier,
            prompt=prompt,
            files=fixtures.load(row.get("files", [])),
            expected_output=expected,
            criteria=criteria,
            expect=expect,
            split=split or defaults[0],
            generator_model=model or defaults[1],
            source_sha256=digest,
            provenance=defaults[2] | details,
        )
        _check_fixtures(case)
        return case
    except (OSError, ValueError, RuntimeError):
        return AuthorCase(id=identifier, issue=issue)


def read_author(skill: Skill, path: Path) -> list[AuthorCase]:
    """Reject broken documents. Unsafe rows remain visible without runnable inputs."""
    if path not in discover(skill):
        raise ValueError("Unknown or unsafe author dataset path.")
    try:
        raw = read_dataset_bytes(path)
        data = parse_json(raw.decode("utf-8-sig"))
        if (
            not isinstance(data, dict)
            or data.get("skill_name") != skill.name
            or data.keys() - _SOURCE_FIELDS - {"skill_name", "evals", "description", "version"}
        ):
            raise ValueError
        rows = data.get("evals")
        if not isinstance(rows, list) or not 1 <= len(rows) <= 128:
            raise ValueError
        defaults = _metadata(data)
    except (OSError, ValueError, RuntimeError):
        raise ValueError("Invalid, mismatched or oversized author dataset.") from None
    fixtures = _Fixtures(path.parent)
    digest = hashlib.sha256(raw).hexdigest()
    return [_case(row, i, defaults, fixtures, digest) for i, row in enumerate(rows, start=1)]
