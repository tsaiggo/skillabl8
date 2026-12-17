"""Exercise opt-in judging, resumption and read-only overlays through the public CLI."""

import hashlib
import json

import pytest
from test_author_flow import Harness, call, make, run

from skillabl8 import cli, judge_provider


def verdict(payload):
    return {
        side: [
            {
                "index": i,
                "verdict": "pass" if payload[side] == "private-good" else "fail",
                "reason": "private-reason",
                "evidence": payload[side],
            }
            for i in range(1, len(payload["criteria"]) + 1)
        ]
        for side in ("A", "B")
    }


@pytest.fixture
def calls(tmp_path, monkeypatch):
    requests = []
    monkeypatch.setenv("SKILLABL8_HOME", str(tmp_path / "records"))
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    agent = Harness()
    monkeypatch.setattr(cli, "Codex", lambda: agent)

    def evaluate(model, payload, *, timeout):
        requests.append((model, payload, timeout))
        return "grader-2026-07-15", verdict(payload)

    monkeypatch.setattr(judge_provider, "evaluate", evaluate)
    return requests


def experiment(root, count=1, *, manual=True):
    skill, _ = make(root, count=count, manual=manual)
    return run("try", skill, "--author-evals", "-m", "subject", "--run")["skills"][0]["run_id"]


def test_preview_and_paid_guards(tmp_path, calls, monkeypatch):
    rid = experiment(tmp_path, 2)
    args = ["judge", rid, "-m", "grader"]
    out = tmp_path / "result.json"
    monkeypatch.delenv("CODEX_API_KEY")
    preview = run(*args, "--max-calls", 3)
    assert preview["status"] == "plan" and preview["pairs"] == 2
    assert preview["calls"] == 0 and preview["planned_calls"] == 4
    assert preview["max_calls"] == 3 and preview["generator_overlap"] is None
    assert "private-" not in str(preview)
    assert "--run" in call(*args) and "OpenAI" in call(*args)
    assert "CODEX_API_KEY" in call(*args, "--run", "-o", out, code=2)
    monkeypatch.setenv("CODEX_API_KEY", "fixture")
    call(*args, "--run", code=2)
    call(*args, "-o", out, code=2)
    call(*args, "--run", "--max-calls", 3, "-o", out, code=2)
    call("judge", rid, "--run", "-o", out, "-m", "bad model", code=2)
    call(*args, "--run", "-o", tmp_path / "skills/writer/judgments.json", code=2)
    assert not out.exists()
    out.write_text("original")
    call(*args, "--run", "-o", out, code=2)
    assert out.read_text() == "original" and calls == []


def test_blind_model_and_generator_overlap_replay_and_privacy(tmp_path, calls, monkeypatch):
    skill, path = make(tmp_path, count=2)
    data = json.loads(path.read_text())
    data["provenance"] = {"model": "openai/grader"}
    path.write_text(json.dumps(data))
    rid = run("audit", skill, "--author-evals", "--from", "GRADER", "--to", "negative", "--run")[
        "skills"
    ][0]["run_id"]
    path.unlink()
    before = run("report", rid)
    out, html = tmp_path / "grades.json", tmp_path / "summary.html"
    args = ["judge", rid, "-m", "alias"]
    result = run(*args, "--run", "-o", out, "--timeout", 35)
    assert result["status"] == "complete" and result["calls"] == len(calls) == 8
    assert result["reused_calls"] == 0 and result["scored_pairs"] == 4
    assert result["overlaps"] == ["GRADER"] and result["generator_overlap"] is True
    assert result["resolved_model"] == "grader-2026-07-15"
    for (model, p, timeout), (_, q, _) in zip(calls[::2], calls[1::2], strict=True):
        assert model == "alias" and timeout == 35
        assert set(p) == {"prompt", "files", "A", "B", "criteria"}
        assert p["criteria"] == ["private-rubric", "Do not invent names."]
        assert {p["A"], p["B"]} == {"private-good", "private-wrong"}
        assert q == {**p, "A": p["B"], "B": p["A"]}
    assert out.stat().st_mode & 0o777 == 0o600
    assert "private-reason" in out.read_text()
    assert "fixture" not in out.read_text()
    monkeypatch.delenv("CODEX_API_KEY")
    report = ["report", rid, "--judge-in", out]
    graded = run(*report, "--html", html)
    assert graded["judge"] == result
    assert graded["decisions"] == before["decisions"] and graded["upgrade"] == before["upgrade"]
    for m, delta in (("GRADER", 1), ("negative", -1)):
        r = graded["author_results"][m]
        assert r["scored"]["delta"] == delta
        assert (r["judged_pairs"], r["reviewed_pairs"], r["pending_pairs"]) == (2, 0, 0)
    assert run("report", rid) == before
    terminal = call(*report, "--details")
    assert "LLM Judge" in terminal and "same model" in terminal.lower()
    assert "grader-2026-07-15" in html.read_text() and "LLM Judge" in html.read_text()
    assert "private-" not in str(graded) + html.read_text() + terminal + str(result)
    call(*report, "--review-in", out, code=2)
    call(*report, "--review-out", tmp_path / "bad.json", code=2)
    call(*args, "--resume", out, code=2)
    assert len(calls) == 8


@pytest.mark.parametrize(
    "issue", ["refused", "invalid_response", "provider_error", "model_changed", "interrupted"]
)
def test_partial_resume_preserves_verified_rounds(tmp_path, calls, monkeypatch, issue):
    rid = experiment(tmp_path, count=2)
    args = ["judge", rid, "-m", "grader"]
    first, second = tmp_path / "partial.json", tmp_path / "resumed.json"
    good = judge_provider.evaluate

    def broken(model, payload, *, timeout):
        resolved, raw = good(model, payload, timeout=timeout)
        if len(calls) == 4:
            if issue == "refused":
                raise judge_provider.RefusalError("private-refusal")
            if issue == "provider_error":
                raise ValueError("private-provider")
            if issue == "interrupted":
                raise KeyboardInterrupt
            if issue == "model_changed":
                return "different", raw
            raw["A"][0]["evidence"] = "private-hallucination"
        return resolved, raw

    monkeypatch.setattr(judge_provider, "evaluate", broken)
    partial = run(*args, "--run", "-o", first, code=1)
    assert partial["status"] == "partial" and partial["error"] == issue
    assert (partial["calls"], partial["pending_pairs"], partial["scored_pairs"]) == (4, 1, 1)
    assert "private-" not in str(partial)
    original = first.read_bytes()
    replay = run("report", rid, "--judge-in", first)
    assert replay["judge"] == partial
    assert replay["author_results"]["subject"]["judged_pairs"] == 1
    assert replay["author_results"]["subject"]["pending_pairs"] == 1
    call("judge", rid, "-m", "other", "--resume", first, "--run", "-o", second, code=2)
    monkeypatch.setattr(judge_provider, "evaluate", good)
    plan = run(*args, "--resume", first)
    assert plan["planned_calls"] == 1 and plan["reused_calls"] == 3 and plan["calls"] == 0
    resumed = run(*args, "--run", "--resume", first, "--max-calls", 1, "-o", second)
    assert resumed["status"] == "complete" and resumed["calls"] == 1
    assert resumed["reused_calls"] == 3 and resumed["scored_pairs"] == 2
    assert first.read_bytes() == original and len(calls) == 5 and calls[-1] == calls[-2]
    assert run("report", rid, "--judge-in", second)["judge"] == resumed


@pytest.mark.parametrize("uncertain", [True, False])
def test_inconclusive_not_failed(tmp_path, calls, monkeypatch, uncertain):
    rid = experiment(tmp_path)
    out = tmp_path / "private.json"
    good = judge_provider.evaluate

    def biased(model, payload, *, timeout):
        resolved, raw = good(model, payload, timeout=timeout)
        raw["A"][0]["verdict"] = "uncertain" if uncertain else "pass"
        raw["B"][0]["verdict"] = "fail"
        return resolved, raw

    monkeypatch.setattr(judge_provider, "evaluate", biased)
    graded = run("judge", rid, "-m", "subject", "--run", "-o", out)
    assert graded["status"] == "complete" and graded["pending_pairs"] == 1
    assert graded["overlaps"] == ["subject"]
    assert graded["uncertain_pairs" if uncertain else "disagreements"] == 1
    author = run("report", rid, "--judge-in", out)["author_results"]["subject"]
    assert author["pending_pairs"] == 1 and author["scored"]["enabled_rate"] is None
    assert author["reviewed_pairs"] == author["judged_pairs"] == 0


def test_only_manual_cases_sent(tmp_path, calls):
    skill, path = make(tmp_path, count=2, description="Convert CSV to JSON.")
    data = json.loads(path.read_text())
    row = data["evals"][0]
    del row["expectations"]
    row["expect"] = {"answer": "private-exact"}
    path.write_text(json.dumps(data))
    base = tmp_path / "independent.json"
    run("generate", skill, "--seed", 5, "--cases", 24, "-o", base)
    rid = run("audit", skill, "-s", base, "--author-evals", "-m", "positive", "--run")["skills"][0][
        "run_id"
    ]
    before = run("report", rid)
    out = tmp_path / "judge.json"
    run("judge", rid, "-m", "grader", "--run", "-o", out)
    assert len(calls) == 2 and all(p["prompt"].endswith("1") for _, p, _ in calls)
    after = run("report", rid, "--judge-in", out)
    for key in ("decisions", "assessments", "summaries", "metrics"):
        assert after[key] == before[key]
    assert after["author_results"]["positive"]["scored"]["task_wins"] == 2
    assert after["author_results"]["positive"]["judged_pairs"] == 1


def test_exact_only_has_no_paid_work(tmp_path, calls):
    rid = experiment(tmp_path, manual=False)
    call("judge", rid, "-m", "grader", "--run", "-o", tmp_path / "out", code=2)
    assert not calls


def test_reject_stale_or_modified_evidence(tmp_path, calls):
    rid = experiment(tmp_path)
    out = tmp_path / "grades.json"
    run("judge", rid, "-m", "grader", "--run", "-o", out)
    next_id = run("try", tmp_path / "skills/writer", "--author-evals", "-m", "subject", "--run")[
        "skills"
    ][0]["run_id"]
    call("report", next_id, "--judge-in", out, code=2)
    for change in ("digest", "quote", "order", "pair", "truncated", "outcome"):
        data = json.loads(out.read_text())
        if change == "digest":
            data["checksum"] = "0" * 64
        else:
            if change == "quote":
                data["rounds"][0]["verdict"]["A"][0]["evidence"] = "private-invented"
            if change == "order":
                data["rounds"].reverse()
            if change == "pair":
                data["rounds"][0]["pair_id"] = "x"
            if change == "truncated":
                data["rounds"].pop()
            if change == "outcome":
                data["outcomes"][data["rounds"][0]["pair_id"]] = "disagreement"
            del data["checksum"]
            data["checksum"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps(data))
        assert "private-" not in call("report", rid, "--judge-in", bad, code=2)
    trials = tmp_path / "records" / rid / "trials.jsonl"
    trials.write_text(trials.read_text() + "\n")
    call("report", rid, "--judge-in", out, code=2)
    call("judge", rid, "-m", "grader", "--run", "-o", tmp_path / "another", code=2)
    assert len(calls) == 2


def test_stops_immediately_and_can_restart_after_first_refusal(tmp_path, calls, monkeypatch):
    rid = experiment(tmp_path, count=3)
    out = tmp_path / "partial.json"
    args = ["judge", rid, "-m", "grader"]
    good = judge_provider.evaluate

    def refused(model, payload, *, timeout):
        calls.append(payload)
        raise judge_provider.RefusalError("private-refusal")

    monkeypatch.setattr(judge_provider, "evaluate", refused)
    result = run(*args, "--run", "-o", out, code=1)
    assert len(calls) == result["calls"] == 1 and result["pending_pairs"] == 3
    assert result["resolved_model"] is None and "private-refusal" not in out.read_text()
    assert run("report", rid, "--judge-in", out)["judge"] == result
    monkeypatch.setattr(judge_provider, "evaluate", good)
    resumed = run(*args, "--resume", out, "--run", "-o", tmp_path / "final.json")
    assert resumed["scored_pairs"] == 3 and resumed["calls"] == 6


def test_every_input_is_checked_before_first_paid_call(tmp_path, calls):
    skill, path = make(tmp_path, count=3)
    data = json.loads(path.read_text())
    data["evals"][-1]["expectations"] = ["First one", "\u0301"]
    path.write_text(json.dumps(data))
    rid = run("try", skill, "--author-evals", "-m", "subject", "--run")["skills"][0]["run_id"]
    out = tmp_path / "never.json"
    call("judge", rid, "-m", "grader", "--run", "-o", out, code=2)
    assert not calls and not out.exists()


def test_private_rounds_match_blind_sheet_for_repeats(tmp_path, calls):
    skill, _ = make(tmp_path)
    rid = run("try", skill, "--author-evals", "-m", "subject", "--runs", 3, "--run")["skills"][0][
        "run_id"
    ]
    sheet, out = tmp_path / "sheet.json", tmp_path / "judged.json"
    run("report", rid, "--review-out", sheet)
    text = call("judge", rid, "-m", "grader", "--run", "-o", out)
    assert "private-" not in text and "LLM Judge" in text
    saved = json.loads(out.read_text())
    pairs = json.loads(sheet.read_text())["pairs"]
    assert len(pairs) == 3 and len(calls) == 6
    for i, pair in enumerate(pairs):
        ab, ba = saved["rounds"][2 * i : 2 * i + 2]
        assert ab["pair_id"] == ba["pair_id"] == pair["pair_id"]
        assert ab["order"] == "AB" and ba["order"] == "BA"
        assert ab["verdict"]["A"][0]["evidence"] == pair["A"]["answer"]
        assert ba["verdict"]["A"][0]["evidence"] == pair["B"]["answer"]
        assert saved["outcomes"][pair["pair_id"]] == "scored"
    graded = run("report", rid, "--judge-in", out)["author_results"]["subject"]
    assert graded["judged_pairs"] == 3 and graded["scored"]["task_wins"] == 1


def test_checkpoint_survives_process_exit_during_paid_request(tmp_path, calls, monkeypatch):
    rid = experiment(tmp_path, 2)
    out = tmp_path / "checkpoint.json"
    args = ["judge", rid, "-m", "grader"]
    good = judge_provider.evaluate

    def hard_exit(model, payload, *, timeout):
        if len(calls) == 1:
            raise SystemExit(17)
        return good(model, payload, timeout=timeout)

    monkeypatch.setattr(judge_provider, "evaluate", hard_exit)
    call(*args, "--run", "-o", out, code=17)
    assert out.stat().st_mode & 0o777 == 0o600 and out.stat().st_size > 0
    assert run("report", rid, "--judge-in", out)["judge"]["status"] == "partial"
    assert run(*args, "--resume", out)["reused_calls"] == 1
    monkeypatch.setattr(judge_provider, "evaluate", good)
    result = run(*args, "--resume", out, "--run", "-o", tmp_path / "remaining.json")
    assert result["calls"] == 3 and result["scored_pairs"] == 2


def test_never_replace_a_file_substituted_during_grading(tmp_path, calls, monkeypatch):
    rid = experiment(tmp_path)
    out = tmp_path / "result.json"
    other = tmp_path / "someone-else.json"
    other.write_text("unrelated")
    good = judge_provider.evaluate

    def replaced(model, payload, *, timeout):
        other.replace(out)
        return good(model, payload, timeout=timeout)

    monkeypatch.setattr(judge_provider, "evaluate", replaced)
    call("judge", rid, "-m", "grader", "--run", "-o", out, code=2)
    assert len(calls) == 1 and out.read_text() == "unrelated"
