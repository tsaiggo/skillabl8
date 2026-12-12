"""Small declarative task format. Expected outputs never enter the agent workspace."""

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Annotated, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


type Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
type Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$")]


def _check_paths(files: dict[str, str]) -> None:
    # No hidden agent/project configuration, traversal, absolute or Windows drive paths.
    for name in files:
        parts = name.split("/")
        if any(not p or p.startswith(".") or p.lower() == "agents.md" for p in parts):
            raise ValueError(f"Unsafe task file name: {name!r}")
        if any(c in name for c in ("\\", ":", "\0")):
            raise ValueError(f"Unsafe task file name: {name!r}")
    folded = {name.casefold() for name in files}
    if len(folded) != len(files) or any(
        str(parent).casefold() in folded for name in files for parent in PurePosixPath(name).parents
    ):
        raise ValueError("Overlapping task file names")


class Expectations(StrictModel):
    answer: Text | None = None
    contains: list[Text] = Field(default_factory=list)
    files: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_checks(self) -> Self:
        if not (self.answer or self.contains or self.files):
            raise ValueError("Provide answer, contains or files for every task")
        _check_paths(self.files)
        return self

    def grade(self, answer: str, files: dict[str, str | None]) -> dict[str, bool]:
        checks = {}
        if self.answer is not None:
            checks["answer"] = answer.strip() == self.answer.strip()
        for i, phrase in enumerate(self.contains):
            checks[f"contains[{i}]"] = phrase in answer
        for name, expected in self.files.items():
            checks[f"file:{name}"] = files.get(name) == expected
        return checks


class Task(StrictModel):
    id: Identifier
    prompt: Text
    files: dict[str, str] = Field(default_factory=dict)
    expect: Expectations

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        _check_paths(self.files)
        return self

    def prepare(self, workspace: Path) -> None:
        for name, contents in self.files.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents, encoding="utf-8", newline="")

    def collect(self, workspace: Path) -> dict[str, str | None]:
        """Only retain requested UTF-8 files, and never traverse agent-created links."""
        files: dict[str, str | None] = {}
        for name in self.expect.files:
            path = workspace / name
            if workspace.is_symlink() or path.resolve() != path:
                raise ValueError(f"Refusing redirected output: {name}")
            if not path.is_file():
                files[name] = None
                continue
            if path.stat().st_size > 1_048_576:
                raise ValueError(f"Output exceeds 1 MiB: {name}")
            files[name] = path.read_bytes().decode("utf-8")
        return files


class Suite(StrictModel):
    version: int = Field(ge=1, le=1)
    tasks: list[Task] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_tasks(self) -> Self:
        if len({t.id for t in self.tasks}) != len(self.tasks):
            raise ValueError("Duplicate task ID")
        # Duplicating a task must not make an experiment look more conclusive.
        seen = set()
        for task in self.tasks:
            case = (task.prompt.strip(), tuple(sorted(task.files.items())))
            if case in seen:
                raise ValueError("Duplicate task input. Use --runs for repeats.")
            seen.add(case)
        return self

    @property
    def sha256(self) -> str:
        canonical = json.dumps(self.model_dump(), sort_keys=True).encode()
        return hashlib.sha256(canonical).hexdigest()


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep=deep)
        if len(data) != len(node.value):
            raise ValueError("Duplicate YAML key in suite")
        return data


def load_suite(path: Path) -> Suite:
    return Suite.model_validate(yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueLoader))
