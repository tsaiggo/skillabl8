import { Plus, Scale, UserCheck } from "lucide-react";
import type { Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPp, t } from "../i18n";
import { ActionBadge, TrackBadge, TrackIcon } from "./Badges";

export type ActionFilter = "all" | "keep" | "retire" | "remove" | "review";

function matchesAction(action: string, filter: ActionFilter): boolean {
  if (filter === "all") return true;
  if (filter === "keep") return action === "keep" || action === "install";
  if (filter === "retire") return action === "retire";
  if (filter === "remove") return action === "remove";
  return action === "review" || action === "skip";
}

function cellTint(cell: MatrixCell): string {
  switch (cell.action) {
    case "keep":
    case "install":
      return "border-good/25 bg-good-soft/45 hover:border-good/60";
    case "retire":
      return "border-retire/25 bg-retire-soft/45 hover:border-retire/60";
    case "remove":
      return "border-bad/25 bg-bad-soft/45 hover:border-bad/60";
    default:
      return "border-warn/25 bg-warn-soft/45 hover:border-warn/60";
  }
}

export function MatrixView({
  snapshot,
  lang,
  query,
  filterTrack,
  filterAction,
  selectedKey,
  canOperate,
  onFilterTrack,
  onFilterAction,
  onSelectCell,
  onGoCheck,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  query: string;
  filterTrack: TrackId | "all";
  filterAction: ActionFilter;
  selectedKey: string | null;
  canOperate: boolean;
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

  const kpiCards: Array<{
    id: ActionFilter;
    label: string;
    value: number;
    tone: string;
  }> = [
    { id: "all", label: t(lang, "kpiEvaluated"), value: totalCells, tone: "text-ink" },
    { id: "keep", label: t(lang, "kpiKeep"), value: kpis.keep_cells, tone: "text-good" },
    { id: "retire", label: t(lang, "kpiRetire"), value: kpis.retire_cells, tone: "text-retire" },
    { id: "remove", label: t(lang, "kpiRemove"), value: kpis.remove_cells, tone: "text-bad" },
    { id: "review", label: t(lang, "kpiReview"), value: kpis.review_cells, tone: "text-warn" },
  ];

  return (
    <div className="space-y-6">
      {/* KPI Filter Strip */}
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {kpiCards.map((card) => {
          const active = filterAction === card.id;
          return (
            <button
              key={card.id}
              type="button"
              onClick={() => onFilterAction(card.id)}
              aria-pressed={active}
              className={`group rounded-xl border p-3.5 text-left transition-all ${
                active
                  ? "border-accent bg-surface ring-1 ring-accent"
                  : "border-border bg-surface hover:border-border-strong"
              }`}
            >
              <div className="text-xs font-medium text-ink-muted">{card.label}</div>
              <div className={`mt-1.5 font-mono text-2xl font-bold tracking-tight ${card.tone}`}>
                {card.value}
              </div>
            </button>
          );
        })}
      </section>

      {/* 6-Track Insight Cards */}
      {snapshot.track_summary.length > 0 && (
        <section className="space-y-2.5">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold tracking-tight text-ink">
                {t(lang, "tracksHeading")}
              </h2>
              <p className="text-xs text-ink-muted">{t(lang, "tracksSub")}</p>
            </div>
            {filterTrack !== "all" && (
              <button
                type="button"
                onClick={() => onFilterTrack("all")}
                className="rounded-lg border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-muted hover:border-border-strong hover:text-ink"
              >
                {t(lang, "allTracks")} ({snapshot.skills.length})
              </button>
            )}
          </div>
          <div className="track-strip grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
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
                  className={`rounded-xl border p-3.5 text-left transition-all ${
                    active
                      ? "border-accent bg-surface ring-1 ring-accent"
                      : "border-border bg-surface hover:border-border-strong"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-surface-2 text-ink">
                        <TrackIcon track={track.id} className="h-4 w-4" />
                      </span>
                      <div>
                        <div className="text-xs font-semibold text-ink">
                          {lang === "zh" ? meta.zh : meta.en}
                        </div>
                        <div className="text-[11px] text-ink-subtle">
                          {lang === "zh" ? meta.riskZh : meta.riskEn} · {track.skills_count}{" "}
                          {t(lang, "skillsUnit")}
                        </div>
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-[10px] uppercase tracking-wider text-ink-subtle">
                        {t(lang, "avgLift")}
                      </div>
                      <div
                        className={`font-mono text-sm font-bold ${
                          (track.avg_delta ?? 0) > 0
                            ? "text-good"
                            : (track.avg_delta ?? 0) < 0
                              ? "text-bad"
                              : "text-ink-muted"
                        }`}
                      >
                        {fmtPp(track.avg_delta)}
                      </div>
                    </div>
                  </div>
                  {/* Mini segmented verdict bar */}
                  <div className="mt-3 flex h-1.5 overflow-hidden rounded-full bg-surface-2">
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
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Skill x Model Matrix */}
      <section className="space-y-2.5">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-ink">
            {t(lang, "matrixHeading")}
          </h2>
          <p className="text-xs text-ink-muted">{t(lang, "matrixSub")}</p>
        </div>

        {!skills.length || !models.length ? (
          <div className="rounded-2xl border border-dashed border-border-strong bg-surface p-8 text-center">
            <h3 className="text-base font-semibold text-ink">{t(lang, "noResultsTitle")}</h3>
            <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-ink-muted">
              {t(lang, "noResultsDesc")}
            </p>
            {canOperate ? (
              <button
                type="button"
                onClick={onGoCheck}
                className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-xs font-medium text-surface hover:opacity-90"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, "startFirstCheck")}
              </button>
            ) : (
              <p className="mt-3 font-mono text-xs text-ink-subtle">{t(lang, "staticHint")}</p>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto rounded-2xl border border-border bg-surface shadow-xs">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-surface-2/50">
                  <th className="sticky left-0 z-10 min-w-[200px] bg-surface-2/95 px-4 py-3 font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-subtle backdrop-blur-xs">
                    Skill
                  </th>
                  {models.map((model) => (
                    <th
                      key={model}
                      className="min-w-[170px] px-3 py-3 font-mono text-[11px] font-semibold text-ink"
                    >
                      {model}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {skills.map((skill) => {
                  const track = snapshot.skill_tracks[skill] ?? "workflow";
                  return (
                    <tr key={skill} className="hover:bg-canvas/40">
                      <td className="sticky left-0 z-10 border-r border-border/60 bg-surface px-4 py-3 align-middle">
                        <div className="font-semibold text-ink">{skill}</div>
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
                              className="px-3 py-3 text-center font-mono text-xs text-ink-subtle"
                            >
                              —
                            </td>
                          );
                        }
                        const key = `${skill}::${model}`;
                        const selected = selectedKey === key;
                        const readPct =
                          cell.total_reads > 0
                            ? Math.round((100 * cell.verified_reads) / cell.total_reads)
                            : null;
                        return (
                          <td key={model} className="px-2.5 py-2.5 align-top">
                            <button
                              type="button"
                              onClick={() => onSelectCell(skill, model, cell)}
                              className={`w-full rounded-xl border p-2.5 text-left transition-all ${cellTint(
                                cell,
                              )} ${selected ? "ring-2 ring-accent" : ""}`}
                            >
                              <div className="flex items-center justify-between gap-1.5">
                                <ActionBadge action={cell.action} lang={lang} compact />
                                <span
                                  className={`font-mono text-xs font-bold ${
                                    (cell.target_delta ?? 0) > 0
                                      ? "text-good"
                                      : (cell.target_delta ?? 0) < 0
                                        ? "text-bad"
                                        : "text-ink-muted"
                                  }`}
                                >
                                  {fmtPp(cell.target_delta)}
                                </span>
                              </div>
                              <div className="mt-2 flex items-center justify-between gap-2 font-mono text-[10px] text-ink-muted">
                                <span>
                                  {readPct != null ? `${readPct}% read` : cell.effect}
                                </span>
                                <span className="inline-flex items-center gap-1">
                                  {cell.has_saved_review && (
                                    <span title="Human blind review">
                                      <UserCheck className="h-3 w-3 text-good" />
                                    </span>
                                  )}
                                  {cell.has_saved_judge && !cell.has_saved_review && (
                                    <span title="LLM Judge">
                                      <Scale className="h-3 w-3 text-accent" />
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
