import { Plus, Scale, Search, UserCheck } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPct, fmtPp, t } from "../i18n";
import { describeModel } from "../modelMeta";
import { ActionDot, TrackBadge, TrackIcon, actionTone } from "./Badges";
import { type GatePerspective, SkillGateStage } from "./SkillGateStage";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
}

function shortRisk(risk: string, _lang: Language): string {
  switch (risk) {
    case "fast":
      return "Fast";
    case "medium":
      return "Medium";
    case "slow":
      return "Slow";
    case "very_slow":
      return "Very slow";
    default:
      return "Mixed";
  }
}

export function MatrixView({
  snapshot,
  lang,
  perspective,
  activeSkill,
  activeModel,
  query,
  onQueryChange,
  filterTrack,
  filterAction,
  canOperate,
  onPerspectiveChange,
  onSelectSkill,
  onSelectModel,
  onFilterTrack,
  onFilterAction,
  onSelectCell,
  onGoCheck,
  onOpenReview,
  onOpenJudge,
  onInspectCase,
  onInspectSuite,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  perspective: GatePerspective;
  activeSkill: string;
  activeModel: string;
  query: string;
  onQueryChange: (q: string) => void;
  filterTrack: TrackId | "all";
  filterAction: ActionFilter;
  canOperate: boolean;
  onPerspectiveChange: (p: GatePerspective) => void;
  onSelectSkill: (skill: string) => void;
  onSelectModel: (model: string) => void;
  onFilterTrack: (track: TrackId | "all") => void;
  onFilterAction: (action: ActionFilter) => void;
  onSelectCell: (skill: string, model: string, cell: MatrixCell) => void;
  onGoCheck: () => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
  onInspectCase: (runId: string, model: string, taskId: string) => void;
  onInspectSuite: (runId: string) => void;
}) {
  const { kpis } = snapshot;
  const totalCells = kpis.keep_cells + kpis.retire_cells + kpis.remove_cells + kpis.review_cells;
  const q = query.trim().toLowerCase();

  const skills = snapshot.skills.filter((name) => {
    const tr = snapshot.skill_tracks[name] ?? "workflow";
    if (filterTrack !== "all" && tr !== filterTrack) return false;
    if (!q) return true;
    return name.toLowerCase().includes(q) || tr.includes(q);
  });

  const models = snapshot.models.filter((model) => {
    if (!q) return true;
    return (
      model.toLowerCase().includes(q) ||
      skills.some((sk) => sk.toLowerCase().includes(q) && snapshot.matrix[sk]?.[model])
    );
  });

  const modelAvgDelta = (model: string): number | null => {
    const vals = skills
      .map((sk) => snapshot.matrix[sk]?.[model]?.target_delta)
      .filter((v): v is number => v != null);
    return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
  };

  const verdictPills: Array<{ id: ActionFilter; label: string; count: number; dot?: string }> = [
    { id: "all", label: lang === "zh" ? "全部" : "ALL", count: totalCells },
    { id: "keep", label: "PASS", count: kpis.keep_cells, dot: "bg-good" },
    { id: "retire", label: "RETIRE", count: kpis.retire_cells, dot: "bg-retire" },
    { id: "remove", label: "BLOCK", count: kpis.remove_cells, dot: "bg-bad" },
    { id: "review", label: "REVIEW", count: kpis.review_cells, dot: "bg-warn" },
  ];

  return (
    <div className="flex flex-col">
      {/* Top Half: Crewline Porcelain Decision Tree Canvas + Docked Right Inspector */}
      <SkillGateStage
        snapshot={snapshot}
        lang={lang}
        perspective={perspective}
        activeSkill={activeSkill}
        activeModel={activeModel}
        canOperate={canOperate}
        onSelectSkill={onSelectSkill}
        onSelectModel={onSelectModel}
        onOpenReview={onOpenReview}
        onOpenJudge={onOpenJudge}
        onInspectCase={onInspectCase}
        onInspectSuite={onInspectSuite}
      />

      {/* Bottom Half: Six Tracks + Full Porcelain Decision Matrix */}
      <div className="space-y-6 p-5 sm:p-6">
        {snapshot.track_summary.length > 0 && (
          <section className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="font-mono text-[10.5px] font-semibold uppercase tracking-widest text-ink-subtle">
                {lang === "zh" ? "SIX TRACKS · 各 Track 平均 Lift" : "SIX EVALUATION TRACKS"}
              </div>
              {filterTrack !== "all" && (
                <button
                  type="button"
                  onClick={() => onFilterTrack("all")}
                  className="font-mono text-[11px] font-medium text-good hover:underline"
                >
                  {t(lang, "allTracks")} ({snapshot.skills.length})
                </button>
              )}
            </div>

            <div className="track-strip grid grid-cols-2 divide-x divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0">
              {snapshot.track_summary.map((track) => {
                const meta = TRACK_META[track.id];
                const active = filterTrack === track.id;
                const sum = Math.max(1, track.cells_count);
                return (
                  <button
                    key={track.id}
                    type="button"
                    onClick={() => onFilterTrack(active ? "all" : track.id)}
                    aria-pressed={active}
                    className={`relative flex flex-col justify-between px-3.5 py-3 text-left transition-colors ${
                      active ? "bg-elevated" : "hover:bg-canvas"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink">
                        <TrackIcon
                          track={track.id}
                          className={`h-3.5 w-3.5 ${active ? "text-ink" : "text-ink-subtle"}`}
                        />
                        <span>{lang === "zh" ? meta.shortZh : meta.shortEn}</span>
                      </span>
                      <span className="font-mono text-[10px] text-ink-subtle">
                        {track.skills_count}
                      </span>
                    </div>

                    <div className="mt-2 flex items-baseline justify-between gap-1">
                      <span
                        className={`font-mono text-[15px] font-bold tracking-tight ${
                          (track.avg_delta ?? 0) > 0
                            ? "text-good"
                            : (track.avg_delta ?? 0) < 0
                              ? "text-bad"
                              : "text-ink-muted"
                        }`}
                      >
                        {fmtPp(track.avg_delta)}
                      </span>
                      <span className="font-mono text-[10px] text-ink-subtle">
                        {shortRisk(track.internalization_risk, lang)}
                      </span>
                    </div>

                    <div className="mt-2.5 flex h-[3px] gap-[1px] overflow-hidden rounded-full bg-surface-2">
                      {track.keep_cells > 0 && (
                        <div
                          className="bg-good"
                          style={{ width: `${(track.keep_cells / sum) * 100}%` }}
                        />
                      )}
                      {track.retire_cells > 0 && (
                        <div
                          className="bg-retire"
                          style={{ width: `${(track.retire_cells / sum) * 100}%` }}
                        />
                      )}
                      {track.remove_cells > 0 && (
                        <div
                          className="bg-bad"
                          style={{ width: `${(track.remove_cells / sum) * 100}%` }}
                        />
                      )}
                      {track.review_cells > 0 && (
                        <div
                          className="bg-warn"
                          style={{ width: `${(track.review_cells / sum) * 100}%` }}
                        />
                      )}
                    </div>
                    {active && <span className="absolute inset-x-0 top-0 h-[2px] bg-ink" />}
                  </button>
                );
              })}
            </div>
          </section>
        )}

        {/* Full Skill x Model Decision Matrix */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="font-mono text-[10.5px] font-semibold uppercase tracking-widest text-ink-subtle">
              {lang === "zh"
                ? "DECISION MATRIX · 点击任意格同步上方 Gate 与右侧详情"
                : "DECISION MATRIX · CLICK ANY CELL TO INSPECT ROUTE"}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-elevated p-0.5">
                {verdictPills.map((p) => {
                  const active = filterAction === p.id;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => onFilterAction(p.id)}
                      aria-pressed={active}
                      className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[11px] transition-colors ${
                        active
                          ? "bg-surface font-semibold text-ink shadow-2xs"
                          : "text-ink-muted hover:text-ink"
                      }`}
                    >
                      {p.dot && <span className={`h-1.5 w-1.5 rounded-full ${p.dot}`} />}
                      <span>{p.label}</span>
                      <span className="text-[10px] text-ink-subtle">{p.count}</span>
                    </button>
                  );
                })}
              </div>

              <div className="relative w-48 sm:w-56">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
                <input
                  type="search"
                  value={query}
                  onChange={(e) => onQueryChange(e.target.value)}
                  placeholder={t(lang, "searchPlaceholder")}
                  className="w-full rounded-lg border border-border bg-surface py-1.5 pr-2.5 pl-8 text-xs text-ink placeholder:text-ink-subtle focus:border-ink focus:outline-none"
                />
              </div>
            </div>
          </div>

          {!skills.length || !models.length ? (
            <div className="rounded-xl border border-dashed border-border-strong bg-canvas p-10 text-center">
              <h3 className="text-sm font-semibold text-ink">{t(lang, "noResultsTitle")}</h3>
              <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-ink-muted">
                {t(lang, "noResultsDesc")}
              </p>
              {canOperate ? (
                <button
                  type="button"
                  onClick={onGoCheck}
                  className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 font-mono text-xs font-semibold text-surface hover:opacity-90"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t(lang, "startFirstCheck")}
                </button>
              ) : (
                <p className="mt-3 font-mono text-xs text-ink-subtle">{t(lang, "staticHint")}</p>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-border bg-surface">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-border bg-elevated/70">
                    <th className="sticky left-0 z-10 w-[220px] min-w-[190px] border-r border-border bg-elevated/95 px-4 py-2.5 font-mono text-[10.5px] font-semibold uppercase tracking-wider text-ink-subtle">
                      SKILL · {skills.length}
                    </th>
                    {models.map((model) => {
                      const avg = modelAvgDelta(model);
                      const meta = describeModel(model);
                      const colActive = perspective === "model" && model === activeModel;
                      return (
                        <th
                          key={model}
                          className={`min-w-[185px] border-r border-border px-4 py-2.5 last:border-r-0 ${
                            colActive ? "bg-surface" : ""
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => {
                              onSelectModel(model);
                              onPerspectiveChange("model");
                            }}
                            className="block w-full text-left hover:opacity-85"
                            title={lang === "zh" ? `切换到 ${model} 视角` : `Inspect ${model} view`}
                          >
                            <div className="flex items-baseline justify-between gap-2">
                              <span className="font-mono text-xs font-semibold text-ink">
                                {model}
                              </span>
                              {avg != null && (
                                <span
                                  className={`font-mono text-[11px] font-semibold ${
                                    avg > 0
                                      ? "text-good"
                                      : avg < 0
                                        ? "text-bad"
                                        : "text-ink-subtle"
                                  }`}
                                >
                                  {fmtPp(avg)}
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 font-mono text-[9.5px] font-normal text-ink-subtle">
                              {meta.badge}
                            </div>
                          </button>
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {skills.map((skill) => {
                    const track = snapshot.skill_tracks[skill] ?? "workflow";
                    const rowActive = skill === activeSkill;
                    return (
                      <tr key={skill} className="group/row">
                        <td
                          className={`sticky left-0 z-10 border-r border-border px-4 py-3 align-middle ${
                            rowActive ? "bg-elevated/65" : "bg-surface group-hover/row:bg-canvas"
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => onSelectSkill(skill)}
                            className="block w-full text-left"
                          >
                            <div className="text-[13px] font-semibold tracking-tight text-ink">
                              {skill}
                            </div>
                            <div className="mt-0.5">
                              <TrackBadge track={track} lang={lang} />
                            </div>
                          </button>
                        </td>
                        {models.map((model) => {
                          const cell = snapshot.matrix[skill]?.[model];
                          if (!cell || !matchesAction(cell.action, filterAction)) {
                            return (
                              <td
                                key={model}
                                className="border-r border-border px-4 py-3 text-center font-mono text-xs text-ink-subtle/50 last:border-r-0"
                              >
                                —
                              </td>
                            );
                          }
                          const selected = skill === activeSkill && model === activeModel;
                          const tone = actionTone(cell.action);
                          const baseW = Math.max(0, Math.min(100, (cell.baseline_rate ?? 0) * 100));
                          const enW = Math.max(0, Math.min(100, (cell.enabled_rate ?? 0) * 100));
                          const readPct =
                            cell.total_reads > 0
                              ? Math.round((100 * cell.verified_reads) / cell.total_reads)
                              : null;

                          return (
                            <td
                              key={model}
                              className="border-r border-border p-0 align-top last:border-r-0"
                            >
                              <button
                                type="button"
                                onClick={() => onSelectCell(skill, model, cell)}
                                className={`relative block h-full w-full px-4 py-3 text-left transition-colors ${tone.wash} ${
                                  selected
                                    ? "ring-[1.5px] ring-inset ring-ink"
                                    : "focus-visible:ring-[1.5px] focus-visible:ring-inset focus-visible:ring-ink focus-visible:outline-none"
                                }`}
                              >
                                <div className="flex items-baseline justify-between gap-2">
                                  <span
                                    className={`font-mono text-[14.5px] font-bold tracking-tight ${
                                      (cell.target_delta ?? 0) > 0
                                        ? "text-good"
                                        : (cell.target_delta ?? 0) < 0
                                          ? "text-bad"
                                          : "text-ink"
                                    }`}
                                  >
                                    {fmtPp(cell.target_delta)}
                                  </span>
                                  <ActionDot action={cell.action} lang={lang} />
                                </div>

                                <div className="mt-2 flex items-center gap-2">
                                  <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-surface-2">
                                    <div
                                      className={`absolute inset-y-0 left-0 rounded-full ${tone.bar}`}
                                      style={{ width: `${enW}%` }}
                                    />
                                    <span
                                      className="absolute top-0 bottom-0 w-[2px] bg-ink"
                                      style={{ left: `calc(${baseW}% - 1px)` }}
                                      title={`Baseline ${fmtPct(cell.baseline_rate)}`}
                                    />
                                  </div>
                                  <span className="shrink-0 font-mono text-[10px] text-ink-muted">
                                    {cell.baseline_rate != null ? Math.round(baseW) : "—"}→
                                    {cell.enabled_rate != null ? Math.round(enW) : "—"}%
                                  </span>
                                </div>

                                <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[10px] text-ink-subtle">
                                  <span>
                                    {readPct != null ? `read ${readPct}%` : cell.effect}
                                  </span>
                                  <span className="inline-flex items-center gap-1">
                                    {cell.has_saved_review && (
                                      <span title="Human blind review">
                                        <UserCheck className="h-3 w-3 text-good" />
                                      </span>
                                    )}
                                    {cell.has_saved_judge && !cell.has_saved_review && (
                                      <span title="LLM Judge">
                                        <Scale className="h-3 w-3 text-retire" />
                                      </span>
                                    )}
                                  </span>
                                </div>
                              </button>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
