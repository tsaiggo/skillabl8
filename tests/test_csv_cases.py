"""Independent CSV scenarios must distinguish plausible conversion mistakes."""

import csv
import io
import json

import pytest

from skillabl8.csv_cases import FAMILIES, build_csv
from skillabl8.suite import Expectations


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("seed", [0, 2147483647])
def test_csv_cases_have_reproducible_private_references(family: str, seed: int):
    words = ["Olive", "杏仁"]
    task = build_csv(family, seed, False, words=words)
    assert task == build_csv(family, seed, False, words=words)
    assert task.id == f"csv-{family}" and task.kind == "target"
    assert task.expect.evaluators == ["json_equals"]
    prompt, data = task.prompt.split("\n\n", 1)
    assert all(word in data and word not in prompt for word in words)
    zh = build_csv(family, seed, True, words=words)
    assert "字符串" in zh.prompt and zh.prompt.endswith(data)
    assert zh.expect == task.expect
    header, *body = csv.reader(io.StringIO(data, newline=""), strict=True)
    assert len(header) == len(set(header)) and body
    expected = [dict(zip(header, fields, strict=True)) for fields in body]
    assert task.expect.json_equals == expected
    assert task.expect.grade(json.dumps(expected, ensure_ascii=False), {}) == {"json_equals": True}
    assert task.expect.grade(json.dumps(body), {}) == {"json_equals": False}


def test_csv_family_coverage_and_seeded_variation():
    samples = {f: build_csv(f, 42, False) for f in FAMILIES}
    assert len(FAMILIES) == len(samples) == len({t.prompt for t in samples.values()}) == 8
    for family, task in samples.items():
        assert task == build_csv(family, 42, False)
        assert task.expect != build_csv(family, 43, False).expect
    csv_data = {f: t.prompt.split("\n\n", 1)[1] for f, t in samples.items()}
    assert " " in csv_data["headers"].splitlines()[0]
    assert len(csv_data["rows"].splitlines()) >= 4
    assert '"' in csv_data["comma"]
    assert '""' in csv_data["quotes"]
    assert not csv_data["unicode"].isascii()
    assert ",," in csv_data["empty"]
    assert len(csv_data["multiline"].splitlines()) >= 3
    assert any(v.startswith("0") and v.isdigit() for v in csv_data["numeric"].split(","))


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("constant", [True, False])
def test_csv_generation_rejects_a_vacuous_grader(
    monkeypatch: pytest.MonkeyPatch, family: str, constant: bool
):
    monkeypatch.setattr(Expectations, "grade", lambda *_: {"json_equals": constant})
    with pytest.raises(ValueError):
        build_csv(family, 2, False)


def test_csv_generation_aborts_if_encoding_changed_the_reference(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(csv, "DictReader", lambda *a, **kw: iter([{"field": "incorrect"}]))
    with pytest.raises(ValueError):
        build_csv("multiline", 5, False)


@pytest.mark.parametrize("bad", [[], ["a", "a"], ["x", "a\nb"], ["x", ""], ["a", "b,c"]])
def test_invalid_model_words_never_change_csv_structure(bad: list[str]):
    with pytest.raises(ValueError):
        build_csv("headers", 0, True, words=bad)


def test_unknown_family_or_out_of_range_seed_is_rejected():
    with pytest.raises(ValueError):
        build_csv("unsupported", 0, False)
    for seed in [-1, 2**31, True]:
        with pytest.raises(ValueError):
            build_csv("headers", seed, False)
