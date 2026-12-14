"""Small declarative task format. Expected outputs never enter the agent workspace."""

import hashlib
import json
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    StringConstraints,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from .evaluators import parse_json, python_structure, select_evaluators, validate_json


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


type Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
type Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}$")]


def _check_paths(files: dict[str, str]) -> None:
    # No hidden agent/project configuration, traversal, absolute or Windows drive paths.
    for name in files:
        parts = name.split("/")
        if any(not p or p.startswith(".") or p.lower() == "agents.md" for p in parts):
            raise ValueError("Unsafe task file name")
        if any(c in name for c in ("\\", ":", "\0")):
            raise ValueError("Unsafe task file name")
    folded = {name.casefold() for name in files}
    if len(folded) != len(files) or any(
        str(parent).casefold() in folded for name in files for parent in PurePosixPath(name).parents
    ):
        raise ValueError("Overlapping task file names")


class Expectations(StrictModel):
    answer: Text | None = None
    contains: list[Text] = Field(default_factory=list)
    files: dict[str, str] = Field(default_factory=dict)
    json_equals: Annotated[JsonValue, AfterValidator(validate_json)] = None
    python_ast: Text | None = None

    @field_validator("python_ast")
    @classmethod
    def validate_python(cls, value: str | None) -> str | None:
        if value is not None:
            python_structure(value)
        return value

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        # An omitted assertion must never turn into an assertion for JSON null on reload.
        data = handler(self)
        if "json_equals" not in self.model_fields_set:
            data.pop("json_equals", None)
        if self.python_ast is None:
            data.pop("python_ast", None)
        return data

    @model_validator(mode="after")
    def validate_checks(self) -> Self:
        if not self.evaluators:
            raise ValueError(
                "Provide answer, contains, files, json_equals or python_ast for every task"
            )
        _check_paths(self.files)
        return self

    @property
    def evaluators(self) -> list[str]:
        return list(select_evaluators(self))

    def grade(self, answer: str, files: dict[str, str | None]) -> dict[str, bool]:
        checks = {}
        for evaluate in select_evaluators(self).values():
            checks.update(evaluate(answer, files))
        return checks


class Task(StrictModel):
    id: Identifier
    kind: Literal["target", "control"] = "target"
    prompt: Text
    files: dict[str, str] = Field(default_factory=dict)
    expect: Expectations

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        _check_paths(self.files)
        return self

    def validate_workspace(self) -> None:
        # A historical manifest may contain this path. Allow inspection and
        # regrading, but never hand Codex a task file it treats as instructions.
        for name in (*self.files, *self.expect.files):
            if any(part.casefold() == "agents.override.md" for part in name.split("/")):
                raise ValueError("AGENTS.override.md is reserved for Codex instructions")

    def prepare(self, workspace: Path) -> None:
        self.validate_workspace()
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

    def validate_workspace(self) -> None:
        for task in self.tasks:
            task.validate_workspace()

    @property
    def sha256(self) -> str:
        payload = self.model_dump()
        # Keep original v1 fingerprints for both implicit and explicit target tasks.
        for task in payload["tasks"]:
            if task["kind"] == "target":
                del task["kind"]
        canonical = json.dumps(payload, sort_keys=True).encode()
        return hashlib.sha256(canonical).hexdigest()


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep=deep)
        if len(data) != len(node.value):
            raise ValueError("Duplicate YAML key in suite")
        return data


def _parse_suite(source: str, strict_json: bool) -> Suite:
    # --save-suite writes JSON regardless of filename. YAML 1.1 would silently
    # turn JSON exponent notation (e.g. 1e+20) into text.
    if strict_json or source.lstrip().startswith("{"):
        try:
            return Suite.model_validate(parse_json(source))
        except json.JSONDecodeError:
            if strict_json:
                raise
            # YAML also accepts flow mappings with unquoted keys.
    return Suite.model_validate(yaml.load(source, Loader=_UniqueLoader))


def load_suite(path: Path) -> Suite:
    """Load new tasks without disclosing prompts, answers or user keys in errors."""
    try:
        suite = _parse_suite(path.read_text(encoding="utf-8"), path.suffix.lower() == ".json")
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid JSON suite at line {error.lineno}, column {error.colno}"
        ) from error
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark
        location = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        raise ValueError(f"Invalid YAML suite{location}") from error
    except ValidationError as error:
        # Even with hide_input_in_errors, the field location may be a private key.
        first = error.errors(include_input=False, include_context=False, include_url=False)[0]
        loc = first["loc"]
        where = f" in task {loc[1] + 1}" if len(loc) > 1 and isinstance(loc[1], int) else ""
        detail = first["type"]
        raise ValueError(
            f"Invalid suite{where} ({detail}). Check version, tasks and expectations."
        ) from error
    except (yaml.YAMLError, ValueError, RecursionError, OverflowError) as error:
        if str(error) in {"Duplicate JSON key", "Duplicate YAML key in suite"}:
            raise
        raise ValueError("Invalid suite. Check encoding, tasks and expectations.") from error
    suite.validate_workspace()
    return suite
