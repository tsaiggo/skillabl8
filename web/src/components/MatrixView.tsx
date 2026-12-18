import { Plus, Search } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPp, ppTooltip, t } from "../i18n";
import { describeModel } from "../modelMeta";
import { ActionDot, TrackBadge, actionTone } from "./Badges";
import { type GatePerspective, SkillGateStage } from "./SkillGateStage";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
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
    { id: "all", label: lang === "zh" ? "全部" : "All", count: totalCells },
    { id: "keep", label: "Pass", count: kpis.keep_cells, dot: "bg-good" },
    { id: "retire", label: "Retire", count: kpis.retire_cells, dot: "bg-retire" },
    { id: "remove", label: "Block", count: kpis.remove_cells, dot: "bg-bad" },
    { id: "review", label: "Review", count: kpis.review_cells, dot: "bg-warn" },
  ];

  return (
    <div className="space-y-12">
      {/* Section 01: Full-Width Serene Ablation Gate Stage */}
      <SkillGateStage
        snapshot={snapshot}
        lang={lang}
        perspective={perspective}
        activeSkill={activeSkill}
        activeModel={activeModel}
        canOperate={canOperate}
        onPerspectiveChange={onPerspectiveChange}
        onSelectSkill={onSelectSkill}
        onSelectModel={onSelectModel}
        onOpenReview={onOpenReview}
        onOpenJudge={onOpenJudge}
        onInspectCase={onInspectCase}
        onInspectSuite={onInspectSuite}
      />

      {/* Section 02: Clean Benchmark Matrix */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="font-display text-[22px] font-normal tracking-tight text-ink">
              {lang === "zh" ? "Skill × Model 实证矩阵" : "Skill × Model Matrix"}
            </h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              {lang === "zh"
                ? "点击任意单元格联动上方 Gate 与证据条；pp 为通过率绝对差值（百分点）。"
                : "Select any cell to sync the Gate stage above; pp = percentage points (absolute pass-rate lift)."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-0.5 rounded-full border border-border bg-surface p-0.5">
              {verdictPills.map((p) => {
                const active = filterAction === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => onFilterAction(p.id)}
                    aria-pressed={active}
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-mono text-[11px] transition-colors ${
                      active
                        ? "bg-ink font-medium text-surface"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    {p.dot && !active && <span className={`h-1.5 w-1.5 rounded-full ${p.dot}`} />}
                    <span>{p.label}</span>
                    <span className={active ? "opacity-70" : "text-ink-subtle"}>{p.count}</span>
                  </button>
                );
              })}
            </div>

            <div className="relative w-44 sm:w-52">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
              <input
                type="search"
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
                placeholder={lang === "zh" ? "筛选 Skill / Model…" : "Filter skills, models…"}
                className="w-full rounded-full border border-border bg-surface py-1.5 pr-3 pl-8 text-xs text-ink placeholder:text-ink-subtle focus:border-ink focus:outline-none"
              />
            </div>
          </div>
        </div>

        {/* Slim 1-Row Track Filter Strip (preserves .track-strip) */}
        {snapshot.track_summary.length > 0 && (
          <div className="track-strip flex items-center gap-1.5 overflow-x-auto pb-0.5 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            <button
              type="button"
              onClick={() => onFilterTrack("all")}
              className={`shrink-0 rounded-full border px-3 py-1 font-mono text-[11px] transition-colors ${
                filterTrack === "all"
                  ? "border-ink bg-surface font-medium text-ink"
                  : "border-border bg-transparent text-ink-muted hover:border-border-strong hover:text-ink"
              }`}
            >
              All Tracks ({snapshot.skills.length})
            </button>
            {snapshot.track_summary.map((track) => {
              const meta = TRACK_META[track.id];
              const active = filterTrack === track.id;
              return (
                <button
                  key={track.id}
                  type="button"
                  onClick={() => onFilterTrack(active ? "all" : track.id)}
                  aria-pressed={active}
                  className={`inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-1 font-mono text-[11px] transition-colors ${
                    active
                      ? "border-ink bg-surface font-medium text-ink"
                      : "border-border bg-transparent text-ink-muted hover:border-border-strong hover:text-ink"
                  }`}
                >
                  <span>{meta.shortEn}</span>
                  <span
                    title={ppTooltip(lang)}
                    className={
                      (track.avg_delta ?? 0) > 0
                        ? "text-good"
                        : (track.avg_delta ?? 0) < 0
                          ? "text-bad"
                          : "text-ink-subtle"
                    }
                  >
                    {fmtPp(track.avg_delta)}
                  </span>
                </button>
              );
            })}
          </div>
        )}

        {/* Pure-White High-Contrast Editorial Matrix */}
        {!skills.length || !models.length ? (
          <div className="rounded-2xl border border-dashed border-border-strong bg-surface p-12 text-center">
            <h3 className="text-sm font-semibold text-ink">{t(lang, "noResultsTitle")}</h3>
            <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-ink-muted">
              {t(lang, "noResultsDesc")}
            </p>
            {canOperate ? (
              <button
                type="button"
                onClick={onGoCheck}
                className="mt-4 inline-flex items-center gap-1.5 rounded-full bg-ink px-4 py-2 font-mono text-xs font-medium text-surface hover:opacity-90"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, "startFirstCheck")}
              </button>
            ) : (
              <p className="mt-3 font-mono text-xs text-ink-subtle">{t(lang, "staticHint")}</p>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto rounded-2xl border border-border bg-surface sheet-frame">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-border">
                  <th className="sticky left-0 z-10 w-[230px] min-w-[200px] border-r border-border/80 bg-surface px-5 py-3.5 font-mono text-[10.5px] font-medium tracking-wider text-ink-subtle uppercase">
                    Skill ({skills.length})
                  </th>
                  {models.map((model) => {
                    const avg = modelAvgDelta(model);
                    const meta = describeModel(model);
                    const colActive = perspective === "model" && model === activeModel;
                    return (
                      <th
                        key={model}
                        className={`min-w-[200px] border-r border-border/80 px-5 py-3.5 last:border-r-0 ${
                          colActive ? "bg-canvas/70" : "bg-surface"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelectModel(model);
                            onPerspectiveChange("model");
                          }}
                          className="block w-full text-left hover:opacity-80"
                        >
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-ink">
                              {model}
                            </span>
                            {avg != null && (
                              <span
                                className={`font-mono text-[11px] font-medium ${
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
                          <div className="mt-0.5 font-mono text-[10px] font-normal text-ink-subtle">
                            {meta.badge}
                          </div>
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="divide-y divide-border/80">
                {skills.map((skill) => {
                  const track = snapshot.skill_tracks[skill] ?? "workflow";
                  const rowActive = skill === activeSkill;
                  return (
                    <tr key={skill} className="group/row">
                      <td
                        className={`sticky left-0 z-10 border-r border-border/80 px-5 py-4 align-middle transition-colors ${
                          rowActive ? "bg-canvas/80" : "bg-surface group-hover/row:bg-canvas/40"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelectSkill(skill);
                            onPerspectiveChange("skill");
                          }}
                          className="block w-full text-left"
                        >
                          <div className="text-[13.5px] font-semibold tracking-tight text-ink">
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
                              className="border-r border-border/80 px-5 py-4 font-mono text-xs text-ink-subtle/40 last:border-r-0"
                            >
                              —
                            </td>
                          );
                        }
                        const tone = actionTone(cell.action);
                        const isSelected = skill === activeSkill && model === activeModel;
                        const basePct = Math.max(0, Math.min(100, (cell.baseline_rate ?? 0) * 100));
                        const enPct = Math.max(0, Math.min(100, (cell.enabled_rate ?? 0) * 100));

                        return (
                          <td
                            key={model}
                            onClick={() => onSelectCell(skill, model, cell)}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                onSelectCell(skill, model, cell);
                              }
                            }}
                            className={`cursor-pointer border-r border-border/80 px-5 py-4 align-middle transition-colors last:border-r-0 ${
                              isSelected
                                ? "bg-canvas ring-1 ring-inset ring-ink"
                                : "bg-surface hover:bg-canvas/60"
                            }`}
                          >
                            <div className="flex items-baseline justify-between gap-2">
                              <span
                                title={ppTooltip(lang)}
                                className={`font-mono text-[15px] font-semibold tracking-tight ${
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

                            <div className="mt-2.5 flex items-center gap-2.5">
                              <div className="relative h-[3px] flex-1 overflow-hidden rounded-full bg-surface-2">
                                <div
                                  className={`h-full rounded-full ${tone.bar}`}
                                  style={{ width: `${enPct}%` }}
                                />
                                <span
                                  className="absolute top-0 bottom-0 w-[2px] bg-ink"
                                  style={{ left: `calc(${basePct}% - 1px)` }}
                                />
                              </div>
                              <span className="shrink-0 font-mono text-[10px] text-ink-subtle">
                                {Math.round(basePct)}→{Math.round(enPct)}%
                              </span>
                            </div>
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
  );
}
