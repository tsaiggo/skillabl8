"""Small declarative task format. Expected outputs never enter the agent workspace."""

import hashlib
import json
import re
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
type Fingerprint = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
type GeneratorID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")]


def _model_key(model: str) -> str:
    # Most providers prefix an ID or return a dated snapshot of the requested alias.
    name = model.strip().casefold().rsplit("/", 1)[-1]
    for prefix in (
        "openai:",
        "anthropic:",
        "claude:",
        "gemini:",
        "google:",
        "compat:",
        "openai-compat:",
    ):
        name = name.removeprefix(prefix)
    name = re.sub(r"[-_ ]\d{4}[-_]?\d{2}[-_]?\d{2}$", "", name)
    return re.sub(r"[\s_-]", "", name)


class Viewport(StrictModel):
    width: int = Field(ge=100, le=4096)
    height: int = Field(ge=100, le=4096)


class BenchmarkRubric(StrictModel):
    criteria: list[Text] = Field(min_length=1, max_length=32)
    control: bool
    modality: Literal["text", "visual"] = "text"
    viewports: list[Viewport] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_modality(self) -> Self:
        if self.modality == "visual":
            if not 1 <= len(self.viewports) <= 4:
                raise ValueError("Visual rubrics require 1 to 4 viewports.")
            if len({(v.width, v.height) for v in self.viewports}) != len(self.viewports):
                raise ValueError("Duplicate viewport in visual rubric.")
        elif self.viewports:
            raise ValueError("Only visual rubrics may declare viewports.")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.modality == "text":
            data.pop("modality", None)
        if not self.viewports:
            data.pop("viewports", None)
        return data


class Generation(StrictModel):
    """Frozen scenario provenance. The checksum catches edits, not deliberate forgery."""

    recipe: Literal[1] = 1
    profile: Literal["csv", "property", "review", "refactor", "test_design", "universal"]
    seed: int = Field(ge=0, lt=2**31)
    generator_model: GeneratorID | None
    resolved_model: GeneratorID | None
    skill_sha256: Fingerprint
    families: dict[Identifier, Identifier]
    oracle: Literal["csv_roundtrip", "bounded_property", "curated", "blind_rubric"]
    checked_inputs: int = Field(ge=0)
    faulty_outputs: int = Field(ge=0)
    rubrics: dict[Identifier, BenchmarkRubric] = Field(default_factory=dict)
    blinded_from: list[str] = Field(default_factory=list)
    capability_brief: str | None = None
    checksum: Fingerprint

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if not self.rubrics:
            data.pop("rubrics", None)
        if not self.blinded_from:
            data.pop("blinded_from", None)
        if self.capability_brief is None:
            data.pop("capability_brief", None)
        return data

    @property
    def family_count(self) -> int:
        return len(set(self.families.values()))

    @property
    def grouped(self) -> bool:
        return self.family_count < len(self.families)

    def overlaps(self, model: str) -> bool:
        return any(
            _model_key(model) == _model_key(name)
            for name in (self.generator_model, self.resolved_model)
            if name
        )

    def signature(self, tasks: list["Task"]) -> str:
        obj = {
            "tasks": [t.model_dump() for t in tasks],
            "generation": self.model_dump(exclude={"checksum"}),
        }
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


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


class SandboxCheck(StrictModel):
    """Opt-in Layer 2 test or build command executed in a sandbox after agent completion."""

    run: Text
    exit_code: int = Field(default=0, ge=0, le=255)
    stdout_contains: list[Text] = Field(default_factory=list, max_length=16)
    timeout: int = Field(default=60, ge=1, le=600)
    image: Text | None = None
    network: Literal["none"] = "none"
    capture_html: Text | None = None

    @model_validator(mode="after")
    def validate_paths(self) -> Self:
        if self.capture_html is not None:
            _check_paths({self.capture_html: ""})
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if not self.stdout_contains:
            data.pop("stdout_contains", None)
        if self.image is None:
            data.pop("image", None)
        if self.capture_html is None:
            data.pop("capture_html", None)
        return data


class Expectations(StrictModel):
    manual: bool = False
    answer: Text | None = None
    contains: list[Text] = Field(default_factory=list)
    files: dict[str, str] = Field(default_factory=dict)
    json_equals: Annotated[JsonValue, AfterValidator(validate_json)] = None
    python_ast: Text | None = None
    command: SandboxCheck | None = None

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
        if self.command is None:
            data.pop("command", None)
        if not self.manual:
            data.pop("manual", None)
        return data

    @model_validator(mode="after")
    def validate_checks(self) -> Self:
        if self.manual and (select_evaluators(self) or self.command is not None):
            raise ValueError("Manual review cannot be combined with automatic checks.")
        if not self.evaluators:
            raise ValueError(
                "Provide answer, contains, files, json_equals, python_ast or command for every task"
            )
        _check_paths(self.files)
        return self

    @property
    def evaluators(self) -> list[str]:
        if self.manual:
            return ["manual"]
        names = list(select_evaluators(self))
        if self.command is not None:
            names.append("command")
        return names

    def grade(self, answer: str, files: dict[str, str | None]) -> dict[str, bool]:
        if self.manual:
            raise ValueError("Manual review required.")
        checks = {}
        for evaluate in select_evaluators(self).values():
            checks.update(evaluate(answer, files))
        return checks

    def score(
        self,
        answer: str,
        files: dict[str, str | None],
        *,
        sandbox_passed: bool | None = None,
    ) -> tuple[dict[str, bool], bool | None]:
        if self.manual:
            return {}, None
        checks = self.grade(answer, files)
        if self.command is not None:
            if sandbox_passed is None:
                return checks, None
            checks["command"] = sandbox_passed
        return checks, all(checks.values())


class Task(StrictModel):
    id: Identifier
    kind: Literal["target", "control", "author", "qualitative"] = "target"
    prompt: Text
    files: dict[str, str] = Field(default_factory=dict)
    expect: Expectations

    @model_validator(mode="after")
    def validate_inputs(self) -> Self:
        if self.expect.manual and self.kind not in ("author", "qualitative"):
            raise ValueError("Manual cases require a frozen rubric.")
        if self.kind == "qualitative" and not self.expect.manual:
            raise ValueError("Qualitative cases require blind review.")
        if self.kind == "author" and (
            self.expect.files or self.expect.contains or self.expect.command is not None
        ):
            raise ValueError("Author cases require an exact answer or manual review.")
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


class AuthorRubric(StrictModel):
    source: Literal["bundled", "repository"]
    source_sha256: Fingerprint
    original_id: Text
    expected_output: str
    criteria: list[str]
    generator_model: str | None = None
    split: str | None = None
    provenance: dict[str, str] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if not self.provenance:
            data.pop("provenance", None)
        return data


class AuthorManifest(StrictModel):
    skill_sha256: Fingerprint
    cases: dict[Identifier, AuthorRubric] = Field(min_length=1)
    skipped: int = Field(ge=0)
    checksum: Fingerprint

    def signature(self, tasks: list[Task], generation: Generation | None) -> str:
        obj = {
            "tasks": [t.model_dump() for t in tasks],
            "author": self.model_dump(exclude={"checksum"}),
            "generation": generation.model_dump() if generation else None,
        }
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()

    def overlaps(self, model: str) -> bool | None:
        known = [c.generator_model for c in self.cases.values() if c.generator_model]
        if any(_model_key(name) == _model_key(model) for name in known):
            return True
        return False if len(known) == len(self.cases) else None


class BenchmarkManifest(StrictModel):
    """Portable across skills. Never include skill-specific author cases in this digest."""

    version: Literal[1] = 1
    packs: list[Identifier] = Field(min_length=1)
    assignments: dict[Identifier, Identifier]
    rubrics: dict[Identifier, BenchmarkRubric]
    checksum: Fingerprint

    def signature(self, tasks: list[Task]) -> str:
        obj = {
            "benchmark": self.model_dump(exclude={"checksum"}),
            "tasks": [t.model_dump() for t in tasks if t.kind != "author"],
        }
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()

    def validate_tasks(self, tasks: list[Task]) -> None:
        if (
            len(set(self.packs)) != len(self.packs)
            or set(self.packs) != set(self.assignments.values())
            or set(self.assignments) != {t.id for t in tasks if t.kind != "author"}
            or set(self.rubrics) != {t.id for t in tasks if t.kind == "qualitative"}
            or self.signature(tasks) != self.checksum
        ):
            raise ValueError("Frozen suite or benchmark provenance changed.")


class ExternalManifest(StrictModel):
    """Frozen provenance for an imported third-party benchmark (SkillsBench, Tessl, JSONL)."""

    version: Literal[1] = 1
    format: Literal["skillsbench", "tessl", "jsonl"]
    source_name: Text
    source_sha256: Fingerprint
    rubrics: dict[Identifier, BenchmarkRubric] = Field(default_factory=dict)
    skipped: int = Field(default=0, ge=0)
    checksum: Fingerprint

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if not self.rubrics:
            data.pop("rubrics", None)
        return data

    def signature(self, tasks: list[Task]) -> str:
        obj = {
            "external": self.model_dump(exclude={"checksum"}),
            "tasks": [t.model_dump() for t in tasks if t.kind != "author"],
        }
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()

    def validate_tasks(self, tasks: list[Task]) -> None:
        non_author = [t for t in tasks if t.kind != "author"]
        qual_ids = {t.id for t in non_author if t.kind == "qualitative"}
        if (
            not non_author
            or set(self.rubrics) != qual_ids
            or self.signature(tasks) != self.checksum
        ):
            raise ValueError("Frozen suite or external provenance changed.")


class Suite(StrictModel):
    version: int = Field(ge=1, le=1)
    tasks: list[Task] = Field(min_length=1)
    generation: Generation | None = None
    author: AuthorManifest | None = None
    benchmark: BenchmarkManifest | None = None
    external: ExternalManifest | None = None

    @property
    def all_rubrics(self) -> dict[str, BenchmarkRubric]:
        if self.benchmark:
            return dict(self.benchmark.rubrics)
        if self.generation and self.generation.rubrics:
            return dict(self.generation.rubrics)
        if self.external and self.external.rubrics:
            return dict(self.external.rubrics)
        return {}

    @model_serializer(mode="wrap")
    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        if self.generation is None:
            data.pop("generation", None)
        if self.author is None:
            data.pop("author", None)
        if self.benchmark is None:
            data.pop("benchmark", None)
        if self.external is None:
            data.pop("external", None)
        return data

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
        gen = self.generation
        if sum(x is not None for x in (self.benchmark, gen, self.external)) > 1:
            raise ValueError("Use one source for independent tasks.")
        if self.benchmark:
            self.benchmark.validate_tasks(self.tasks)
        elif self.external:
            self.external.validate_tasks(self.tasks)
        elif any(re.match(r"^abl8b-[a-z_]+-.+", t.id) for t in self.tasks):
            raise ValueError("Benchmark tasks require their original provenance.")
        elif any(t.kind == "qualitative" for t in self.tasks) and not (
            gen and gen.oracle == "blind_rubric"
        ):
            raise ValueError("Benchmark tasks require their original provenance.")
        authors = {t.id for t in self.tasks if t.kind == "author"}
        if self.author:
            if (
                authors != set(self.author.cases)
                or self.author.signature(self.tasks, gen) != self.author.checksum
            ):
                raise ValueError("Frozen suite or author provenance changed.")
        elif authors:
            raise ValueError("Author tasks require their original provenance.")
        if gen:
            non_author = [t for t in self.tasks if t.kind != "author"]
            if gen.oracle == "blind_rubric":
                qual_ids = {t.id for t in non_author if t.kind == "qualitative"}
                target_ids = {tid for tid, r in gen.rubrics.items() if not r.control}
                control_ids = {tid for tid, r in gen.rubrics.items() if r.control}
                if (
                    gen.profile != "universal"
                    or len(non_author) != len(qual_ids)
                    or set(gen.rubrics) != qual_ids
                    or len(target_ids) < 3
                    or not control_ids
                    or target_ids != set(gen.families)
                    or bool(gen.generator_model) != bool(gen.resolved_model)
                    or gen.signature(non_author) != gen.checksum
                ):
                    raise ValueError("Frozen suite or provenance changed. Regenerate the suite.")
            else:
                targets = {t.id for t in self.tasks if t.kind == "target"}
                if (
                    gen.profile == "universal"
                    or gen.rubrics
                    or not targets
                    or targets != set(gen.families)
                    or len(self.tasks) - len(targets) - len(authors) != 2
                    or bool(gen.generator_model) != bool(gen.resolved_model)
                    or gen.signature(non_author) != gen.checksum
                ):
                    raise ValueError("Frozen suite or provenance changed. Regenerate the suite.")
        elif {"abl8g-control-id", "abl8g-control-count"} <= {t.id for t in self.tasks}:
            raise ValueError("Generated tasks require their original provenance.")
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
        if (not loc and "Frozen suite" in first["msg"]) or "original provenance" in first["msg"]:
            raise ValueError("Frozen suite or provenance changed. Regenerate the suite.") from error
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
