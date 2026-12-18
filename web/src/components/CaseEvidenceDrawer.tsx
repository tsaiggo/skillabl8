import { useEffect, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileCode2,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import { apiFetch } from "../api";
import type {
  CaseEvidenceResponse,
  ExpectSummary,
  Language,
  SuiteOverviewResponse,
  TrialEvidence,
} from "../types";
import { describeModel } from "../modelMeta";

export interface CaseDrawerTarget {
  mode: "case" | "suite";
  runId: string;
  model: string;
  taskId?: string;
}

function ExpectPills({ expect }: { expect: ExpectSummary }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10.5px]">
      {expect.evaluators.map((ev) => (
        <span
          key={ev}
          className="rounded border border-border bg-elevated px-1.5 py-0.5 text-ink-muted"
        >
          grader:{ev}
        </span>
      ))}
      {expect.answer && (
        <span className="rounded border border-good/25 bg-good-soft px-1.5 py-0.5 text-good">
          answer == &quot;{expect.answer}&quot;
        </span>
      )}
      {expect.contains?.map((tok, i) => (
        <span
          key={i}
          className="rounded border border-good/25 bg-good-soft px-1.5 py-0.5 text-good"
        >
          contains: &quot;{tok}&quot;
        </span>
      ))}
      {expect.command && (
        <span className="rounded border border-retire/25 bg-retire-soft px-1.5 py-0.5 text-retire">
          cmd: {expect.command}
        </span>
      )}
      {expect.files?.map((f) => (
        <span
          key={f}
          className="rounded border border-border bg-canvas px-1.5 py-0.5 text-ink-muted"
        >
          file: {f}
        </span>
      ))}
    </div>
  );
}

function TrialCard({
  arm,
  trial,
  lang,
}: {
  arm: "baseline" | "enabled";
  trial: TrialEvidence | null;
  lang: Language;
}) {
  const passed = trial?.passed;
  const frameTone =
    passed === true
      ? "border-good/50 ring-1 ring-good/15"
      : passed === false
        ? "border-bad/45 ring-1 ring-bad/15"
        : "border-border";
  const headerTone =
    passed === true
      ? "bg-good-soft/75 text-good"
      : passed === false
        ? "bg-bad-soft/80 text-bad"
        : "bg-elevated/80 text-ink-muted";

  const tokens =
    trial && trial.input_tokens != null && trial.output_tokens != null
      ? trial.input_tokens + trial.output_tokens
      : null;

  return (
    <div className={`flex flex-col overflow-hidden rounded-xl border bg-surface ${frameTone}`}>
      <div
        className={`flex items-center justify-between gap-2 border-b border-border/60 px-3.5 py-2 font-mono text-[10.5px] font-bold tracking-wider uppercase ${headerTone}`}
      >
        <span>
          {arm === "baseline" ? "BASELINE · NO SKILL" : "SKILL ENABLED"}
        </span>
        <span className="inline-flex items-center gap-1">
          {passed === true ? (
            <>
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>PASS</span>
            </>
          ) : passed === false ? (
            <>
              <XCircle className="h-3.5 w-3.5" />
              <span>FAIL</span>
            </>
          ) : (
            <span>UNGRADED</span>
          )}
        </span>
      </div>

      <div className="flex flex-1 flex-col justify-between gap-3 p-3.5">
        {!trial ? (
          <div className="py-8 text-center font-mono text-xs text-ink-subtle">
            {lang === "zh" ? "无记录" : "No trial recorded"}
          </div>
        ) : trial.error ? (
          <div className="rounded-lg border border-bad/30 bg-bad-soft px-3 py-2 font-mono text-xs text-bad">
            {trial.error}
          </div>
        ) : (
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-canvas p-3 font-mono text-[11.5px] leading-relaxed text-ink">
            {trial.answer ?? "(empty response)"}
          </pre>
        )}

        {trial && (
          <div className="space-y-2">
            {/* Assertion checks */}
            {Object.keys(trial.checks).length > 0 && (
              <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
                {Object.entries(trial.checks).map(([name, ok]) => (
                  <span
                    key={name}
                    className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 ${
                      ok
                        ? "border-good/30 bg-good-soft text-good"
                        : "border-bad/30 bg-bad-soft text-bad"
                    }`}
                  >
                    {ok ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                    <span>{name}</span>
                  </span>
                ))}
              </div>
            )}

            {/* Telemetry & Skill Read footer */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/70 pt-2 font-mono text-[10px] text-ink-subtle">
              <div className="flex items-center gap-2.5">
                {tokens != null && <span>{tokens} tok</span>}
                {trial.elapsed_ms != null && <span>{trial.elapsed_ms} ms</span>}
                {trial.sandbox && (
                  <span>
                    sandbox:{trial.sandbox.backend} (exit {trial.sandbox.exit_code ?? "?"})
                  </span>
                )}
              </div>
              {arm === "enabled" && (
                <span
                  className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 ${
                    trial.skill_read === "verified"
                      ? "bg-good-soft text-good"
                      : "bg-elevated text-ink-subtle"
                  }`}
                >
                  <ShieldCheck className="h-3 w-3" />
                  <span>
                    read: {trial.skill_read}
                    {trial.skill_read_evidence ? ` (${trial.skill_read_evidence})` : ""}
                  </span>
                </span>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export function CaseEvidenceDrawer({
  target,
  live,
  lang,
  onClose,
  onSelectTarget,
  onRequestUnlock,
}: {
  target: CaseDrawerTarget | null;
  live: boolean;
  lang: Language;
  onClose: () => void;
  onSelectTarget: (next: CaseDrawerTarget) => void;
  onRequestUnlock: () => void;
}) {
  const [caseData, setCaseData] = useState<CaseEvidenceResponse | null>(null);
  const [suiteData, setSuiteData] = useState<SuiteOverviewResponse | null>(null);
  const [repeatIdx, setRepeatIdx] = useState(0);
  const [loading, setLoading] = useState(false);
  const [lockedErr, setLockedErr] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [target, onClose]);

  useEffect(() => {
    if (!target) return;
    setRepeatIdx(0);
    setError("");
    setLockedErr("");

    if (!live) {
      setCaseData(null);
      setSuiteData(null);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);

    const fetchSuite =
      suiteData && suiteData.run_id === target.runId
        ? Promise.resolve({ ok: true as const, data: suiteData, status: 200 })
        : apiFetch<SuiteOverviewResponse>(`/api/suite?run_id=${encodeURIComponent(target.runId)}`);

    const fetchCase =
      target.mode === "case" && target.taskId
        ? apiFetch<CaseEvidenceResponse>(
            `/api/case?run_id=${encodeURIComponent(target.runId)}&model=${encodeURIComponent(
              target.model,
            )}&task_id=${encodeURIComponent(target.taskId)}`,
          )
        : Promise.resolve(null);

    void Promise.all([fetchSuite, fetchCase]).then(([sRes, cRes]) => {
      if (cancelled) return;
      setLoading(false);
      if (sRes.ok) {
        setSuiteData(sRes.data);
      } else if (sRes.status === 403) {
        setLockedErr(sRes.error || "Unlock operator mode to inspect this eval suite.");
        setSuiteData(null);
      } else {
        setError(sRes.error || "Could not load eval suite.");
      }

      if (cRes) {
        if (cRes.ok) {
          setCaseData(cRes.data);
        } else if (cRes.status === 403) {
          setLockedErr(cRes.error || "Unlock operator mode to inspect this task transcript.");
          setCaseData(null);
        } else {
          setError(cRes.error || "Could not load task evidence.");
        }
      } else {
        setCaseData(null);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [target, live]);

  if (!target) return null;

  const modelMeta = describeModel(target.model);
  const taskIds = suiteData?.tasks.map((tk) => tk.task_id) ?? [];
  const currentTaskPos = target.taskId ? taskIds.indexOf(target.taskId) : -1;
  const activePair = caseData?.pairs[repeatIdx] ?? caseData?.pairs[0] ?? null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-3 backdrop-blur-[2px] sm:p-5"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Modal Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-canvas/70 px-5 py-3.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-widest text-ink-subtle">
              <span>{target.mode === "suite" ? "EVAL SUITE DATASET" : "CASE EVIDENCE DIFF"}</span>
              <span>·</span>
              <span>#{target.runId.slice(0, 8)}</span>
              {caseData?.kind && (
                <span
                  className={`rounded border px-1.5 py-0.5 text-[9.5px] font-semibold ${
                    caseData.kind === "control"
                      ? "border-retire/30 bg-retire-soft text-retire"
                      : "border-border bg-surface text-ink-muted"
                  }`}
                >
                  {caseData.kind}
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-baseline gap-2.5">
              <h2 className="font-display text-xl font-normal tracking-tight text-ink">
                {target.mode === "suite"
                  ? `${suiteData?.skill ?? "Eval Suite"}`
                  : target.taskId}
              </h2>
              <span className="font-mono text-xs text-ink-muted">
                {target.model}{" "}
                <span className="text-ink-subtle">({modelMeta.badge})</span>
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {/* Switch between Case Diff and full Eval Suite */}
            <div className="inline-flex rounded-lg border border-border bg-surface p-0.5 font-mono text-[10.5px]">
              <button
                type="button"
                onClick={() =>
                  onSelectTarget({
                    ...target,
                    mode: "suite",
                  })
                }
                className={`rounded-md px-2.5 py-1 font-medium ${
                  target.mode === "suite"
                    ? "bg-ink text-surface"
                    : "text-ink-muted hover:text-ink"
                }`}
              >
                {lang === "zh" ? "全部题目" : "All Tasks"}
                {suiteData ? ` (${suiteData.tasks.length})` : ""}
              </button>
              <button
                type="button"
                disabled={!target.taskId && taskIds.length === 0}
                onClick={() =>
                  onSelectTarget({
                    ...target,
                    mode: "case",
                    taskId: target.taskId || taskIds[0],
                  })
                }
                className={`rounded-md px-2.5 py-1 font-medium disabled:opacity-40 ${
                  target.mode === "case"
                    ? "bg-ink text-surface"
                    : "text-ink-muted hover:text-ink"
                }`}
              >
                {lang === "zh" ? "单题对比" : "Case Diff"}
              </button>
            </div>

            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-border bg-surface p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Scrollable Content Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {!live ? (
            <div className="rounded-xl border border-border bg-canvas p-8 text-center">
              <Lock className="mx-auto h-6 w-6 text-ink-subtle" />
              <p className="mt-2.5 text-xs font-medium text-ink">
                {lang === "zh"
                  ? "静态导出页默认不包含原始 Prompt 与输出原文以保护隐私。"
                  : "Static exports omit raw prompts and model transcripts by design."}
              </p>
              <p className="mt-1 text-xs text-ink-muted">
                {lang === "zh"
                  ? "请在本机运行 skillabl8 ui 查看完整的单题 Baseline vs Skill 对比与测试集详情。"
                  : "Run skillabl8 ui locally to inspect full prompts, grader assertions, and Baseline vs Skill transcripts."}
              </p>
            </div>
          ) : loading ? (
            <div className="flex items-center justify-center gap-2 py-16 font-mono text-xs text-ink-muted">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{lang === "zh" ? "正在读取证据链…" : "Loading verified evidence…"}</span>
            </div>
          ) : lockedErr ? (
            <div className="rounded-xl border border-warn/35 bg-warn-wash p-8 text-center">
              <Lock className="mx-auto h-6 w-6 text-warn" />
              <p className="mt-2.5 text-sm font-semibold text-ink">
                {lang === "zh"
                  ? "该实验为本机私有运行，局域网只读模式已隐藏原文"
                  : "Private run transcript is locked in LAN Read-Only mode"}
              </p>
              <p className="mx-auto mt-1 max-w-md text-xs text-ink-muted">{lockedErr}</p>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onRequestUnlock();
                }}
                className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 font-mono text-xs font-semibold text-surface hover:opacity-90"
              >
                <KeyRound className="h-3.5 w-3.5" />
                <span>{lang === "zh" ? "解锁操作权限查看原文" : "Unlock Operator Mode"}</span>
              </button>
            </div>
          ) : error ? (
            <div className="rounded-xl border border-bad/30 bg-bad-soft px-4 py-3 text-xs text-bad">
              {error}
            </div>
          ) : target.mode === "suite" && suiteData ? (
            /* FULL EVAL SUITE DATASET BROWSER */
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-canvas px-4 py-3 font-mono text-xs">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
                    <FileCode2 className="h-3.5 w-3.5 text-ink-muted" />
                    <span>
                      {suiteData.suite_targets} targets
                      {suiteData.suite_controls > 0
                        ? ` + ${suiteData.suite_controls} controls`
                        : ""}
                    </span>
                  </span>
                  <span className="text-ink-subtle">·</span>
                  <span className="text-ink-muted">{suiteData.runs}× paired repeats</span>
                  <span className="text-ink-subtle">·</span>
                  <span className="text-ink-muted">
                    source: {suiteData.benchmark_id ? `pack:${suiteData.benchmark_id}` : suiteData.suite_source}
                  </span>
                </div>
                <span className="text-[11px] text-ink-subtle">
                  sha256:{suiteData.suite_sha256}
                </span>
              </div>

              <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
                {suiteData.tasks.map((tk) => {
                  const mStat = tk.per_model[target.model];
                  return (
                    <button
                      key={tk.task_id}
                      type="button"
                      onClick={() =>
                        onSelectTarget({
                          mode: "case",
                          runId: suiteData.run_id,
                          model: target.model,
                          taskId: tk.task_id,
                        })
                      }
                      className="group flex w-full flex-col gap-2 px-4 py-3.5 text-left transition-colors hover:bg-canvas"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 font-mono text-xs">
                          <span className="font-semibold text-ink">{tk.task_id}</span>
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[9.5px] uppercase ${
                              tk.kind === "control"
                                ? "border-retire/30 bg-retire-soft text-retire"
                                : "border-border bg-elevated text-ink-subtle"
                            }`}
                          >
                            {tk.kind}
                          </span>
                        </div>
                        <div className="flex items-center gap-3 font-mono text-[11px]">
                          {suiteData.models.map((m) => {
                            const st = tk.per_model[m];
                            if (!st) return null;
                            const lifted = st.enabled_passes > st.baseline_passes;
                            const regressed = st.enabled_passes < st.baseline_passes;
                            return (
                              <span
                                key={m}
                                className={`rounded border px-2 py-0.5 text-[10px] ${
                                  m === target.model
                                    ? "border-ink bg-elevated font-semibold text-ink"
                                    : "border-border bg-surface text-ink-muted"
                                }`}
                              >
                                {m}:{" "}
                                <strong
                                  className={
                                    lifted ? "text-good" : regressed ? "text-bad" : "text-ink"
                                  }
                                >
                                  {st.baseline_passes}→{st.enabled_passes}/{st.complete_pairs}
                                </strong>
                              </span>
                            );
                          })}
                          {mStat && (
                            <ChevronRight className="h-3.5 w-3.5 text-ink-subtle transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
                          )}
                        </div>
                      </div>
                      <p className="text-xs leading-relaxed text-ink-muted">{tk.prompt}</p>
                      <ExpectPills expect={tk.expect} />
                    </button>
                  );
                })}
              </div>
            </div>
          ) : caseData ? (
            /* SINGLE CASE SIDE-BY-SIDE DIFF VIEW */
            <div className="space-y-4">
              {/* Task Prompt + Grader Criteria */}
              <div className="space-y-2.5 rounded-xl border border-border bg-canvas p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-subtle">
                    TASK PROMPT & GRADER
                  </span>
                  {caseData.pairs.length > 1 && (
                    <div className="inline-flex items-center gap-1 rounded-md border border-border bg-surface p-0.5 font-mono text-[10px]">
                      {caseData.pairs.map((p, idx) => (
                        <button
                          key={p.repeat}
                          type="button"
                          onClick={() => setRepeatIdx(idx)}
                          className={`rounded px-2 py-0.5 ${
                            repeatIdx === idx
                              ? "bg-ink font-semibold text-surface"
                              : "text-ink-muted hover:text-ink"
                          }`}
                        >
                          Repeat #{p.repeat}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                <p className="text-[13px] leading-relaxed text-ink">{caseData.prompt}</p>
                <ExpectPills expect={caseData.expect} />
                {caseData.expect.criteria.length > 0 && (
                  <ol className="list-decimal space-y-0.5 pl-4 text-xs text-ink-muted">
                    {caseData.expect.criteria.map((c, idx) => (
                      <li key={idx}>{c}</li>
                    ))}
                  </ol>
                )}
              </div>

              {/* Side-by-Side Gallery Comparison: Baseline vs Skill Enabled */}
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <TrialCard arm="baseline" trial={activePair?.baseline ?? null} lang={lang} />
                <TrialCard arm="enabled" trial={activePair?.enabled ?? null} lang={lang} />
              </div>

              {/* Prev / Next Task Stepper */}
              {taskIds.length > 1 && currentTaskPos >= 0 && (
                <div className="flex items-center justify-between border-t border-border pt-3 font-mono text-xs">
                  <button
                    type="button"
                    disabled={currentTaskPos <= 0}
                    onClick={() =>
                      onSelectTarget({
                        ...target,
                        taskId: taskIds[currentTaskPos - 1],
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-3 py-1.5 text-ink-muted hover:border-border-strong hover:text-ink disabled:opacity-35"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    <span>{lang === "zh" ? "上一题" : "Prev Task"}</span>
                  </button>
                  <span className="text-[11px] text-ink-subtle">
                    {currentTaskPos + 1} / {taskIds.length}
                  </span>
                  <button
                    type="button"
                    disabled={currentTaskPos >= taskIds.length - 1}
                    onClick={() =>
                      onSelectTarget({
                        ...target,
                        taskId: taskIds[currentTaskPos + 1],
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-3 py-1.5 text-ink-muted hover:border-border-strong hover:text-ink disabled:opacity-35"
                  >
                    <span>{lang === "zh" ? "下一题" : "Next Task"}</span>
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
