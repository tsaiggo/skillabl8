import { Plus, Search } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPp, ppTooltip, t } from "../i18n";
import { describeModel } from "../modelMeta";
import { TrackBadge, actionTone } from "./Badges";
import { type GatePerspective, SkillGateStage } from "./SkillGateStage";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
}

function DumbbellVector({
  baselineRate,
  enabledRate,
  action,
}: {
  baselineRate: number | null;
  enabledRate: number | null;
  action: MatrixCell["action"];
}) {
  const basePct = Math.max(0, Math.min(100, (baselineRate ?? 0) * 100));
  const enPct = Math.max(0, Math.min(100, (enabledRate ?? 0) * 100));
  const left = Math.min(basePct, enPct);
  const width = Math.abs(enPct - basePct);
  const isRegress = enPct < basePct - 0.5;
  const isTie = width < 0.8;
  const tone = actionTone(action);

  return (
    <div className="relative h-3 flex-1">
      {/* Subtle 0-100% baseline track */}
      <div className="absolute inset-x-0 top-1/2 h-[1.5px] -translate-y-1/2 rounded-full bg-surface-2" />

      {/* Connecting delta span (strictly from Baseline -> Enabled!) */}
      {!isTie && (
        <div
          className={`absolute top-1/2 h-[3px] -translate-y-1/2 rounded-full ${
            isRegress ? "bg-bad" : tone.bar
          }`}
          style={{ left: `${left}%`, width: `${width}%` }}
        />
      )}

      {/* Baseline hollow dot */}
      {!isTie && (
        <span
          className="absolute top-1/2 h-[7px] w-[7px] -translate-x-1/2 -translate-y-1/2 rounded-full border-[1.5px] border-ink-subtle bg-surface"
          style={{ left: `${basePct}%` }}
        />
      )}

      {/* Enabled solid dot (or clean blue/neutral ring on tie) */}
      <span
        className={`absolute top-1/2 h-[8px] w-[8px] -translate-x-1/2 -translate-y-1/2 rounded-full ${
          isTie
            ? action === "retire"
              ? "border-[2px] border-retire bg-surface"
              : "border-[2px] border-ink-subtle bg-surface"
            : isRegress
              ? "bg-bad ring-2 ring-surface"
              : `${tone.bar} ring-2 ring-surface`
        }`}
        style={{ left: `${enPct}%` }}
      />
    </div>
  );
}

function MatrixVerdictTag({ action }: { action: MatrixCell["action"] }) {
  if (action === "keep" || action === "install" || action === "ship_v2") {
    return (
      <span className="inline-flex items-center gap-1 font-mono text-[10px] font-medium text-ink-subtle">
        <span className="h-1.5 w-1.5 rounded-full bg-good" />
        <span>PASS</span>
      </span>
    );
  }
  if (action === "retire" || action === "retire_both") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-retire/25 bg-retire-soft px-2 py-0.5 font-mono text-[9.5px] font-semibold text-retire">
        <span className="h-1.5 w-1.5 rounded-full bg-retire" />
        <span>RETIRE</span>
      </span>
    );
  }
  if (action === "remove" || action === "keep_v1") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-bad/25 bg-bad-soft px-2 py-0.5 font-mono text-[9.5px] font-semibold text-bad">
        <span className="h-1.5 w-1.5 rounded-full bg-bad" />
        <span>BLOCK</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-warn/25 bg-warn-soft px-2 py-0.5 font-mono text-[9.5px] font-semibold text-warn">
      <span className="h-1.5 w-1.5 rounded-full bg-warn" />
      <span>REVIEW</span>
    </span>
  );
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
      {/* Section 01: Full-Width Bidirectional Magpie Showcase */}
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

      {/* Section 02: Editorial Borderless-Vertical Benchmark Matrix */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="font-display text-[22px] font-normal tracking-tight text-ink">
              {lang === "zh" ? "Skill × Model 实证矩阵" : "Skill × Model Matrix"}
            </h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              {lang === "zh"
                ? "空心点 ○ 为 Baseline，实心点 ● 为启用 Skill；pp 为通过率绝对差值（百分点）。"
                : "Hollow dot ○ = Baseline, solid dot ● = Skill Enabled; pp = percentage points."}
            </p>
          </div>

          <div className="relative w-48 sm:w-56">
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

        {/* Single Unified Calm Filter Bar: Borderless Track Underline Tabs (Left) + Quiet Verdict Filter (Right) */}
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-border/80">
          {snapshot.track_summary.length > 0 && (
            <div className="track-strip flex items-center gap-4 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              <button
                type="button"
                onClick={() => onFilterTrack("all")}
                className={`relative shrink-0 pb-2.5 font-mono text-[11.5px] transition-colors ${
                  filterTrack === "all"
                    ? "font-semibold text-ink"
                    : "text-ink-muted hover:text-ink"
                }`}
              >
                <span>{lang === "zh" ? "全部赛道" : "All"}</span>
                <span className="ml-1 text-[10.5px] text-ink-subtle">{snapshot.skills.length}</span>
                {filterTrack === "all" && (
                  <span className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-ink" />
                )}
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
                    title={`${meta.en}: avg ${fmtPp(track.avg_delta)}`}
                    className={`relative shrink-0 pb-2.5 font-mono text-[11.5px] transition-colors ${
                      active ? "font-semibold text-ink" : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <span>{meta.shortEn}</span>
                    {active && (
                      <span className="absolute inset-x-0 bottom-0 h-[2px] rounded-full bg-ink" />
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {/* Quiet Borderless Verdict Filter */}
          <div className="flex items-center gap-3 pb-2.5 font-mono text-[11px]">
            {verdictPills.map((p) => {
              const active = filterAction === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => onFilterAction(p.id)}
                  aria-pressed={active}
                  className={`inline-flex items-center gap-1 transition-colors ${
                    active ? "font-semibold text-ink" : "text-ink-subtle hover:text-ink"
                  }`}
                >
                  {p.dot && <span className={`h-1.5 w-1.5 rounded-full ${p.dot}`} />}
                  <span>{p.label}</span>
                  <span className="text-[10px] opacity-70">{p.count}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Pure-White Editorial Leaderboard Matrix (Horizontal Hairlines Only — Zero Vertical Borders!) */}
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
                <tr className="border-b border-border/80">
                  <th className="sticky left-0 z-10 w-[230px] min-w-[200px] bg-surface px-6 py-4 font-mono text-[10.5px] font-medium tracking-wider text-ink-subtle uppercase">
                    Skill ({skills.length})
                  </th>
                  {models.map((model) => {
                    const avg = modelAvgDelta(model);
                    const meta = describeModel(model);
                    const colActive = perspective === "model" && model === activeModel;
                    return (
                      <th key={model} className="min-w-[210px] bg-surface px-4 py-4">
                        <button
                          type="button"
                          onClick={() => {
                            onSelectModel(model);
                            onPerspectiveChange("model");
                          }}
                          className={`block w-full rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                            colActive ? "bg-canvas" : "hover:bg-canvas/60"
                          }`}
                        >
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-ink">
                              {model}
                            </span>
                            {avg != null && (
                              <span
                                title={ppTooltip(lang)}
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
              <tbody className="divide-y divide-border/60">
                {skills.map((skill) => {
                  const track = snapshot.skill_tracks[skill] ?? "workflow";
                  const rowActive = skill === activeSkill;
                  return (
                    <tr key={skill} className="group/row transition-colors hover:bg-canvas/35">
                      <td className="sticky left-0 z-10 bg-surface px-6 py-4 align-middle group-hover/row:bg-canvas/35">
                        <button
                          type="button"
                          onClick={() => {
                            onSelectSkill(skill);
                            onPerspectiveChange("skill");
                          }}
                          className="block w-full text-left"
                        >
                          <div
                            className={`text-[13.5px] tracking-tight ${
                              rowActive ? "font-semibold text-ink" : "font-medium text-ink"
                            }`}
                          >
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
                              className="px-4 py-3 align-middle font-mono text-xs text-ink-subtle/35"
                            >
                              <div className="px-3 py-2">—</div>
                            </td>
                          );
                        }
                        const isSelected = skill === activeSkill && model === activeModel;
                        const basePct = Math.round(
                          Math.max(0, Math.min(100, (cell.baseline_rate ?? 0) * 100)),
                        );
                        const enPct = Math.round(
                          Math.max(0, Math.min(100, (cell.enabled_rate ?? 0) * 100)),
                        );

                        return (
                          <td key={model} className="px-3 py-2.5 align-middle">
                            <button
                              type="button"
                              onClick={() => onSelectCell(skill, model, cell)}
                              className={`block w-full rounded-xl px-3.5 py-2.5 text-left transition-all ${
                                isSelected
                                  ? "bg-canvas ring-1 ring-ink/80"
                                  : "hover:bg-canvas/85"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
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
                                <MatrixVerdictTag action={cell.action} />
                              </div>

                              <div className="mt-2.5 flex items-center gap-3">
                                <DumbbellVector
                                  baselineRate={cell.baseline_rate}
                                  enabledRate={cell.enabled_rate}
                                  action={cell.action}
                                />
                                <span className="w-[46px] shrink-0 text-right font-mono text-[10px] text-ink-subtle">
                                  {basePct}→{enPct}%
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
  );
}
