import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Eye,
  Loader2,
  Scale,
  X,
  ZoomIn,
} from "lucide-react";
import { apiFetch } from "../api";
import type {
  ActiveJudgeJob,
  BlindPairsResponse,
  JudgePreview,
  Language,
  PublicRun,
  WorkbenchConfig,
  WorkbenchSnapshot,
} from "../types";
import { t } from "../i18n";

export function ReviewJudgeView({
  runs,
  lang,
  config,
  initialRunId,
  initialMode,
  onSnapshotUpdated,
}: {
  runs: PublicRun[];
  lang: Language;
  config: WorkbenchConfig;
  initialRunId: string | null;
  initialMode: "human" | "judge";
  onSnapshotUpdated: (snapshot: WorkbenchSnapshot) => void;
}) {
  const eligible = useMemo(
    () => runs.filter((r) => r.status === "complete" && r.has_manual_tasks),
    [runs],
  );
  const [subMode, setSubMode] = useState<"human" | "judge">(initialMode);
  const [runId, setRunId] = useState<string>(initialRunId || eligible[0]?.id || "");

  const [pairsData, setPairsData] = useState<BlindPairsResponse | null>(null);
  const [marks, setMarks] = useState<Record<string, { A: boolean | null; B: boolean | null }>>({});
  const [activeIndex, setActiveIndex] = useState(0);
  const [reviewMsg, setReviewMsg] = useState("");
  const [reviewErr, setReviewErr] = useState("");
  const [zoomSrc, setZoomSrc] = useState<string | null>(null);

  const [judgeModel, setJudgeModel] = useState(config.default_judge_model || "gpt-5.4");
  const [judgeProvider, setJudgeProvider] = useState(config.default_provider);
  const [judgeBaseUrl, setJudgeBaseUrl] = useState(config.default_base_url);
  const [judgePreview, setJudgePreview] = useState<JudgePreview | null>(null);
  const [judgeConfirm, setJudgeConfirm] = useState(false);
  const [judgeErr, setJudgeErr] = useState("");
  const [judgeJob, setJudgeJob] = useState<ActiveJudgeJob | null>(null);
  const judgePoll = useRef<number | null>(null);

  useEffect(() => {
    if (initialRunId) setRunId(initialRunId);
    setSubMode(initialMode);
  }, [initialRunId, initialMode]);

  useEffect(() => {
    if (!judgeJob || judgeJob.state !== "running") return;
    judgePoll.current = window.setTimeout(async () => {
      const res = await apiFetch<ActiveJudgeJob>("/api/judge/active");
      if (!res.ok) return;
      setJudgeJob(res.data);
      if (res.data.state === "complete") {
        const snapRes = await apiFetch<WorkbenchSnapshot>("/api/snapshot");
        if (snapRes.ok) onSnapshotUpdated(snapRes.data);
      }
    }, 800);
    return () => {
      if (judgePoll.current) window.clearTimeout(judgePoll.current);
    };
  }, [judgeJob, onSnapshotUpdated]);

  useEffect(() => {
    if (subMode !== "human" || !pairsData || pairsData.pairs.length === 0) return;
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const pair = pairsData.pairs[activeIndex];
      if (!pair) return;
      const k = e.key.toLowerCase();
      if (k === "a" || k === "s") {
        setMarks((prev) => ({
          ...prev,
          [pair.pair_id]: { A: k === "a", B: prev[pair.pair_id]?.B ?? null },
        }));
      } else if (k === "k" || k === "l") {
        setMarks((prev) => ({
          ...prev,
          [pair.pair_id]: { A: prev[pair.pair_id]?.A ?? null, B: k === "k" },
        }));
      } else if (k === "n") {
        setActiveIndex((i) => Math.min(pairsData.pairs.length - 1, i + 1));
      } else if (k === "p") {
        setActiveIndex((i) => Math.max(0, i - 1));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [subMode, pairsData, activeIndex]);

  async function loadPairs() {
    if (!runId) return;
    setReviewErr("");
    setReviewMsg(lang === "zh" ? "正在加载盲评题对…" : "Loading blinded pairs…");
    const res = await apiFetch<BlindPairsResponse>(
      `/api/review/pairs?run_id=${encodeURIComponent(runId)}`,
    );
    if (!res.ok) {
      setReviewMsg("");
      setReviewErr(res.error || "Could not load pairs.");
      return;
    }
    setPairsData(res.data);
    const init: Record<string, { A: boolean | null; B: boolean | null }> = {};
    for (const p of res.data.pairs) init[p.pair_id] = { A: p.A.passed, B: p.B.passed };
    setMarks(init);
    setActiveIndex(0);
    setReviewMsg("");
  }

  async function saveHumanGrades() {
    if (!pairsData) return;
    setReviewErr("");
    const res = await apiFetch<{ saved: boolean; snapshot: WorkbenchSnapshot }>(
      "/api/review/apply",
      { method: "POST", body: { run_id: pairsData.run_id, marks } },
    );
    if (!res.ok) {
      setReviewErr(res.error || "Failed to save grades.");
      return;
    }
    onSnapshotUpdated(res.data.snapshot);
    setReviewMsg(
      lang === "zh"
        ? "已保存人工盲评并实时更新决策矩阵。"
        : "Saved blind review grades and recomputed the matrix.",
    );
  }

  async function previewJudgePlan() {
    if (!runId || !judgeModel.trim()) return;
    setJudgeErr("");
    setJudgeConfirm(false);
    const res = await apiFetch<JudgePreview>("/api/judge/preview", {
      method: "POST",
      body: { run_id: runId, model: judgeModel.trim() },
    });
    if (!res.ok) {
      setJudgePreview(null);
      setJudgeErr(res.error || "Could not preview judge plan.");
      return;
    }
    setJudgePreview(res.data);
  }

  async function startJudge() {
    if (!judgePreview || !judgeConfirm) return;
    setJudgeErr("");
    const res = await apiFetch<ActiveJudgeJob>("/api/judge/start", {
      method: "POST",
      body: {
        run_id: runId,
        model: judgeModel.trim(),
        provider: judgeProvider,
        base_url: judgeBaseUrl,
        retries: config.default_retries ?? 2,
        confirm: true,
        calls_needed: judgePreview.calls_needed,
      },
    });
    if (!res.ok) {
      setJudgeErr(res.error || "Could not start LLM Judge.");
      return;
    }
    setJudgeJob(res.data);
  }

  const gradedCount = pairsData
    ? pairsData.pairs.filter(
        (p) => typeof marks[p.pair_id]?.A === "boolean" && typeof marks[p.pair_id]?.B === "boolean",
      ).length
    : 0;

  if (!eligible.length) {
    return (
      <div className="rounded-xl border border-dashed border-border-strong bg-canvas p-10 text-center text-xs text-ink-muted">
        {lang === "zh"
          ? "当前没有需要盲评或 LLM Judge 的开放题运行。确定性题包已由机器自动判分。"
          : "No completed runs with open-ended tasks yet. Exact-answer suites are graded automatically."}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Run Selector & Mode Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-canvas px-4 py-3">
        <label className="flex flex-1 flex-wrap items-center gap-2 text-xs text-ink-muted">
          <span className="font-mono text-[10.5px] uppercase tracking-wider">RUN</span>
          <select
            value={runId}
            onChange={(e) => {
              setRunId(e.target.value);
              setPairsData(null);
              setJudgePreview(null);
            }}
            className="min-w-[260px] flex-1 rounded-lg border border-border bg-surface px-3 py-1.5 font-mono text-xs text-ink"
          >
            {eligible.map((r) => (
              <option key={r.id} value={r.id}>
                {r.skill} · {r.id.slice(0, 12)} · {r.models.join(", ")}
                {r.has_saved_review ? " (reviewed)" : r.has_saved_judge ? " (judged)" : ""}
              </option>
            ))}
          </select>
        </label>

        <div className="inline-flex rounded-lg border border-border bg-surface p-0.5">
          <button
            type="button"
            onClick={() => setSubMode("human")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-mono text-[11px] font-medium ${
              subMode === "human"
                ? "bg-ink text-surface"
                : "text-ink-muted hover:text-ink"
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            {t(lang, "tabHumanBlind")}
          </button>
          <button
            type="button"
            onClick={() => setSubMode("judge")}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-mono text-[11px] font-medium ${
              subMode === "judge"
                ? "bg-ink text-surface"
                : "text-ink-muted hover:text-ink"
            }`}
          >
            <Scale className="h-3.5 w-3.5" />
            {t(lang, "tabLlmJudge")}
          </button>
        </div>
      </div>

      {subMode === "human" ? (
        <div className="space-y-5">
          {!pairsData && (
            <div className="rounded-2xl border border-border bg-canvas p-8 text-center">
              <p className="text-xs text-ink-muted">
                {lang === "zh"
                  ? "模型名称与 Baseline / Enabled 身份已随机打乱隐藏，支持键盘快捷键快速 Blind Review。"
                  : "Model names and skill arms are hidden and shuffled for unbiased A/B blind grading."}
              </p>
              <button
                type="button"
                onClick={loadPairs}
                className="mt-4 rounded-full bg-good px-5 py-2 font-mono text-xs font-semibold text-white hover:opacity-90"
              >
                {t(lang, "loadPairs")}
              </button>
            </div>
          )}

          {reviewErr && (
            <div className="rounded-xl border border-bad/30 bg-bad-soft px-4 py-2.5 text-xs text-bad">
              {reviewErr}
            </div>
          )}
          {reviewMsg && (
            <div className="rounded-xl border border-good/25 bg-good-soft px-4 py-2.5 text-xs text-good">
              {reviewMsg}
            </div>
          )}

          {/* Compare AI Gallery Blind Review Studio (27201086 inspired!) */}
          {pairsData && pairsData.pairs[activeIndex] && (
            <div className="rounded-2xl border border-border bg-canvas p-6">
              {/* Centered Numbered Progress Stepper (✓ - ② - 3 - 4) */}
              <div className="mb-6 flex items-center justify-center gap-2">
                {pairsData.pairs.map((p, idx) => {
                  const done =
                    typeof marks[p.pair_id]?.A === "boolean" &&
                    typeof marks[p.pair_id]?.B === "boolean";
                  const current = idx === activeIndex;
                  return (
                    <div key={p.pair_id} className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setActiveIndex(idx)}
                        className={`flex h-7 w-7 items-center justify-center rounded-full font-mono text-xs font-semibold transition-all ${
                          current
                            ? "bg-good text-white shadow-sm"
                            : done
                              ? "border border-good/35 bg-good-soft text-good"
                              : "border border-border bg-surface text-ink-subtle hover:border-border-strong"
                        }`}
                      >
                        {done && !current ? <Check className="h-3.5 w-3.5" /> : idx + 1}
                      </button>
                      {idx < pairsData.pairs.length - 1 && (
                        <span className="h-[1px] w-4 bg-border-strong" />
                      )}
                    </div>
                  );
                })}
              </div>

              {(() => {
                const pair = pairsData.pairs[activeIndex];
                const pairMarks = marks[pair.pair_id] || { A: null, B: null };
                const shots = pairsData.renders?.[pair.pair_id];
                return (
                  <div className="space-y-5">
                    <div className="mx-auto max-w-3xl rounded-xl border border-border bg-surface px-4 py-3">
                      <p className="text-xs leading-relaxed text-ink">{pair.prompt}</p>
                      {pair.criteria.length > 0 && (
                        <ol className="mt-2 list-decimal space-y-0.5 pl-4 text-[11.5px] text-ink-muted">
                          {pair.criteria.map((c, idx) => (
                            <li key={idx}>{c}</li>
                          ))}
                        </ol>
                      )}
                    </div>

                    {/* Side-by-Side Gallery Candidate Frames */}
                    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                      {(["A", "B"] as const).map((side) => {
                        const sideShot = shots?.[side];
                        const val = pairMarks[side];
                        const frameRing =
                          val === true
                            ? "border-good ring-2 ring-good/20"
                            : val === false
                              ? "border-bad ring-2 ring-bad/15"
                              : "border-border";
                        return (
                          <div
                            key={side}
                            className={`relative flex flex-col rounded-2xl border bg-surface p-4 transition-all ${frameRing}`}
                          >
                            {sideShot && sideShot.captures.length > 0 ? (
                              <div className="space-y-3">
                                {sideShot.captures.map((cap, ci) => (
                                  <div key={ci} className="space-y-1">
                                    <div className="flex items-center justify-between font-mono text-[10px] text-ink-subtle">
                                      <span>
                                        {cap.metrics.width}×{cap.metrics.height}
                                      </span>
                                      <span
                                        className={
                                          cap.metrics.horizontal_overflow > 0
                                            ? "text-bad"
                                            : "text-good"
                                        }
                                      >
                                        overflow {cap.metrics.horizontal_overflow}px
                                      </span>
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => setZoomSrc(cap.data_url)}
                                      className="group relative block w-full overflow-hidden rounded-xl border border-border"
                                    >
                                      <img
                                        src={cap.data_url}
                                        alt={`Candidate ${side}`}
                                        className="w-full"
                                      />
                                      <span className="absolute top-2 right-2 rounded-md bg-black/60 p-1 text-white opacity-0 transition-opacity group-hover:opacity-100">
                                        <ZoomIn className="h-3.5 w-3.5" />
                                      </span>
                                    </button>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <pre className="max-h-80 flex-1 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-border bg-canvas p-3.5 font-mono text-xs leading-relaxed text-ink">
                                {pair[side].answer}
                              </pre>
                            )}

                            {/* Compare AI bottom corner pill + Pass/Fail buttons */}
                            <div className="mt-3.5 flex items-center justify-between gap-2">
                              <span
                                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-medium ${
                                  val === true
                                    ? "border-good/30 bg-good-soft text-good"
                                    : val === false
                                      ? "border-bad/30 bg-bad-soft text-bad"
                                      : "border-border bg-canvas text-ink-muted"
                                }`}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${
                                    val === true
                                      ? "bg-good"
                                      : val === false
                                        ? "bg-bad"
                                        : "bg-ink-subtle"
                                  }`}
                                />
                                {side === "A" ? t(lang, "candidateA") : t(lang, "candidateB")}
                              </span>

                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    setMarks((prev) => ({
                                      ...prev,
                                      [pair.pair_id]: {
                                        ...prev[pair.pair_id],
                                        [side]: true,
                                      },
                                    }))
                                  }
                                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                                    val === true
                                      ? "border-good bg-good text-white"
                                      : "border-border bg-surface text-ink-muted hover:border-border-strong hover:text-ink"
                                  }`}
                                >
                                  <Check className="h-3 w-3" />
                                  <span>{t(lang, "passBtn")}</span>
                                  <kbd className="rounded bg-black/10 px-1 font-mono text-[9.5px]">
                                    {side === "A" ? "A" : "K"}
                                  </kbd>
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setMarks((prev) => ({
                                      ...prev,
                                      [pair.pair_id]: {
                                        ...prev[pair.pair_id],
                                        [side]: false,
                                      },
                                    }))
                                  }
                                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                                    val === false
                                      ? "border-bad bg-bad text-white"
                                      : "border-border bg-surface text-ink-muted hover:border-border-strong hover:text-ink"
                                  }`}
                                >
                                  <X className="h-3 w-3" />
                                  <span>{t(lang, "failBtn")}</span>
                                  <kbd className="rounded bg-black/10 px-1 font-mono text-[9.5px]">
                                    {side === "A" ? "S" : "L"}
                                  </kbd>
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {/* Centered Compare AI Floating Action Pill Bar */}
                    <div className="flex flex-col items-center gap-2 pt-2">
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <button
                          type="button"
                          onClick={() => setActiveIndex((i) => Math.max(0, i - 1))}
                          disabled={activeIndex === 0}
                          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3.5 py-1.5 text-xs font-medium text-ink-muted hover:text-ink disabled:opacity-40"
                        >
                          <span>{lang === "zh" ? "上一题" : "Prev"}</span>
                          <kbd className="rounded border border-border px-1 font-mono text-[10px]">
                            P
                          </kbd>
                        </button>

                        <button
                          type="button"
                          onClick={saveHumanGrades}
                          disabled={gradedCount < pairsData.pairs.length}
                          className="inline-flex items-center gap-2 rounded-full bg-good px-5 py-2 text-xs font-semibold text-white shadow-sm hover:opacity-90 disabled:opacity-40"
                        >
                          <span>
                            {t(lang, "saveGrades")} ({gradedCount}/{pairsData.pairs.length})
                          </span>
                        </button>

                        <button
                          type="button"
                          onClick={() =>
                            setActiveIndex((i) => Math.min(pairsData.pairs.length - 1, i + 1))
                          }
                          disabled={activeIndex >= pairsData.pairs.length - 1}
                          className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3.5 py-1.5 text-xs font-medium text-ink-muted hover:text-ink disabled:opacity-40"
                        >
                          <span>{lang === "zh" ? "下一题" : "Next"}</span>
                          <kbd className="rounded border border-border px-1 font-mono text-[10px]">
                            N
                          </kbd>
                        </button>
                      </div>
                      <p className="font-mono text-[10.5px] text-ink-subtle">
                        {lang === "zh"
                          ? "快捷键：A/S 评候选 A · K/L 评候选 B · P/N 切换题对"
                          : "Hotkeys: A/S for Candidate A · K/L for Candidate B · P/N prev/next"}
                      </p>
                    </div>
                  </div>
                );
              })()}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4 rounded-2xl border border-border bg-canvas p-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              <span>{t(lang, "judgeModelLabel")}</span>
              <input
                type="text"
                value={judgeModel}
                onChange={(e) => {
                  setJudgeModel(e.target.value);
                  setJudgePreview(null);
                }}
                placeholder="gpt-5.4 or anthropic:claude-sonnet-4-5"
                className="rounded-lg border border-border bg-surface px-3 py-2 font-mono text-xs text-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              <span>{t(lang, "providerLabel")}</span>
              <select
                value={judgeProvider}
                onChange={(e) =>
                  setJudgeProvider(e.target.value as WorkbenchConfig["default_provider"])
                }
                className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-ink"
              >
                <option value="">{t(lang, "providerAuto")}</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="gemini">Gemini</option>
                <option value="openai-compat">OpenAI-Compatible</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              <span>{t(lang, "baseUrlLabel")}</span>
              <input
                type="text"
                value={judgeBaseUrl}
                onChange={(e) => setJudgeBaseUrl(e.target.value)}
                placeholder="https://api.example.com/v1"
                className="rounded-lg border border-border bg-surface px-3 py-2 font-mono text-xs text-ink"
              />
            </label>
          </div>

          <div>
            <button
              type="button"
              onClick={previewJudgePlan}
              className="rounded-lg border border-border bg-surface px-4 py-2 font-mono text-xs font-semibold text-ink hover:border-border-strong"
            >
              {t(lang, "judgePreviewBtn")}
            </button>
          </div>

          {judgeErr && (
            <div className="rounded-xl border border-bad/30 bg-bad-soft px-4 py-2.5 text-xs text-bad">
              {judgeErr}
            </div>
          )}

          {judgePreview && (
            <div className="space-y-3 rounded-xl border border-border bg-surface p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div className="font-mono text-base font-bold text-ink">
                  {judgePreview.calls_needed} {lang === "zh" ? "次 Judge 请求" : "judge requests"}
                </div>
                <span className="font-mono text-xs text-ink-muted">
                  {judgePreview.pairs} pairs × 2 order-swapped rounds
                  {judgePreview.visual_pairs > 0 ? ` (${judgePreview.visual_pairs} visual)` : ""}
                </span>
              </div>
              {(judgePreview.overlaps.length > 0 || judgePreview.generator_overlap) && (
                <div className="flex items-start gap-2 rounded-lg border border-warn/30 bg-warn-soft px-3 py-2 text-xs text-warn">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{t(lang, "judgeOverlapWarn")}</span>
                </div>
              )}
              <label className="flex items-start gap-2 text-xs text-ink">
                <input
                  type="checkbox"
                  checked={judgeConfirm}
                  onChange={(e) => setJudgeConfirm(e.target.checked)}
                  className="mt-0.5 accent-good"
                />
                <span>{t(lang, "judgeConfirm")}</span>
              </label>
              <button
                type="button"
                disabled={!judgeConfirm || judgeJob?.state === "running"}
                onClick={startJudge}
                className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 font-mono text-xs font-semibold text-surface hover:opacity-90 disabled:opacity-40"
              >
                <Scale className="h-3.5 w-3.5" />
                {t(lang, "judgeStartBtn")}
              </button>
            </div>
          )}

          {judgeJob && judgeJob.state !== "idle" && (
            <div className="space-y-2 rounded-xl border border-border bg-surface p-4 text-xs">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
                  {judgeJob.state === "running" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-good" />
                  ) : judgeJob.state === "complete" ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-good" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5 text-bad" />
                  )}
                  {judgeJob.model} · {judgeJob.state}
                </span>
                <span className="font-mono text-ink-muted">
                  {judgeJob.completed}/{judgeJob.total}
                </span>
              </div>
              {judgeJob.error && <p className="text-bad">{judgeJob.error}</p>}
              {judgeJob.state === "complete" && (
                <p className="text-good">
                  {lang === "zh"
                    ? "Judge 结果已写入运行目录 judge.json 并自动更新矩阵。"
                    : "Saved judge.json into the run directory and refreshed the matrix."}
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {zoomSrc && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
          onClick={() => setZoomSrc(null)}
        >
          <img
            src={zoomSrc}
            alt="Zoomed visual candidate"
            className="max-h-[92vh] max-w-[92vw] rounded-xl border border-white/20 shadow-2xl"
          />
        </div>
      )}
    </div>
  );
}
