import { useEffect } from "react";
import { Eye, Scale, X } from "lucide-react";
import type { JudgePublic, Language, ModelResult, TrackId } from "../types";
import { EVIDENCE_LABEL, fmtDeltaNum, fmtPct, fmtPp, t } from "../i18n";
import { ActionBadge, TrackBadge, actionTone } from "./Badges";

export interface InspectedSelection {
  skill: string;
  model: string;
  track: TrackId;
  runId: string;
  created?: string;
  agent?: string;
  hasManualTasks: boolean;
  hasSavedReview: boolean;
  judge: JudgePublic | null;
  result: ModelResult;
}

export function InspectorDrawer({
  item,
  lang,
  canOperate,
  onClose,
  onOpenReview,
  onOpenJudge,
  onInspectCase,
}: {
  item: InspectedSelection | null;
  lang: Language;
  canOperate: boolean;
  onClose: () => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
  onInspectCase?: (runId: string, model: string, taskId: string) => void;
}) {
  useEffect(() => {
    if (!item) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [item, onClose]);

  if (!item) return null;

  const { result, judge, hasSavedReview } = item;
  const tone = actionTone(result.action);
  const readPct =
    result.total_reads > 0
      ? Math.round((100 * result.verified_reads) / result.total_reads)
      : null;
  const evidenceText = EVIDENCE_LABEL[result.evidence_basis]?.[lang] ?? result.evidence_basis;

  const baseX = Math.max(0, Math.min(100, (result.baseline_rate ?? 0) * 100));
  const enX = Math.max(0, Math.min(100, (result.enabled_rate ?? 0) * 100));
  const segLeft = Math.min(baseX, enX);
  const segWidth = Math.abs(enX - baseX);

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/40 backdrop-blur-[2px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`${item.skill} on ${item.model}`}
    >
      <aside
        className="flex h-full w-full max-w-[490px] flex-col border-l border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <h2 className="truncate text-[15px] font-semibold tracking-tight text-ink">
                {item.skill}
              </h2>
              <TrackBadge track={item.track} lang={lang} />
            </div>
            <p className="mt-1 font-mono text-[11px] text-ink-subtle">
              {item.model} · #{item.runId.slice(0, 10)}
              {item.agent ? ` · ${item.agent}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
            aria-label={t(lang, "drawerClose")}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 divide-y divide-border overflow-y-auto">
          {/* Verdict Section */}
          <div className="px-5 py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <ActionBadge action={result.action} lang={lang} />
              <span className="font-mono text-[11px] text-ink-subtle">
                {result.confidence} · {evidenceText}
              </span>
            </div>
            <p className="mt-2.5 text-[13px] leading-relaxed text-ink-muted">{result.reason}</p>
            {judge && (
              <div
                className={`mt-3 rounded-lg border px-3 py-2 text-xs ${
                  judge.status === "invalid"
                    ? "border-bad/30 bg-bad-soft text-bad"
                    : "border-border bg-elevated text-ink-muted"
                }`}
              >
                {judge.status === "invalid" ? (
                  <span>
                    {lang === "zh"
                      ? "运行目录中存在 judge.json，但与证据校验不匹配，未计入决策。"
                      : "Stored judge.json does not match recorded evidence and was excluded."}
                  </span>
                ) : (
                  <span>
                    {hasSavedReview
                      ? lang === "zh"
                        ? "已采用人工盲评（覆盖已保存的 LLM Judge）"
                        : "Human blind review overrides saved LLM Judge"
                      : `LLM Judge · ${judge.model ?? "unknown"}`}
                    {` · ${judge.scored_pairs ?? 0}/${judge.pairs ?? 0}`}
                    {judge.disagreements ? ` · ${judge.disagreements} swap conflicts` : ""}
                    {judge.generator_overlap ? " · overlap warning" : ""}
                  </span>
                )}
              </div>
            )}
          </div>

          {/* Dumbbell Vector Visual: Baseline -> Enabled */}
          <div className="px-5 py-4">
            <div className="flex items-baseline justify-between text-xs">
              <span className="font-medium text-ink-muted">
                {t(lang, "drawerBaseline")} → {t(lang, "drawerEnabled")}
              </span>
              <span className="font-mono text-xs text-ink">
                <span className="text-ink-muted">{fmtPct(result.baseline_rate)}</span>
                <span className="mx-1.5 text-ink-subtle">→</span>
                <strong className={tone.text}>{fmtPct(result.enabled_rate)}</strong>
              </span>
            </div>

            <div className="relative mt-4 mb-2 h-8">
              {/* 0% / 50% / 100% scale ruler */}
              <div className="absolute inset-x-0 top-3 h-[2px] rounded-full bg-surface-2" />
              <div className="absolute top-1.5 left-0 h-3 w-[1px] bg-border-strong" />
              <div className="absolute top-2 left-1/2 h-2 w-[1px] bg-border" />
              <div className="absolute top-1.5 right-0 h-3 w-[1px] bg-border-strong" />

              {/* Delta connecting bar */}
              {segWidth > 0 && (
                <div
                  className={`absolute top-[11px] h-[4px] rounded-full ${tone.bar}`}
                  style={{ left: `${segLeft}%`, width: `${segWidth}%` }}
                />
              )}

              {/* Baseline hollow ring */}
              <div
                className="absolute top-[7px] h-3 w-3 -translate-x-1/2 rounded-full border-2 border-ink-muted bg-surface"
                style={{ left: `${baseX}%` }}
                title={`Baseline ${fmtPct(result.baseline_rate)}`}
              />
              {/* Enabled solid dot */}
              <div
                className={`absolute top-[6px] h-3.5 w-3.5 -translate-x-1/2 rounded-full ring-2 ring-surface ${tone.bar}`}
                style={{ left: `${enX}%` }}
                title={`Enabled ${fmtPct(result.enabled_rate)}`}
              />
            </div>
            <div className="flex justify-between font-mono text-[10px] text-ink-subtle">
              <span>0%</span>
              <span>50%</span>
              <span>100%</span>
            </div>
          </div>

          {/* 4-Column Hairline Telemetry Grid */}
          <div className="grid grid-cols-2 divide-x divide-y divide-border sm:grid-cols-4 sm:divide-y-0">
            <div className="px-4 py-3">
              <div className="text-[10px] uppercase tracking-wider text-ink-subtle">
                {t(lang, "drawerDelta")}
              </div>
              <div
                className={`mt-1 font-mono text-sm font-semibold ${
                  (result.target_delta ?? 0) > 0
                    ? "text-good"
                    : (result.target_delta ?? 0) < 0
                      ? "text-bad"
                      : "text-ink"
                }`}
              >
                {fmtPp(result.target_delta)}
              </div>
            </div>
            <div className="px-4 py-3">
              <div className="text-[10px] uppercase tracking-wider text-ink-subtle">
                {t(lang, "drawerReads")}
              </div>
              <div className="mt-1 font-mono text-sm font-semibold text-ink">
                {readPct != null ? `${readPct}%` : "—"}
              </div>
            </div>
            <div className="px-4 py-3">
              <div className="text-[10px] uppercase tracking-wider text-ink-subtle">
                {t(lang, "drawerTokens")}
              </div>
              <div className="mt-1 font-mono text-sm font-semibold text-ink">
                {fmtDeltaNum(result.tokens_delta, "tok")}
              </div>
            </div>
            <div className="px-4 py-3">
              <div className="text-[10px] uppercase tracking-wider text-ink-subtle">
                {t(lang, "drawerLatency")}
              </div>
              <div className="mt-1 font-mono text-sm font-semibold text-ink">
                {fmtDeltaNum(result.latency_delta_ms, "ms")}
              </div>
            </div>
          </div>

          {/* Open-Ended Grading Actions */}
          {canOperate && item.hasManualTasks && (
            <div className="flex gap-2 px-5 py-3.5">
              <button
                type="button"
                onClick={() => onOpenReview(item.runId)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border bg-elevated px-3 py-2 text-xs font-medium text-ink hover:border-border-strong"
              >
                <Eye className="h-3.5 w-3.5" />
                {t(lang, "drawerOpenReview")}
              </button>
              <button
                type="button"
                onClick={() => onOpenJudge(item.runId)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-surface hover:opacity-90"
              >
                <Scale className="h-3.5 w-3.5" />
                {t(lang, "drawerRunJudge")}
              </button>
            </div>
          )}

          {/* Per-Task Breakdown with Visual Pass/Fail Dots */}
          {result.tasks.length > 0 && (
            <div className="px-5 py-4">
              <div className="mb-2.5 flex items-center justify-between">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-subtle">
                  {t(lang, "drawerTasks")}
                </h3>
                {result.p_value != null && (
                  <span className="font-mono text-[10px] text-ink-subtle">
                    p = {result.p_value.toFixed(4)}
                  </span>
                )}
              </div>
              <div className="overflow-hidden rounded-lg border border-border">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="border-b border-border bg-elevated/60 font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    <tr>
                      <th className="px-3 py-2">Task</th>
                      <th className="px-2.5 py-2 text-center">Base</th>
                      <th className="px-2.5 py-2 text-center">Skill</th>
                      <th className="px-3 py-2 text-right">Delta</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {result.tasks.map((tk) => (
                      <tr
                        key={tk.task_id}
                        onClick={() => onInspectCase?.(item.runId, item.model, tk.task_id)}
                        className="cursor-pointer hover:bg-elevated/60"
                      >
                        <td className="px-3 py-2 font-mono text-[11px] text-ink underline-offset-2 hover:underline">
                          {tk.task_id}
                        </td>
                        <td className="px-2.5 py-2 text-center font-mono text-[11px]">
                          <span
                            className={
                              tk.baseline_passes === tk.complete_pairs && tk.complete_pairs > 0
                                ? "text-ink"
                                : "text-ink-subtle"
                            }
                          >
                            {tk.baseline_passes}/{tk.complete_pairs}
                          </span>
                        </td>
                        <td className="px-2.5 py-2 text-center font-mono text-[11px]">
                          <span
                            className={
                              tk.enabled_passes === tk.complete_pairs && tk.complete_pairs > 0
                                ? "text-good"
                                : tk.enabled_passes < tk.baseline_passes
                                  ? "text-bad"
                                  : "text-ink-muted"
                            }
                          >
                            {tk.enabled_passes}/{tk.complete_pairs}
                          </span>
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-mono text-[11px] font-semibold ${
                            (tk.delta ?? 0) > 0
                              ? "text-good"
                              : (tk.delta ?? 0) < 0
                                ? "text-bad"
                                : "text-ink-subtle"
                          }`}
                        >
                          {fmtPp(tk.delta)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
