import { Eye, Scale } from "lucide-react";
import type { Language, PublicRun, TrackId } from "../types";
import { t } from "../i18n";
import { ActionDot, TrackBadge } from "./Badges";

function gradeText(run: PublicRun, lang: Language): string {
  if (run.has_saved_review) return t(lang, "gradeReviewed");
  if (run.judge?.status === "invalid") return t(lang, "gradeMismatch");
  if (run.has_saved_judge && run.judge) {
    return `Judge ${run.judge.scored_pairs ?? 0}/${run.judge.pairs ?? 0}`;
  }
  if (run.has_manual_tasks) return t(lang, "gradeNeeds");
  return t(lang, "gradeAutomatic");
}

export function RunsView({
  runs,
  lang,
  query,
  filterTrack,
  canOperate,
  onInspectRunModel,
  onOpenReview,
  onOpenJudge,
}: {
  runs: PublicRun[];
  lang: Language;
  query: string;
  filterTrack: TrackId | "all";
  canOperate: boolean;
  onInspectRunModel: (run: PublicRun, model: string) => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
}) {
  const q = query.trim().toLowerCase();
  const filtered = runs.filter((run) => {
    if (filterTrack !== "all" && run.track !== filterTrack) return false;
    if (!q) return true;
    return (
      run.skill.toLowerCase().includes(q) ||
      run.id.toLowerCase().includes(q) ||
      run.models.some((m) => m.toLowerCase().includes(q))
    );
  });

  if (!filtered.length) {
    return (
      <div className="rounded-xl border border-dashed border-border-strong bg-surface p-10 text-center text-xs text-ink-muted">
        {t(lang, "noResultsTitle")}
      </div>
    );
  }

  return (
    <div className="panel-sheen overflow-x-auto rounded-xl border border-border bg-surface">
      <table className="w-full border-collapse text-left text-xs">
        <thead className="border-b border-border bg-elevated/60 font-mono text-[10.5px] uppercase tracking-wider text-ink-subtle">
          <tr>
            <th className="px-4 py-3">{t(lang, "colSkill")}</th>
            <th className="px-3 py-3">{t(lang, "colTrack")}</th>
            <th className="px-3 py-3">{t(lang, "colModels")}</th>
            <th className="px-3 py-3">{t(lang, "colGrades")}</th>
            <th className="px-3 py-3">{t(lang, "colRecorded")}</th>
            {canOperate && <th className="px-4 py-3 text-right">{t(lang, "colActions")}</th>}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {filtered.map((run) => (
            <tr key={run.id} className="hover:bg-elevated/40">
              <td className="px-4 py-3">
                <div className="font-semibold text-ink">{run.skill}</div>
                <div className="mt-0.5 font-mono text-[10.5px] text-ink-subtle">
                  #{run.id.slice(0, 10)} · {run.agent} · {run.status}
                </div>
              </td>
              <td className="px-3 py-3">
                <TrackBadge track={run.track} lang={lang} />
              </td>
              <td className="px-3 py-3">
                <div className="flex flex-wrap gap-1.5">
                  {run.models.map((m) => {
                    const mr = run.model_results[m];
                    return (
                      <button
                        key={m}
                        type="button"
                        onClick={() => onInspectRunModel(run, m)}
                        className="inline-flex items-center gap-2 rounded-md border border-border bg-canvas px-2 py-1 text-[11px] hover:border-border-strong"
                      >
                        <span className="font-mono text-ink">{m}</span>
                        {mr && <ActionDot action={mr.action} lang={lang} />}
                      </button>
                    );
                  })}
                </div>
              </td>
              <td className="px-3 py-3 font-mono text-[11px] text-ink-muted">
                {gradeText(run, lang)}
              </td>
              <td className="px-3 py-3 font-mono text-[11px] text-ink-muted">
                {run.recorded}/{run.expected}
              </td>
              {canOperate && (
                <td className="px-4 py-3 text-right">
                  {run.status === "complete" && run.has_manual_tasks ? (
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => onOpenReview(run.id)}
                        className="inline-flex items-center gap-1 rounded-md border border-border bg-elevated px-2.5 py-1 text-[11px] font-medium text-ink hover:border-border-strong"
                      >
                        <Eye className="h-3 w-3" />
                        {t(lang, "drawerOpenReview")}
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenJudge(run.id)}
                        className="inline-flex items-center gap-1 rounded-md bg-good px-2.5 py-1 text-[11px] font-semibold text-black hover:opacity-90"
                      >
                        <Scale className="h-3 w-3" />
                        Judge
                      </button>
                    </div>
                  ) : (
                    <span className="text-ink-subtle">—</span>
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
