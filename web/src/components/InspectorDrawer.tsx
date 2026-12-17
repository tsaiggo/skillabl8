import { useEffect } from "react";
import { Eye, Scale, X } from "lucide-react";
import type { JudgePublic, Language, ModelResult, TrackId } from "../types";
import { EVIDENCE_LABEL, fmtDeltaNum, fmtPct, fmtPp, t } from "../i18n";
import { ActionBadge, TrackBadge } from "./Badges";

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
}: {
  item: InspectedSelection | null;
  lang: Language;
  canOperate: boolean;
  onClose: () => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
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
  const readPct =
    result.total_reads > 0
      ? Math.round((100 * result.verified_reads) / result.total_reads)
      : null;
  const evidenceText = EVIDENCE_LABEL[result.evidence_basis]?.[lang] ?? result.evidence_basis;

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/25 backdrop-blur-[1px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`${item.skill} on ${item.model}`}
    >
      <aside
        className="flex h-full w-full max-w-[500px] flex-col border-l border-border bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-base font-semibold tracking-tight text-ink">
                {item.skill}
              </h2>
              <TrackBadge track={item.track} lang={lang} />
            </div>
            <p className="mt-1 font-mono text-xs text-ink-muted">
              {item.model} · run {item.runId.slice(0, 12)}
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

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {/* Decision Banner */}
          <div className="rounded-xl border border-border bg-canvas/70 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <ActionBadge action={result.action} lang={lang} />
              <span className="rounded-full bg-surface-2 px-2.5 py-0.5 font-mono text-[11px] text-ink-muted">
                {result.confidence} · {evidenceText}
              </span>
            </div>
            <p className="mt-2.5 text-sm leading-relaxed text-ink">{result.reason}</p>
            {judge && (
              <div
                className={`mt-3 rounded-lg border px-3 py-2 text-xs ${
                  judge.status === "invalid"
                    ? "border-bad/30 bg-bad-soft text-bad"
                    : "border-border bg-surface text-ink-muted"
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

          {/* Baseline vs Enabled Bars */}
          <div className="space-y-3 rounded-xl border border-border bg-surface p-4">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-ink-muted">{t(lang, "drawerBaseline")}</span>
                <span className="font-mono font-semibold text-ink">
                  {fmtPct(result.baseline_rate)}
                </span>
              </div>
              <div className="h-2.5 overflow-hidden rounded-full bg-surface-2">
                <div
                  className="h-full rounded-full bg-ink-subtle transition-all duration-300"
                  style={{ width: `${Math.max(0, Math.min(100, (result.baseline_rate ?? 0) * 100))}%` }}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-ink-muted">{t(lang, "drawerEnabled")}</span>
                <span className="font-mono font-semibold text-ink">
                  {fmtPct(result.enabled_rate)}
                </span>
              </div>
              <div className="h-2.5 overflow-hidden rounded-full bg-surface-2">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    (result.target_delta ?? 0) < 0 ? "bg-bad" : "bg-good"
                  }`}
                  style={{ width: `${Math.max(0, Math.min(100, (result.enabled_rate ?? 0) * 100))}%` }}
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2.5 pt-2 sm:grid-cols-4">
              <div className="rounded-lg bg-canvas px-2.5 py-2">
                <div className="text-[11px] text-ink-subtle">{t(lang, "drawerDelta")}</div>
                <div
                  className={`mt-0.5 font-mono text-sm font-semibold ${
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
              <div className="rounded-lg bg-canvas px-2.5 py-2">
                <div className="text-[11px] text-ink-subtle">{t(lang, "drawerReads")}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-ink">
                  {readPct != null ? `${readPct}%` : "—"}
                  <span className="ml-1 text-[10px] font-normal text-ink-subtle">
                    ({result.verified_reads}/{result.total_reads})
                  </span>
                </div>
              </div>
              <div className="rounded-lg bg-canvas px-2.5 py-2">
                <div className="text-[11px] text-ink-subtle">{t(lang, "drawerTokens")}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-ink">
                  {fmtDeltaNum(result.tokens_delta, "tok")}
                </div>
              </div>
              <div className="rounded-lg bg-canvas px-2.5 py-2">
                <div className="text-[11px] text-ink-subtle">{t(lang, "drawerLatency")}</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-ink">
                  {fmtDeltaNum(result.latency_delta_ms, "ms")}
                </div>
              </div>
            </div>
          </div>

          {/* Action CTAs for Open-Ended Grading */}
          {canOperate && item.hasManualTasks && (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => onOpenReview(item.runId)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-2 text-xs font-medium text-ink hover:border-border-strong hover:bg-surface-2"
              >
                <Eye className="h-3.5 w-3.5" />
                {t(lang, "drawerOpenReview")}
              </button>
              <button
                type="button"
                onClick={() => onOpenJudge(item.runId)}
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-ink px-3 py-2 text-xs font-medium text-surface hover:opacity-90"
              >
                <Scale className="h-3.5 w-3.5" />
                {t(lang, "drawerRunJudge")}
              </button>
            </div>
          )}

          {/* Per-Task Table */}
          {result.tasks.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-subtle">
                {t(lang, "drawerTasks")}
              </h3>
              <div className="overflow-hidden rounded-xl border border-border">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-surface-2/60 text-[10px] uppercase tracking-wider text-ink-subtle">
                    <tr>
                      <th className="px-3 py-2 font-mono">Task</th>
                      <th className="px-3 py-2 font-mono">Base</th>
                      <th className="px-3 py-2 font-mono">Skill</th>
                      <th className="px-3 py-2 text-right font-mono">Delta</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border bg-surface">
                    {result.tasks.map((tk) => (
                      <tr key={tk.task_id} className="hover:bg-canvas/50">
                        <td className="px-3 py-2 font-mono text-ink">{tk.task_id}</td>
                        <td className="px-3 py-2 font-mono text-ink-muted">
                          {tk.baseline_passes}/{tk.complete_pairs}
                        </td>
                        <td className="px-3 py-2 font-mono text-ink-muted">
                          {tk.enabled_passes}/{tk.complete_pairs}
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-mono font-semibold ${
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
