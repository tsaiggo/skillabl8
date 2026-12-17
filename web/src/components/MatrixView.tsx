import { FlaskConical, Plus, Scale, Search, UserCheck } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPct, fmtPp, t } from "../i18n";
import { ActionDot, TrackBadge, TrackIcon, actionTone } from "./Badges";
import { SkillGateStage } from "./SkillGateStage";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
}

function shortRisk(risk: string, lang: Language): string {
  if (lang === "en") {
    return risk === "very_slow" ? "Very slow" : risk[0].toUpperCase() + risk.slice(1);
  }
  switch (risk) {
    case "fast":
      return "快内化";
    case "medium":
      return "中内化";
    case "slow":
      return "慢内化";
    case "very_slow":
      return "极慢内化";
    default:
      return "分化";
  }
}

export function MatrixView({
  snapshot,
  lang,
  query,
  onQueryChange,
  filterTrack,
  filterAction,
  selectedKey,
  canOperate,
  isLanLocked,
  onFilterTrack,
  onFilterAction,
  onSelectCell,
  onGoCheck,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  query: string;
  onQueryChange: (q: string) => void;
  filterTrack: TrackId | "all";
  filterAction: ActionFilter;
  selectedKey: string | null;
  canOperate: boolean;
  isLanLocked: boolean;
  onFilterTrack: (track: TrackId | "all") => void;
  onFilterAction: (action: ActionFilter) => void;
  onSelectCell: (skill: string, model: string, cell: MatrixCell) => void;
  onGoCheck: () => void;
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
    { id: "keep", label: lang === "zh" ? "放行保留" : "Keep", count: kpis.keep_cells, dot: "bg-good" },
    {
      id: "retire",
      label: lang === "zh" ? "已内化退役" : "Retire",
      count: kpis.retire_cells,
      dot: "bg-retire",
    },
    { id: "remove", label: lang === "zh" ? "拦截移除" : "Remove", count: kpis.remove_cells, dot: "bg-bad" },
    { id: "review", label: lang === "zh" ? "待复核" : "Review", count: kpis.review_cells, dot: "bg-warn" },
  ];

  return (
    <div className="space-y-10">
      {/* Editorial Hero Header (Magpie-inspired clarity & typography) */}
      <section className="flex flex-col justify-between gap-5 md:flex-row md:items-end">
        <div className="max-w-2xl space-y-2">
          <div className="inline-flex items-center gap-2 font-mono text-[11px] font-semibold uppercase tracking-widest text-good">
            <span>SKILL ABLATION GATE</span>
            <span className="text-ink-subtle">·</span>
            <span className="text-ink-subtle">
              {kpis.skills_count} SKILLS × {kpis.models_count} MODELS
            </span>
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-[34px] sm:leading-[1.12]">
            {lang === "zh" ? (
              <>
                哪个 Skill 值得路由到哪个模型？
                <span className="text-ink-muted"> 过一遍消融闸门就知道。</span>
              </>
            ) : (
              <>
                Which skills still earn their place?
                <span className="text-ink-muted"> Test every route before loading.</span>
              </>
            )}
          </h1>
          <p className="text-[13.5px] leading-relaxed text-ink-muted">
            {lang === "zh"
              ? "每一条链路都基于真实 Baseline vs Enabled 隔离对照与读取校验：有显著增益才放行，已被新模型内化则建议退役，触发退化直接拦截。"
              : "Every link reflects verified Baseline vs Enabled ablation trials: proven gains route through, internalized skills retire cleanly, regressions are blocked at the gate."}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          {canOperate ? (
            <button
              type="button"
              onClick={onGoCheck}
              className="inline-flex items-center gap-2 rounded-xl bg-ink px-4 py-2.5 text-xs font-semibold text-surface transition-opacity hover:opacity-88"
            >
              <FlaskConical className="h-3.5 w-3.5" />
              <span>{lang === "zh" ? "发起新评测" : "Run a Check"}</span>
            </button>
          ) : isLanLocked ? (
            <div className="flex items-center gap-3 rounded-xl border border-border bg-surface px-4 py-2.5 font-mono text-xs">
              <span className="text-good">
                <strong>{kpis.keep_cells}</strong> {lang === "zh" ? "保留" : "keep"}
              </span>
              <span className="text-border-strong">/</span>
              <span className="text-retire">
                <strong>{kpis.retire_cells}</strong> {lang === "zh" ? "退役" : "retire"}
              </span>
              <span className="text-border-strong">/</span>
              <span className="text-bad">
                <strong>{kpis.remove_cells}</strong> {lang === "zh" ? "移除" : "remove"}
              </span>
            </div>
          ) : null}
        </div>
      </section>

      {/* THE SHOWPIECE: Magpie-style Interactive Skill -> Gate -> Model Animated Pipeline */}
      <SkillGateStage snapshot={snapshot} lang={lang} onSelectCell={onSelectCell} />

      {/* Section 2: Six-Track Internalization Observatory */}
      {snapshot.track_summary.length > 0 && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <p className="font-mono text-[10.5px] font-semibold uppercase tracking-widest text-ink-subtle">
                {lang === "zh" ? "SIX TRACKS · 内化速率分轨" : "SIX EVALUATION TRACKS"}
              </p>
              <h2 className="mt-0.5 text-lg font-bold tracking-tight text-ink">
                {lang === "zh" ? "六大能力赛道真实增益" : "Lift across six capability tracks"}
              </h2>
            </div>
            {filterTrack !== "all" && (
              <button
                type="button"
                onClick={() => onFilterTrack("all")}
                className="font-mono text-xs text-good hover:underline"
              >
                {t(lang, "allTracks")} ({snapshot.skills.length})
              </button>
            )}
          </div>

          <div className="track-strip panel-sheen grid grid-cols-2 divide-x divide-y divide-border overflow-hidden rounded-2xl border border-border bg-surface sm:grid-cols-3 lg:grid-cols-6 lg:divide-y-0">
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
                  className={`relative flex flex-col justify-between px-4 py-3.5 text-left transition-colors ${
                    active ? "bg-elevated" : "hover:bg-elevated/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink">
                      <TrackIcon
                        track={track.id}
                        className={`h-3.5 w-3.5 ${active ? "text-good" : "text-ink-subtle"}`}
                      />
                      <span>{lang === "zh" ? meta.shortZh : meta.shortEn}</span>
                    </span>
                    <span className="font-mono text-[10px] text-ink-subtle">
                      {track.skills_count}
                    </span>
                  </div>

                  <div className="mt-2.5 flex items-baseline justify-between gap-1">
                    <span
                      className={`font-mono text-base font-bold tracking-tight ${
                        (track.avg_delta ?? 0) > 0
                          ? "text-good"
                          : (track.avg_delta ?? 0) < 0
                            ? "text-bad"
                            : "text-ink-muted"
                      }`}
                    >
                      {fmtPp(track.avg_delta)}
                    </span>
                    <span className="text-[10px] text-ink-subtle">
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
                  {active && <span className="absolute inset-x-0 top-0 h-[2px] bg-good" />}
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Section 3: Full Skill x Model Heatmap Matrix */}
      <section className="space-y-3.5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="font-mono text-[10.5px] font-semibold uppercase tracking-widest text-ink-subtle">
              DECISION MATRIX
            </p>
            <h2 className="mt-0.5 text-lg font-bold tracking-tight text-ink">
              {t(lang, "matrixHeading")}
            </h2>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Compact segmented verdict filter */}
            <div className="flex flex-wrap items-center gap-1 rounded-xl border border-border bg-elevated p-1">
              {verdictPills.map((p) => {
                const active = filterAction === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => onFilterAction(p.id)}
                    aria-pressed={active}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs transition-all ${
                      active
                        ? "bg-surface font-semibold text-ink shadow-[0_0_0_1px_var(--sb-border)]"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    {p.dot && <span className={`h-1.5 w-1.5 rounded-full ${p.dot}`} />}
                    <span>{p.label}</span>
                    <span className="font-mono text-[10.5px] text-ink-subtle">{p.count}</span>
                  </button>
                );
              })}
            </div>

            {/* Search input scoped right beside matrix controls */}
            <div className="relative w-48 sm:w-56">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
              <input
                type="search"
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
                placeholder={t(lang, "searchPlaceholder")}
                className="w-full rounded-xl border border-border bg-surface py-1.5 pr-2.5 pl-8 text-xs text-ink placeholder:text-ink-subtle focus:border-border-strong focus:outline-none"
              />
            </div>
          </div>
        </div>

        {!skills.length || !models.length ? (
          <div className="rounded-2xl border border-dashed border-border-strong bg-surface p-10 text-center">
            <h3 className="text-sm font-semibold text-ink">{t(lang, "noResultsTitle")}</h3>
            <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-ink-muted">
              {t(lang, "noResultsDesc")}
            </p>
            {canOperate ? (
              <button
                type="button"
                onClick={onGoCheck}
                className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-good px-4 py-2 text-xs font-semibold text-black hover:opacity-90"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, "startFirstCheck")}
              </button>
            ) : (
              <p className="mt-3 font-mono text-xs text-ink-subtle">{t(lang, "staticHint")}</p>
            )}
          </div>
        ) : (
          <div className="panel-sheen overflow-x-auto rounded-2xl border border-border bg-surface">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-border bg-elevated/60">
                  <th className="sticky left-0 z-10 w-[230px] min-w-[200px] border-r border-border bg-elevated/95 px-4 py-3 font-mono text-[11px] font-medium uppercase tracking-wider text-ink-subtle backdrop-blur-xs">
                    Skill · {skills.length}
                  </th>
                  {models.map((model) => {
                    const avg = modelAvgDelta(model);
                    return (
                      <th
                        key={model}
                        className="min-w-[195px] border-r border-border px-4 py-3 last:border-r-0"
                      >
                        <div className="flex items-baseline justify-between gap-2">
                          <span className="font-mono text-xs font-semibold text-ink">{model}</span>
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
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {skills.map((skill) => {
                  const track = snapshot.skill_tracks[skill] ?? "workflow";
                  return (
                    <tr key={skill} className="group/row">
                      <td className="sticky left-0 z-10 border-r border-border bg-surface px-4 py-3.5 align-middle group-hover/row:bg-elevated/40">
                        <div className="text-[13px] font-semibold tracking-tight text-ink">
                          {skill}
                        </div>
                        <div className="mt-1">
                          <TrackBadge track={track} lang={lang} />
                        </div>
                      </td>
                      {models.map((model) => {
                        const cell = snapshot.matrix[skill]?.[model];
                        if (!cell || !matchesAction(cell.action, filterAction)) {
                          return (
                            <td
                              key={model}
                              className="border-r border-border px-4 py-3.5 text-center font-mono text-xs text-ink-subtle/50 last:border-r-0"
                            >
                              —
                            </td>
                          );
                        }
                        const key = `${skill}::${model}`;
                        const selected = selectedKey === key;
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
                              className={`relative block h-full w-full px-4 py-3.5 text-left transition-colors ${tone.wash} ${
                                selected
                                  ? "ring-2 ring-inset ring-good"
                                  : "focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-good focus-visible:outline-none"
                              }`}
                            >
                              <div className="flex items-baseline justify-between gap-2">
                                <span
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

                              <div className="mt-2.5 flex items-center gap-2">
                                <div className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-surface-2/90">
                                  <div
                                    className={`absolute inset-y-0 left-0 rounded-full opacity-85 ${tone.bar}`}
                                    style={{ width: `${enW}%` }}
                                  />
                                  <span
                                    className="absolute top-0 bottom-0 w-[2px] bg-ink/80"
                                    style={{ left: `calc(${baseW}% - 1px)` }}
                                    title={`Baseline ${fmtPct(cell.baseline_rate)}`}
                                  />
                                </div>
                                <span className="shrink-0 font-mono text-[10px] text-ink-muted">
                                  {cell.baseline_rate != null ? Math.round(baseW) : "—"}→
                                  {cell.enabled_rate != null ? Math.round(enW) : "—"}%
                                </span>
                              </div>

                              <div className="mt-2 flex items-center justify-between gap-2 font-mono text-[10px] text-ink-subtle">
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
  );
}
