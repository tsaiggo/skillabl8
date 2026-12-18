import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Search } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtDeltaNum, fmtPp, ppTooltip, t } from "../i18n";
import { describeModel, groupModelsByProvider } from "../modelMeta";
import { TrackBadge } from "./Badges";
import { type GatePerspective, SkillGateStage } from "./SkillGateStage";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";
type SortKey = "lift" | "tokens" | "name";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
}

function shortModelChipLabel(model: string): string {
  const clean = model.includes(":") ? model.split(":").slice(1).join(":") : model;
  if (clean.startsWith("atlas-")) return clean.slice("atlas-".length);
  if (clean.startsWith("orion-")) return clean.slice("orion-".length);
  if (clean.length <= 12) return clean;
  return clean.replace(/^claude-/, "").replace(/^gemini-/, "").slice(0, 12);
}

function chipToneClass(cell: MatrixCell): string {
  if (cell.action === "remove" || cell.action === "keep_v1") {
    return "bg-bad text-white border-bad dark:bg-[#dc2626] dark:border-[#dc2626] dark:text-white";
  }
  if (cell.action === "retire" || cell.action === "retire_both") {
    return "bg-retire-soft text-retire border-retire/30";
  }
  if (cell.action === "review" || cell.action === "skip") {
    return "bg-warn-soft text-warn border-warn/30";
  }
  const d = cell.target_delta ?? 0;
  if (d >= 0.9) {
    return "bg-good text-white border-good dark:bg-[#10b981] dark:border-[#10b981] dark:text-[#042117]";
  }
  if (d >= 0.7) {
    return "bg-good/85 text-white border-good/85 dark:bg-[#059669] dark:border-[#059669] dark:text-white";
  }
  if (d >= 0.45) return "bg-good-soft text-good border-good/30";
  return "bg-good-wash text-good border-good/20";
}

interface CrossGenVerdict {
  label: string;
  cls: string;
}

function deriveCrossGenVerdict(
  cellsByModel: Array<{ model: string; cell: MatrixCell }>,
  lang: Language,
): CrossGenVerdict {
  const blocks = cellsByModel.filter((x) => x.cell.action === "remove");
  const retires = cellsByModel.filter((x) => x.cell.action === "retire");
  const reviews = cellsByModel.filter(
    (x) => x.cell.action === "review" || x.cell.action === "skip",
  );
  const passes = cellsByModel.filter(
    (x) => x.cell.action === "keep" || x.cell.action === "install",
  );

  if (blocks.length > 0) {
    const miniOnly = blocks.every((b) => describeModel(b.model).tier === "Mini");
    return {
      label:
        lang === "zh"
          ? miniOnly
            ? "小模型退化"
            : "存在模型退化"
          : miniOnly
            ? "Mini Regression"
            : "Model Regression",
      cls: "bg-bad-soft text-bad border-bad/20",
    };
  }
  if (retires.length > 0 && retires.length === cellsByModel.length) {
    return {
      label: lang === "zh" ? "已全面内化" : "Fully Internalized",
      cls: "bg-retire-soft text-retire border-retire/25",
    };
  }
  if (retires.length > 0) {
    const frontierRetire = retires.some((r) => describeModel(r.model).tier === "Frontier");
    return {
      label:
        lang === "zh"
          ? frontierRetire
            ? "前沿已内化"
            : "部分已内化"
          : frontierRetire
            ? "Frontier Internalized"
            : "Partially Internalized",
      cls: "bg-retire-soft text-retire border-retire/25",
    };
  }
  if (reviews.length > 0) {
    return {
      label: lang === "zh" ? "部分待复核" : "Needs Review",
      cls: "bg-warn-soft text-warn border-warn/25",
    };
  }
  if (passes.length > 0) {
    return {
      label: lang === "zh" ? "全模型有效" : "Universal Lift",
      cls: "bg-good-soft text-good border-good/20",
    };
  }
  return {
    label: lang === "zh" ? "暂无结论" : "Pending",
    cls: "bg-elevated text-ink-subtle border-border",
  };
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
  filterProvider,
  filterAction,
  canOperate,
  onPerspectiveChange,
  onSelectSkill,
  onSelectModel,
  onFilterTrack,
  onFilterProvider,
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
  filterProvider: string;
  filterAction: ActionFilter;
  canOperate: boolean;
  onPerspectiveChange: (p: GatePerspective) => void;
  onSelectSkill: (skill: string) => void;
  onSelectModel: (model: string) => void;
  onFilterTrack: (track: TrackId | "all") => void;
  onFilterProvider: (providerId: string) => void;
  onFilterAction: (action: ActionFilter) => void;
  onSelectCell: (skill: string, model: string, cell: MatrixCell) => void;
  onGoCheck: () => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
  onInspectCase: (runId: string, model: string, taskId: string) => void;
  onInspectSuite: (runId: string) => void;
}) {
  const q = query.trim().toLowerCase();

  const providerGroups = useMemo(
    () => groupModelsByProvider(snapshot.models),
    [snapshot.models],
  );
  const visibleGroups = useMemo(
    () =>
      filterProvider === "all"
        ? providerGroups
        : providerGroups.filter((g) => g.providerId === filterProvider),
    [providerGroups, filterProvider],
  );
  const visibleModels = useMemo(
    () => visibleGroups.flatMap((g) => g.models),
    [visibleGroups],
  );

  // Dynamic verdict counts for the active provider filter
  const providerCounts = useMemo(() => {
    let keep = 0;
    let retire = 0;
    let remove = 0;
    let review = 0;
    for (const sk of snapshot.skills) {
      for (const m of visibleModels) {
        const cell = snapshot.matrix[sk]?.[m];
        if (!cell) continue;
        if (cell.action === "keep" || cell.action === "install") keep += 1;
        else if (cell.action === "retire") retire += 1;
        else if (cell.action === "remove") remove += 1;
        else review += 1;
      }
    }
    return { total: keep + retire + remove + review, keep, retire, remove, review };
  }, [snapshot.skills, snapshot.matrix, visibleModels]);

  const [sortBy, setSortBy] = useState<SortKey>("lift");
  const [sortDesc, setSortDesc] = useState(true);

  function toggleSort(key: SortKey) {
    if (sortBy === key) {
      setSortDesc((d) => !d);
    } else {
      setSortBy(key);
      setSortDesc(key !== "name");
    }
  }

  const rows = useMemo(() => {
    const out = snapshot.skills
      .map((skill) => {
        const track = snapshot.skill_tracks[skill] ?? "workflow";
        const rowMap = snapshot.matrix[skill] ?? {};
        const modelCells = visibleModels
          .map((m) => (rowMap[m] ? { model: m, cell: rowMap[m] } : null))
          .filter((x): x is { model: string; cell: MatrixCell } => x !== null);

        const deltas = modelCells
          .map((x) => x.cell.target_delta)
          .filter((v): v is number => v != null);
        const avgDelta = deltas.length ? deltas.reduce((a, b) => a + b, 0) / deltas.length : null;

        const tokVals = modelCells
          .map((x) => x.cell.tokens_delta)
          .filter((v): v is number => v != null);
        const avgTokens = tokVals.length ? tokVals.reduce((a, b) => a + b, 0) / tokVals.length : null;

        const hasMatchingAction =
          filterAction === "all" ||
          modelCells.some((x) => matchesAction(x.cell.action, filterAction));

        return {
          skill,
          track,
          modelCells,
          avgDelta,
          avgTokens,
          verdict: deriveCrossGenVerdict(modelCells, lang),
          hasMatchingAction,
        };
      })
      .filter((r) => {
        if (filterTrack !== "all" && r.track !== filterTrack) return false;
        if (!r.hasMatchingAction) return false;
        if (!q) return true;
        return (
          r.skill.toLowerCase().includes(q) ||
          r.track.toLowerCase().includes(q) ||
          r.modelCells.some(
            (mc) =>
              mc.model.toLowerCase().includes(q) ||
              describeModel(mc.model).provider.toLowerCase().includes(q),
          )
        );
      });

    out.sort((a, b) => {
      let cmp = 0;
      if (sortBy === "lift") {
        cmp = (a.avgDelta ?? -999) - (b.avgDelta ?? -999);
      } else if (sortBy === "tokens") {
        cmp = (a.avgTokens ?? 999999) - (b.avgTokens ?? 999999);
      } else {
        cmp = a.skill.localeCompare(b.skill);
      }
      if (cmp === 0) cmp = a.skill.localeCompare(b.skill);
      return sortDesc ? -cmp : cmp;
    });
    return out;
  }, [snapshot.skills, snapshot.skill_tracks, snapshot.matrix, visibleModels, filterTrack, filterAction, q, sortBy, sortDesc, lang]);

  const verdictPills: Array<{ id: ActionFilter; label: string; count: number; dot?: string }> = [
    { id: "all", label: lang === "zh" ? "全部" : "All", count: providerCounts.total },
    { id: "keep", label: "Pass", count: providerCounts.keep, dot: "bg-good" },
    { id: "retire", label: "Retire", count: providerCounts.retire, dot: "bg-retire" },
    { id: "remove", label: "Block", count: providerCounts.remove, dot: "bg-bad" },
    { id: "review", label: "Review", count: providerCounts.review, dot: "bg-warn" },
  ];

  const SortIcon = sortDesc ? ArrowDown : ArrowUp;

  return (
    <div className="space-y-12">
      {/* Section 01: Full-Width Bidirectional Magpie Showcase */}
      <SkillGateStage
        snapshot={snapshot}
        lang={lang}
        perspective={perspective}
        activeSkill={activeSkill}
        activeModel={activeModel}
        filterProvider={filterProvider}
        canOperate={canOperate}
        onPerspectiveChange={onPerspectiveChange}
        onSelectSkill={onSelectSkill}
        onSelectModel={onSelectModel}
        onFilterProvider={onFilterProvider}
        onOpenReview={onOpenReview}
        onOpenJudge={onOpenJudge}
        onInspectCase={onInspectCase}
        onInspectSuite={onInspectSuite}
      />

      {/* Section 02: Ranked Skill Evaluation Leaderboard */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="font-display text-[22px] font-normal tracking-tight text-ink">
              {lang === "zh" ? "Skill 实证排行榜" : "Skill Evaluation Leaderboard"}
            </h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              {lang === "zh"
                ? "按所选 Provider 的跨模型平均 Lift 排序；点击任意模型芯片可立即联动上方 Gate（pp = 百分点）。"
                : "Ranked by cross-model average lift for the active provider; click any model chip to sync the Gate (pp = percentage points)."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {providerGroups.length > 1 && (
              <select
                value={filterProvider}
                onChange={(e) => onFilterProvider(e.target.value)}
                aria-label="Filter by model provider"
                className="rounded-full border border-border bg-surface px-3 py-1.5 font-mono text-[11px] font-medium text-ink focus:border-ink focus:outline-none"
              >
                <option value="all">
                  {lang === "zh"
                    ? `全部 Provider (${providerGroups.length})`
                    : `All Providers (${providerGroups.length})`}
                </option>
                {providerGroups.map((g) => (
                  <option key={g.providerId} value={g.providerId}>
                    {g.provider} ({g.models.length})
                  </option>
                ))}
              </select>
            )}

            <div className="relative w-44 sm:w-52">
              <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
              <input
                type="search"
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
                placeholder={lang === "zh" ? "搜索 Skill / Model…" : "Search skills, models…"}
                className="w-full rounded-full border border-border bg-surface py-1.5 pr-3 pl-8 text-xs text-ink placeholder:text-ink-subtle focus:border-ink focus:outline-none"
              />
            </div>
          </div>
        </div>

        {/* Unified Single Filter Strip: Borderless Track Tabs + Quiet Verdict Filter */}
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

        {/* Ranked Leaderboard Table */}
        {rows.length === 0 ? (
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
            <table className="w-full min-w-[740px] border-collapse text-left">
              <thead>
                <tr className="border-b border-border/80 font-mono text-[10.5px] font-medium tracking-wider text-ink-subtle uppercase">
                  <th className="w-14 py-3.5 pl-6">#</th>
                  <th className="py-3.5 pr-4">
                    <button
                      type="button"
                      onClick={() => toggleSort("name")}
                      className="inline-flex items-center gap-1 hover:text-ink"
                    >
                      <span>Skill</span>
                      {sortBy === "name" && <SortIcon className="h-3 w-3 text-ink" />}
                    </button>
                  </th>
                  <th className="w-[240px] px-4 py-3.5">
                    <button
                      type="button"
                      onClick={() => toggleSort("lift")}
                      className="inline-flex items-center gap-1 hover:text-ink"
                    >
                      <span>Avg Lift</span>
                      {sortBy === "lift" && <SortIcon className="h-3 w-3 text-ink" />}
                    </button>
                  </th>
                  <th className="px-4 py-3.5">Models</th>
                  <th className="w-[105px] px-4 py-3.5 text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort("tokens")}
                      className="inline-flex items-center justify-end gap-1 hover:text-ink"
                    >
                      <span>Tokens Δ</span>
                      {sortBy === "tokens" && <SortIcon className="h-3 w-3 text-ink" />}
                    </button>
                  </th>
                  <th className="w-[140px] py-3.5 pr-6 pl-4 text-right">
                    {lang === "zh" ? "跨代结论" : "Verdict"}
                  </th>
                </tr>
              </thead>

              <tbody className="divide-y divide-border/60">
                {rows.map((row, idx) => {
                  const isFocusedSkill = row.skill === activeSkill;
                  const liftPct = Math.max(0, Math.min(100, Math.abs(row.avgDelta ?? 0) * 100));
                  const hasBlock = row.modelCells.some((x) => x.cell.action === "remove");

                  return (
                    <tr
                      key={row.skill}
                      onClick={() => {
                        onSelectSkill(row.skill);
                        onPerspectiveChange("skill");
                      }}
                      className={`cursor-pointer transition-colors ${
                        isFocusedSkill ? "bg-canvas/90" : "hover:bg-canvas/45"
                      }`}
                    >
                      {/* Rank */}
                      <td className="py-4 pl-6 align-middle font-mono text-xs text-ink-subtle">
                        {String(idx + 1).padStart(2, "0")}
                      </td>

                      {/* Skill + Track */}
                      <td className="py-4 pr-4 align-middle">
                        <div className="flex items-center gap-2">
                          <span
                            className={`text-[13.5px] tracking-tight text-ink ${
                              isFocusedSkill ? "font-semibold" : "font-medium"
                            }`}
                          >
                            {row.skill}
                          </span>
                        </div>
                        <div className="mt-0.5">
                          <TrackBadge track={row.track} lang={lang} />
                        </div>
                      </td>

                      {/* Avg Lift Bar + Readout */}
                      <td className="px-4 py-4 align-middle">
                        <div className="flex items-center gap-3">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-2">
                            <div
                              className={`h-full rounded-full transition-all duration-500 ${
                                (row.avgDelta ?? 0) < 0
                                  ? "bg-bad"
                                  : hasBlock
                                    ? "bg-warn"
                                    : "bg-good"
                              }`}
                              style={{ width: `${liftPct}%` }}
                            />
                          </div>
                          <span
                            title={ppTooltip(lang)}
                            className={`w-[68px] shrink-0 text-right font-mono text-[13px] font-semibold ${
                              (row.avgDelta ?? 0) > 0
                                ? hasBlock
                                  ? "text-ink"
                                  : "text-good"
                                : (row.avgDelta ?? 0) < 0
                                  ? "text-bad"
                                  : "text-ink-subtle"
                            }`}
                          >
                            {fmtPp(row.avgDelta)}
                          </span>
                        </div>
                      </td>

                      {/* Per-Model Interactive Heat Chips Grouped by Provider */}
                      <td className="px-4 py-4 align-middle">
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                          {visibleGroups.map((group) => {
                            const groupCells = row.modelCells.filter((mc) =>
                              group.models.includes(mc.model),
                            );
                            if (!groupCells.length) return null;
                            return (
                              <div
                                key={group.providerId}
                                className="inline-flex items-center gap-1"
                              >
                                {visibleGroups.length > 1 && (
                                  <span className="mr-0.5 font-mono text-[9.5px] text-ink-subtle">
                                    {group.provider}
                                  </span>
                                )}
                                {groupCells.map(({ model, cell }) => {
                                  const selectedChip =
                                    row.skill === activeSkill && model === activeModel;
                                  const basePct = Math.round((cell.baseline_rate ?? 0) * 100);
                                  const enPct = Math.round((cell.enabled_rate ?? 0) * 100);
                                  return (
                                    <button
                                      key={model}
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        onSelectCell(row.skill, model, cell);
                                      }}
                                      title={`${group.provider} · ${model}: ${fmtPp(cell.target_delta)} (${basePct}% → ${enPct}%) · ${cell.action.toUpperCase()}`}
                                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[10.5px] font-semibold transition-transform hover:scale-[1.03] ${chipToneClass(cell)} ${
                                        selectedChip
                                          ? "ring-2 ring-ink ring-offset-1 ring-offset-surface"
                                          : ""
                                      }`}
                                    >
                                      <span>{shortModelChipLabel(model)}</span>
                                    </button>
                                  );
                                })}
                              </div>
                            );
                          })}
                        </div>
                      </td>

                      {/* Avg Token Overhead */}
                      <td className="px-4 py-4 text-right align-middle font-mono text-xs text-ink-muted">
                        {fmtDeltaNum(row.avgTokens, "tok")}
                      </td>

                      {/* Cross-Model Synthesis Verdict */}
                      <td className="py-4 pr-6 pl-4 text-right align-middle">
                        <span
                          className={`inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-[10.5px] font-semibold whitespace-nowrap ${row.verdict.cls}`}
                        >
                          {row.verdict.label}
                        </span>
                      </td>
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
