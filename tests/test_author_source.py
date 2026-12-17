"""Local author datasets are untrusted data, never code or implicit grading rules."""

import json
import os
from pathlib import Path

import pytest

from skillabl8.author_source import discover, read_author
from skillabl8.skills import Skill, resolve_skill

ROW = {"id": 1, "prompt": "Summarize", "expected_output": "Short and clear"}
AUTO = {"id": "auto", "prompt": "Return two", "expect": {"answer": "2"}}


@pytest.fixture
def skill(tmp_path: Path) -> Skill:
    folder = tmp_path / "repo" / "skills" / "package-name"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: sample\ndescription: Local test\n---\n")
    return resolve_skill(str(folder), [])


def dataset(folder: Path, *rows, **metadata) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "evals.json"
    path.write_text(json.dumps({"skill_name": "sample", "evals": rows or [ROW], **metadata}))
    return path


def test_discovery_limited_to_known_layouts_in_stable_order(skill):
    external = skill.path.parent.parent / "evals"
    dataset(external / "package-name")
    dataset(external / "sample" / "extra" / "nested")
    dataset(external / "sample" / ".private")
    dataset(skill.path / "other")
    assert not discover(skill)
    b = dataset(external / "sample" / "b")
    a = dataset(external / "sample" / "a")
    root = dataset(external / "sample")
    legacy = dataset(skill.path)
    nested = dataset(skill.path / "evals")
    assert discover(skill) == [nested, legacy, root, a, b]
    assert read_author(skill, a)[0].prompt == ROW["prompt"]


def test_discovery_never_searches_arbitrary_ancestors(skill, tmp_path):
    elsewhere = tmp_path / "repo" / "custom" / "package-name"
    elsewhere.mkdir(parents=True)
    dataset(tmp_path / "repo" / "evals" / "sample")
    assert not discover(skill.model_copy(update={"path": elsewhere}))
    assert not discover(skill.model_copy(update={"name": "../sample"}))


@pytest.mark.parametrize(
    "link", ["evals", "evals/sample", "evals/sample/a", "evals/sample/a/evals.json"]
)
def test_discovery_never_follows_links(skill, tmp_path, link):
    repo = skill.path.parent.parent
    path = repo / link
    path.parent.mkdir(parents=True, exist_ok=True)
    target = tmp_path / "PRIVATE"
    data = dataset(
        target / (repo / "evals/sample/a").relative_to(path)
        if path.name != "evals.json"
        else target
    )
    path.symlink_to(
        data if path.name == "evals.json" else target, target_is_directory=path.name != "evals.json"
    )
    assert not discover(skill)
    with pytest.raises(ValueError):
        read_author(skill, repo / "evals/sample/a/evals.json")


def test_rejects_undiscovered_paths_and_unbounded_suites(skill, tmp_path):
    with pytest.raises(ValueError):
        read_author(skill, dataset(tmp_path / "elsewhere"))
    external = skill.path.parent.parent / "evals" / "sample"
    for n in range(33):
        dataset(external / str(n))
    with pytest.raises(ValueError):
        discover(skill)


@pytest.mark.parametrize(
    "payload",
    [
        b"PRIVATE",
        b"\xff",
        b"[]",
        b'{"skill_name":"sample","evals":[]}',
        b'{"skill_name":"PRIVATE","evals":[{}]}',
        b'{"skill_name":"sample","evals":[],"evals":[{}]}',
        b'{"skill_name":"sample","evals":[{"id":NaN}]}',
        b'{"skill_name":"sample","evals":[{}]}' + b" " * 2**20,
        json.dumps({"skill_name": "sample", "evals": [ROW] * 129}).encode(),
    ],
)
def test_invalid_or_oversized_document_has_redacted_error(skill, payload):
    path = dataset(skill.path)
    path.write_bytes(payload)
    with pytest.raises(ValueError) as error:
        read_author(skill, path)
    assert "PRIVATE" not in str(error.value) and str(skill.path) not in str(error.value)


def test_actual_rubric_shapes_are_preserved_but_never_executed(skill):
    path = dataset(
        skill.path / "evals",
        {**ROW, "expectations": ["Uses fields", "Preserves order"], "files": []},
        {
            **ROW,
            "id": "unslop",
            "assertions": [{"name": "plain", "type": "qualitative", "check": "No jargon"}],
        },
        {**ROW, "id": 0, "expected_output": "2"},
    )
    first, second, last = read_author(skill, path)
    assert [first.id, second.id, last.id] == ["1", "unslop", "0"]
    assert first.criteria == ["Uses fields", "Preserves order"] and second.criteria == ["No jargon"]
    assert last.expected_output == "2" and last.criteria == []
    for row in first, second, last:
        assert not row.issue and row.expect is None
        assert row.files == {} and row.prompt == ROW["prompt"]


def test_exact_checks_and_provenance_preserve_json_null_and_override_defaults(skill):
    path = dataset(
        skill.path,
        AUTO,
        {
            "id": 2,
            "prompt": "Empty JSON",
            "expect": {"json_equals": None},
            "split": "test",
            "provenance": {"model": "openai/astra-6.3"},
        },
        {"id": 3, "prompt": "Assign x", "expect": {"python_ast": "x=2"}},
        split="dev",
        generator_model="base",
    )
    exact, empty, code = read_author(skill, path)
    assert exact.expect and exact.expect.grade("2", {}) == {"answer": True}
    assert empty.expect and empty.expect.grade("null", {}) == {"json_equals": True}
    assert code.expect and code.expect.grade("x = 2", {}) == {"python_ast": True}
    assert (exact.split, exact.generator_model) == ("dev", "base")
    assert (empty.split, empty.generator_model) == ("test", "openai/astra-6.3")
    assert (
        read_author(skill, dataset(skill.path, AUTO, provenance={"model": "astra"}))[
            0
        ].generator_model
        == "astra"
    )


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        True,
        {},
        {"id": 1, "prompt": "No evidence"},
        {**AUTO, "id": True},
        {**AUTO, "prompt": " "},
        {**AUTO, "expected_output": 42},
        {**AUTO, "command": "touch PRIVATE"},
        {**AUTO, "expect": {"command": "touch PRIVATE"}},
        {**AUTO, "expect": {"contains": ["ok"]}},
        {**AUTO, "expect": {"files": {"path": "x"}}},
        {**AUTO, "expect": {}},
        {**AUTO, "expect": {"answer": 4}},
        {**AUTO, "expect": {"python_ast": "bad syntax!"}},
        {**AUTO, "expectations": "PRIVATE"},
        {**AUTO, "assertions": [{"check": "ok", "command": "PRIVATE"}]},
        {**AUTO, "assertions": [{"type": "command", "check": "touch PRIVATE"}]},
        {**AUTO, "provenance": {"model": False}},
        {**AUTO, "split": "test\nPRIVATE"},
    ],
)
def test_unsupported_case_cannot_silently_pass_or_prevent_valid_siblings(skill, invalid):
    path = dataset(skill.path, invalid, {**AUTO, "id": 2})
    bad, good = read_author(skill, path)
    assert bad.issue and "PRIVATE" not in bad.issue
    assert bad.expect is None and not bad.files
    assert good.expect and not good.issue


def test_only_explicit_utf8_fixtures_are_loaded_and_original_names_preserved(skill):
    directory = skill.path / "evals"
    files = ["files/a.txt", "fixtures/nested/b.csv", "evals/files/c.json"]
    path = dataset(directory, {**AUTO, "files": files})
    for name in [*files, "files/ignored.txt"]:
        fixture = directory / name.removeprefix("evals/")
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_bytes("你好\r\n".encode())
    (row,) = read_author(skill, path)
    assert not row.issue and row.files == dict.fromkeys(files, "你好\r\n")


@pytest.mark.parametrize(
    "name",
    [
        "SKILL.md",
        "evals.json",
        "input.txt",
        "../files/x.txt",
        "/etc/passwd",
        "files/../SKILL.md",
        "files//x.txt",
        "files/.config/x.txt",
        "files/AGENTS.override.md",
        "files/agents.md",
        "files/evals.json",
        "files/answer.txt",
        "fixtures/expected_output.json",
        "files/SKILL.md",
        "files/script.sh",
        "files/a.py",
        "files/a.exe",
        "files/a.txt:ads",
        "files/x\\y.txt",
    ],
)
def test_forbidden_paths_even_when_file_exists(skill, name):
    directory = skill.path / "evals"
    path = dataset(directory, {**AUTO, "files": [name]})
    if name != "evals.json" and not Path(name).is_absolute() and ".." not in Path(name).parts:
        fixture = directory / name
        fixture.parent.mkdir(parents=True, exist_ok=True)
        fixture.write_text("PRIVATE")
    (row,) = read_author(skill, path)
    assert row.issue and "PRIVATE" not in row.issue and name not in row.issue
    assert row.files == {} and row.expect is None


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "symlink",
        "parent_link",
        "hardlink",
        "binary",
        "invalid_utf8",
        "oversized",
        "too_many",
        "case_collision",
        "executable",
    ],
)
def test_no_partial_files_or_grading_on_unsafe_input(skill, tmp_path, problem):
    folder = skill.path / "evals"
    names = ["files/ok.txt", "fixtures/input.txt"]
    (folder / "files").mkdir(parents=True)
    (folder / names[0]).write_text("ok")
    other = tmp_path / "PRIVATE"
    other.write_text("PRIVATE")
    file = folder / names[1]
    if problem != "parent_link":
        file.parent.mkdir()
    if problem == "symlink":
        file.symlink_to(other)
    elif problem == "parent_link":
        (tmp_path / "input.txt").write_text("PRIVATE")
        file.parent.symlink_to(tmp_path, target_is_directory=True)
    elif problem == "hardlink":
        file.hardlink_to(other)
    elif problem == "too_many":
        names = [f"files/{n}.txt" for n in range(9)]
        for name in names:
            (folder / name).write_text("data")
    elif problem == "case_collision":
        names = ["files/ok.txt", "files/OK.txt"]
        (folder / names[1]).write_text("PRIVATE")
    elif problem == "executable":
        file.write_text("PRIVATE")
        file.chmod(0o755)
    elif problem != "missing":
        file.write_bytes(
            {"binary": b"PRIVATE\0", "invalid_utf8": b"\xff", "oversized": b"x" * 262145}[problem]
        )
    (row,) = read_author(skill, dataset(folder, {**AUTO, "files": names}))
    assert row.issue and "PRIVATE" not in row.issue
    assert row.files == {} and row.expect is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX")
def test_never_open_special_files(skill):
    folder = skill.path / "evals"
    path = dataset(folder, {**AUTO, "files": ["files/a.txt"]})
    (folder / "files").mkdir()
    os.mkfifo(folder / "files" / "a.txt")
    assert read_author(skill, path)[0].issue


def test_digest_is_raw_bytes_and_manual_marker_is_internal(skill):
    import hashlib

    path = dataset(skill.path, AUTO, {**ROW, "expect": {"manual": True}})
    raw = b"\xef\xbb\xbf" + path.read_bytes() + b"\n"
    path.write_bytes(raw)
    first, second = read_author(skill, path)
    assert first.source_sha256 == hashlib.sha256(raw).hexdigest()
    assert second.issue and second.expect is None


def test_fixture_budget_is_cumulative_even_for_repeated_references(skill):
    path = dataset(
        skill.path, *[{**AUTO, "id": n, "files": ["files/large.txt"]} for n in range(17)]
    )
    (skill.path / "files").mkdir()
    (skill.path / "files/large.txt").write_bytes(b"x" * 2**18)
    rows = read_author(skill, path)
    assert not rows[15].issue and rows[16].issue and not rows[16].files


def test_dataset_bytes_helper_rechecks_after_discovery(skill, tmp_path):
    from skillabl8.author_source import read_dataset_bytes

    folder = skill.path / "evals"
    path = dataset(folder)
    assert discover(skill) == [path] and read_dataset_bytes(path) == path.read_bytes()
    folder.rename(tmp_path / "PRIVATE")
    folder.symlink_to(tmp_path / "PRIVATE", target_is_directory=True)
    with pytest.raises(ValueError) as error:
        read_dataset_bytes(path)
    assert "PRIVATE" not in str(error.value)


def test_fixture_directories_do_not_double_as_external_suites(skill):
    external = skill.path.parent.parent / "evals" / skill.name
    root = dataset(external)
    for name in ("files", "FIXTURES", "trailing.", ".hidden"):
        dataset(external / name)
    assert discover(skill) == [root]


@pytest.mark.parametrize("secret", ["source", "exact", "rubric", "check"])
def test_renaming_the_source_or_reference_does_not_make_it_a_fixture(skill, secret):
    folder = skill.path / "evals"
    path = dataset(
        folder,
        {
            **AUTO,
            "expected_output": "PRIVATE rubric",
            "expectations": ["PRIVATE check"],
            "files": ["files/data.txt"],
        },
    )
    (folder / "files").mkdir()
    (folder / "files/data.txt").write_text(
        {
            "source": path.read_text(),
            "exact": "2\n",
            "rubric": "PRIVATE rubric",
            "check": "PRIVATE check",
        }[secret]
    )
    (row,) = read_author(skill, path)
    assert row.issue and row.expect is None and not row.files


def test_ids_are_labels_and_not_paths_or_shell_arguments(skill):
    path = dataset(skill.path, {**ROW, "id": "Writing sample 2"}, {**AUTO, "id": -1})
    labels = read_author(skill, path)
    assert [row.id for row in labels if not row.issue] == ["Writing sample 2", "-1"]


@pytest.mark.parametrize(
    ("rule", "value"),
    [
        ({"json_equals": {"a": 1}}, '{"a":1}'),
        ({"python_ast": "x=1"}, "x = 1  # formatting"),
    ],
)
def test_formatted_equivalent_references_do_not_become_inputs(skill, rule, value):
    path = dataset(skill.path, {**AUTO, "expect": rule, "files": ["files/data.txt"]})
    (skill.path / "files").mkdir()
    (skill.path / "files/data.txt").write_text(value)
    (row,) = read_author(skill, path)
    assert row.issue and row.expect is None and not row.files


def test_python_references_are_only_compared_as_syntax(skill, tmp_path):
    sentinel = tmp_path / "must-not-exist"
    source = f"open({str(sentinel)!r}, 'w').close()"
    path = dataset(skill.path, {**AUTO, "expect": {"python_ast": source}})
    (row,) = read_author(skill, path)
    assert row.expect and row.expect.grade(source, {}) == {"python_ast": True}
    assert not sentinel.exists()
