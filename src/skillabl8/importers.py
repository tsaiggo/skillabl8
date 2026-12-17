"""Import third-party skill benchmarks (SkillsBench, Tessl, JSONL) into frozen SkillAbl8 suites."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from pathlib import Path
from typing import Literal

import yaml
from pydantic import JsonValue

from .evaluators import parse_json
from .suite import (
    BenchmarkRubric,
    Expectations,
    ExternalManifest,
    SandboxCheck,
    Suite,
    Task,
    Viewport,
)

type ImportFormat = Literal["auto", "skillsbench", "tessl", "jsonl"]

_MAX_TASKS = 100
_MAX_FILES_PER_TASK = 8
_MAX_FILE_BYTES = 32 * 1024
_MAX_TOTAL_BYTES = 4 * 1024 * 1024
_VISUAL_VIEWPORTS: tuple[tuple[int, int], ...] = ((390, 844), (1440, 900))
_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _clean_id(raw: str, prefix: str, index: int) -> str:
    cleaned = _SLUG_RE.sub("-", raw.strip()).strip("-._")[:72]
    if not cleaned or not cleaned[0].isalnum():
        return f"{prefix}-{index}"
    return f"{prefix}-{cleaned}" if not cleaned.startswith(prefix) else cleaned


def _safe_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._ -]+", "-", raw.strip()).strip(" -")[:80]
    return cleaned or "external-dataset"


def _read_text_bounded(path: Path, *, max_bytes: int, budget: list[int]) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Refusing non-regular or symlinked file: {path.name}")
    size = path.stat().st_size
    if size > max_bytes or budget[0] + size > _MAX_TOTAL_BYTES:
        raise ValueError(f"Imported source exceeds size limit ({path.name}).")
    budget[0] += size
    return path.read_bytes().decode("utf-8")


def _read_fixture_dir(folder: Path, budget: list[int]) -> dict[str, str]:
    files: dict[str, str] = {}
    if not folder.is_dir() or folder.is_symlink():
        return files
    for child in sorted(folder.rglob("*")):
        if child.is_symlink():
            raise ValueError(f"Refusing symlink in task fixtures: {child.name}")
        if not child.is_file():
            continue
        rel = child.relative_to(folder).as_posix()
        if any(part.startswith(".") or part.lower() == "agents.md" for part in rel.split("/")):
            continue
        if len(files) >= _MAX_FILES_PER_TASK:
            break
        try:
            files[rel] = _read_text_bounded(child, max_bytes=_MAX_FILE_BYTES, budget=budget)
        except UnicodeDecodeError:
            # Skip binary assets in fixture directories cleanly.
            continue
    return files


def _build_task_from_record(
    rec: dict,
    *,
    prefix: str,
    index: int,
    base_dir: Path | None,
    budget: list[int],
    default_modality: Literal["auto", "text", "visual"],
) -> tuple[Task, BenchmarkRubric | None] | None:
    prompt = (
        rec.get("prompt") or rec.get("instruction") or rec.get("input") or rec.get("question") or ""
    )
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    prompt = prompt.strip()

    raw_id = str(rec.get("id") or rec.get("task_id") or rec.get("name") or index)
    tid = _clean_id(raw_id, prefix, index)

    # Parse inline files dict or relative file list.
    files: dict[str, str] = {}
    raw_files = rec.get("files")
    if isinstance(raw_files, dict):
        for k, v in raw_files.items():
            if not isinstance(k, str) or not isinstance(v, str):
                return None
            if len(v.encode("utf-8")) > _MAX_FILE_BYTES:
                return None
            files[k] = v
    elif isinstance(raw_files, list) and base_dir is not None:
        for item in raw_files[:_MAX_FILES_PER_TASK]:
            if not isinstance(item, str):
                continue
            target = (base_dir / item).resolve()
            if not target.is_relative_to(base_dir.resolve()):
                raise ValueError("Task file path escapes source directory.")
            if target.is_file():
                files[Path(item).as_posix()] = _read_text_bounded(
                    target, max_bytes=_MAX_FILE_BYTES, budget=budget
                )
    if len(files) > _MAX_FILES_PER_TASK:
        return None

    is_control = bool(
        rec.get("control") is True
        or str(rec.get("kind") or rec.get("role") or "").strip().lower() == "control"
    )
    kind: Literal["target", "control"] = "control" if is_control else "target"

    # Extract explicit automatic expectations first.
    raw_expect = rec.get("expect")
    expect_obj: dict = raw_expect if isinstance(raw_expect, dict) else {}
    answer = expect_obj.get("answer")
    if answer is None:
        for alias in ("expected_answer", "answer", "expected"):
            val = rec.get(alias)
            if isinstance(val, str) and val.strip():
                answer = val.strip()
                break
    contains_raw = expect_obj.get("contains") or rec.get("contains")
    contains = (
        [str(x).strip() for x in contains_raw if isinstance(x, str) and x.strip()]
        if isinstance(contains_raw, list)
        else []
    )
    has_json = "json_equals" in expect_obj or "json_equals" in rec
    json_val: JsonValue = (
        expect_obj["json_equals"] if "json_equals" in expect_obj else rec.get("json_equals")
    )
    py_ast = expect_obj.get("python_ast") or rec.get("python_ast")
    expect_files = expect_obj.get("files") if isinstance(expect_obj.get("files"), dict) else {}
    raw_cmd = expect_obj.get("command") or rec.get("command") or rec.get("test_command")
    cmd_check: SandboxCheck | None = None
    if isinstance(raw_cmd, str) and raw_cmd.strip():
        cmd_check = SandboxCheck(run=raw_cmd.strip())
    elif isinstance(raw_cmd, dict):
        try:
            cmd_check = SandboxCheck.model_validate(raw_cmd)
        except ValueError:
            return None

    has_auto = bool(
        (isinstance(answer, str) and answer.strip())
        or contains
        or has_json
        or (isinstance(py_ast, str) and py_ast.strip())
        or expect_files
        or cmd_check is not None
    )

    if has_auto:
        kwargs: dict[str, object] = {}
        if isinstance(answer, str) and answer.strip():
            kwargs["answer"] = answer.strip()
        if contains:
            kwargs["contains"] = contains
        if has_json:
            kwargs["json_equals"] = json_val
        if isinstance(py_ast, str) and py_ast.strip():
            kwargs["python_ast"] = py_ast
        if expect_files:
            kwargs["files"] = expect_files
        if cmd_check is not None:
            kwargs["command"] = cmd_check
        try:
            task = Task(
                id=tid,
                kind=kind,
                prompt=prompt,
                files=files,
                expect=Expectations(**kwargs),  # type: ignore[arg-type]
            )
            task.validate_workspace()
            return task, None
        except ValueError:
            return None

    # Otherwise extract qualitative rubric criteria.
    criteria: list[str] = []
    expected_out = rec.get("expected_output")
    if isinstance(expected_out, str) and expected_out.strip():
        criteria.append(expected_out.strip())
    for key in ("criteria", "rubric", "assertions", "expectations"):
        val = rec.get(key)
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, str) and entry.strip():
                    criteria.append(entry.strip())
                elif isinstance(entry, dict):
                    desc = entry.get("description") or entry.get("text") or entry.get("criterion")
                    if isinstance(desc, str) and desc.strip():
                        criteria.append(desc.strip())
        elif isinstance(val, str) and val.strip():
            criteria.append(val.strip())
    # Deduplicate criteria while preserving order.
    deduped = list(dict.fromkeys(criteria))[:32]
    if not deduped:
        return None

    rec_mod = str(rec.get("modality") or "").strip().lower()
    if default_modality in ("text", "visual"):
        mod: Literal["text", "visual"] = default_modality
    elif rec_mod == "visual":
        mod = "visual"
    else:
        mod = "text"
    viewports = (
        [Viewport(width=w, height=h) for w, h in _VISUAL_VIEWPORTS]
        if mod == "visual" and not is_control
        else []
    )
    if is_control:
        mod = "text"
    try:
        task = Task(
            id=tid,
            kind="qualitative",
            prompt=prompt,
            files=files,
            expect=Expectations(manual=True),
        )
        task.validate_workspace()
        rubric = BenchmarkRubric(
            criteria=deduped,
            control=is_control,
            modality=mod,
            viewports=viewports,
        )
        return task, rubric
    except ValueError:
        return None


def _detect_format(source: Path) -> Literal["skillsbench", "tessl", "jsonl"]:
    if source.is_file():
        suffix = source.suffix.lower()
        if suffix == ".jsonl":
            return "jsonl"
        text = source.read_bytes()[:65536].decode("utf-8", errors="replace").lstrip()
        if suffix in (".yaml", ".yml"):
            return "tessl"
        if text.startswith("{"):
            try:
                parsed = json.loads(source.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and any(k in parsed for k in ("tasks", "evals")):
                    return "tessl"
            except (OSError, ValueError):
                pass
        return "jsonl"
    if source.is_dir():
        # SkillsBench layout: subdirectories containing instruction.md / prompt.md.
        for child in sorted(source.iterdir()):
            if child.is_dir() and (
                (child / "instruction.md").is_file() or (child / "prompt.md").is_file()
            ):
                return "skillsbench"
        if any(
            (source / name).is_file()
            for name in ("evals.json", "tasks.json", "evals.yaml", "tasks.yaml")
        ):
            return "tessl"
        if any(source.glob("*.jsonl")):
            return "jsonl"
    raise ValueError(
        "Could not detect dataset format. Specify --format skillsbench, tessl or jsonl."
    )


def _load_skillsbench(
    source: Path, budget: list[int], modality: Literal["auto", "text", "visual"]
) -> tuple[list[tuple[Task, BenchmarkRubric | None]], int, str]:
    if not source.is_dir():
        raise ValueError("SkillsBench import expects a directory containing task folders.")
    digest = hashlib.sha256()
    items: list[tuple[Task, BenchmarkRubric | None]] = []
    skipped = 0
    idx = 0
    for child in sorted(source.iterdir()):
        if not child.is_dir() or child.is_symlink() or child.name.startswith("."):
            continue
        prompt_file = child / "instruction.md"
        if not prompt_file.is_file():
            prompt_file = child / "prompt.md"
        if not prompt_file.is_file():
            continue
        idx += 1
        prompt = _read_text_bounded(prompt_file, max_bytes=64 * 1024, budget=budget)
        digest.update(child.name.encode("utf-8") + b"\0" + prompt.encode("utf-8"))

        meta: dict = {}
        for meta_name in ("task.toml", "metadata.json", "task.yaml", "task.yml"):
            mp = child / meta_name
            if mp.is_file() and not mp.is_symlink():
                raw_text = _read_text_bounded(mp, max_bytes=64 * 1024, budget=budget)
                digest.update(raw_text.encode("utf-8"))
                if meta_name.endswith(".toml"):
                    meta = tomllib.loads(raw_text)
                elif meta_name.endswith(".json"):
                    parsed = parse_json(raw_text)
                    if isinstance(parsed, dict):
                        meta = parsed
                else:
                    parsed = yaml.safe_load(raw_text)
                    if isinstance(parsed, dict):
                        meta = parsed
                break

        files: dict[str, str] = {}
        for sub in ("files", "environment", "fixtures"):
            if (child / sub).is_dir():
                files.update(_read_fixture_dir(child / sub, budget))
        meta = dict(meta)
        meta.setdefault("id", child.name)
        meta["prompt"] = prompt
        if files:
            meta["files"] = files
        # Default fallback criterion if a SkillsBench task provides tests/ without inline rubric.
        if (
            not any(
                k in meta
                for k in (
                    "expect",
                    "expected",
                    "answer",
                    "expected_answer",
                    "criteria",
                    "rubric",
                    "assertions",
                    "expectations",
                    "expected_output",
                )
            )
            and (child / "tests").is_dir()
        ):
            meta["criteria"] = [
                f"Satisfies all requirements described in {child.name} instruction accurately and completely."
            ]

        built = _build_task_from_record(
            meta,
            prefix="sb",
            index=idx,
            base_dir=child,
            budget=budget,
            default_modality=modality,
        )
        if built is None:
            skipped += 1
        else:
            items.append(built)
    return items, skipped, digest.hexdigest()


def _load_tessl(
    source: Path, budget: list[int], modality: Literal["auto", "text", "visual"]
) -> tuple[list[tuple[Task, BenchmarkRubric | None]], int, str]:
    target_file = source
    if source.is_dir():
        for name in ("evals.json", "tasks.json", "evals.yaml", "tasks.yaml"):
            cand = source / name
            if cand.is_file():
                target_file = cand
                break
        else:
            raise ValueError(
                "Tessl directory must contain evals.json, tasks.json, evals.yaml or tasks.yaml."
            )
    raw_text = _read_text_bounded(target_file, max_bytes=_MAX_TOTAL_BYTES, budget=budget)
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    parsed = (
        parse_json(raw_text) if target_file.suffix.lower() == ".json" else yaml.safe_load(raw_text)
    )
    if isinstance(parsed, dict):
        records = parsed.get("tasks") or parsed.get("evals") or parsed.get("cases")
    elif isinstance(parsed, list):
        records = parsed
    else:
        records = None
    if not isinstance(records, list):
        raise ValueError("Invalid Tessl evals file: expected a tasks/evals array.")
    items: list[tuple[Task, BenchmarkRubric | None]] = []
    skipped = 0
    for idx, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            skipped += 1
            continue
        built = _build_task_from_record(
            rec,
            prefix="tessl",
            index=idx,
            base_dir=target_file.parent,
            budget=budget,
            default_modality=modality,
        )
        if built is None:
            skipped += 1
        else:
            items.append(built)
    return items, skipped, digest


def _load_jsonl(
    source: Path, budget: list[int], modality: Literal["auto", "text", "visual"]
) -> tuple[list[tuple[Task, BenchmarkRubric | None]], int, str]:
    if source.is_dir():
        files = sorted(source.glob("*.jsonl"))
        if len(files) != 1:
            raise ValueError("Pass a specific .jsonl/.json file for jsonl import.")
        source = files[0]
    raw_text = _read_text_bounded(source, max_bytes=_MAX_TOTAL_BYTES, budget=budget)
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    stripped = raw_text.lstrip()
    records: list[object]
    if stripped.startswith("["):
        parsed = parse_json(raw_text)
        if not isinstance(parsed, list):
            raise ValueError("Expected a JSON array of task records.")
        records = list(parsed)
    else:
        records = []
        for line_no, line in enumerate(raw_text.splitlines(), start=1):
            text = line.strip()
            if not text:
                continue
            try:
                records.append(parse_json(text))
            except ValueError as exc:
                raise ValueError(f"Invalid JSONL record on line {line_no}.") from exc
    items: list[tuple[Task, BenchmarkRubric | None]] = []
    skipped = 0
    for idx, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            skipped += 1
            continue
        built = _build_task_from_record(
            rec,
            prefix="ext",
            index=idx,
            base_dir=source.parent,
            budget=budget,
            default_modality=modality,
        )
        if built is None:
            skipped += 1
        else:
            items.append(built)
    return items, skipped, digest


def _save_external_suite(path: Path, suite: Suite) -> Path:
    expanded = path.expanduser()
    if expanded.is_symlink():
        raise ValueError("Refusing a symlink output.")
    dest = expanded.resolve()
    if expanded.exists():
        raise ValueError("Output already exists. Choose a new file.")
    if dest.name.casefold() == "skill.md" or any(
        (parent / "SKILL.md").is_file() for parent in (dest, *dest.parents)
    ):
        raise ValueError("Save the imported suite outside all skill directories.")
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(
        dest, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as handle:
        handle.write(suite.model_dump_json(indent=2) + "\n")
    return dest


def import_suite(
    source: Path,
    *,
    fmt: ImportFormat = "auto",
    name: str | None = None,
    modality: Literal["auto", "text", "visual"] = "auto",
    limit: int | None = None,
    output: Path | None = None,
) -> tuple[Suite, dict]:
    """Import an external benchmark into a cryptographically frozen SkillAbl8 Suite."""
    src = source.expanduser()
    if not src.exists() or src.is_symlink():
        raise ValueError(f"Import source does not exist or is a symlink: {source}")
    resolved_fmt: Literal["skillsbench", "tessl", "jsonl"] = (
        _detect_format(src) if fmt == "auto" else fmt
    )
    budget = [0]
    if resolved_fmt == "skillsbench":
        raw_items, skipped, source_sha = _load_skillsbench(src, budget, modality)
    elif resolved_fmt == "tessl":
        raw_items, skipped, source_sha = _load_tessl(src, budget, modality)
    else:
        raw_items, skipped, source_sha = _load_jsonl(src, budget, modality)

    # Deduplicate task IDs and (prompt, files) inputs while enforcing _MAX_TASKS.
    cap = min(limit, _MAX_TASKS) if limit is not None else _MAX_TASKS
    if cap < 1:
        raise ValueError("--limit must be at least 1.")
    tasks: list[Task] = []
    rubrics: dict[str, BenchmarkRubric] = {}
    seen_inputs: set[tuple[str, tuple[tuple[str, str], ...]]] = set()
    seen_ids: set[str] = set()
    for task, rubric in raw_items:
        if len(tasks) >= cap:
            break
        key = (task.prompt.strip(), tuple(sorted(task.files.items())))
        if key in seen_inputs:
            skipped += 1
            continue
        tid = task.id
        if tid in seen_ids:
            suffix = 2
            while f"{tid}-{suffix}" in seen_ids:
                suffix += 1
            tid = f"{tid}-{suffix}"
            task = task.model_copy(update={"id": tid})
        seen_inputs.add(key)
        seen_ids.add(tid)
        tasks.append(task)
        if rubric is not None:
            rubrics[tid] = rubric

    if not tasks:
        raise ValueError(f"No usable tasks found in {resolved_fmt} source (skipped {skipped}).")

    dataset_name = _safe_name(name or src.stem or src.name)
    manifest = ExternalManifest(
        format=resolved_fmt,
        source_name=dataset_name,
        source_sha256=source_sha,
        rubrics=rubrics,
        skipped=skipped,
        checksum="0" * 64,
    )
    manifest.checksum = manifest.signature(tasks)
    suite = Suite(version=1, tasks=tasks, external=manifest)

    saved_path = _save_external_suite(output, suite) if output is not None else None
    targets_n = sum(t.kind == "target" for t in tasks) + sum(
        not r.control for r in rubrics.values()
    )
    controls_n = sum(t.kind == "control" for t in tasks) + sum(r.control for r in rubrics.values())
    visual_n = sum(r.modality == "visual" for r in rubrics.values())
    evaluators = sorted({e for t in tasks for e in t.expect.evaluators})
    if visual_n and "visual" not in evaluators:
        evaluators = sorted([*evaluators, "visual"])

    summary = {
        "mode": "saved" if saved_path else "preview",
        "format": resolved_fmt,
        "source_name": dataset_name,
        "source_sha256": source_sha,
        "suite_sha256": suite.sha256,
        "tasks": len(tasks),
        "targets": targets_n,
        "controls": controls_n,
        "qualitative": len(rubrics),
        "visual": visual_n,
        "skipped": skipped,
        "evaluators": evaluators,
        "output": str(saved_path) if saved_path else None,
    }
    return suite, summary
