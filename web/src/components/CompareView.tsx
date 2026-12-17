import { useEffect, useState } from "react";
import { ArrowRight, GitCompare } from "lucide-react";
import { apiFetch } from "../api";
import type { CompareCandidate, CompareReport, Language } from "../types";
import { fmtPct, fmtPp, t } from "../i18n";
import { ActionBadge } from "./Badges";

export function CompareView({
  live,
  candidates,
  precomputed,
  lang,
}: {
  live: boolean;
  candidates: CompareCandidate[];
  precomputed: CompareReport[];
  lang: Language;
}) {
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [report, setReport] = useState<CompareReport | null>(precomputed[0] ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const item = candidates[selectedIdx];
    if (!item) {
      setReport(null);
      return;
    }
    const cached = precomputed.find(
      (r) => r.v1_run_id === item.from_run && r.v2_run_id === item.to_run,
    );
    if (cached) {
      setReport(cached);
      setError("");
      return;
    }
    if (!live) {
      setReport(null);
      setError("This static export does not include that comparison pair.");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    void apiFetch<CompareReport>(
      `/api/compare?from_run=${encodeURIComponent(item.from_run)}&to_run=${encodeURIComponent(
        item.to_run,
      )}`,
    ).then((res) => {
      if (cancelled) return;
      setLoading(false);
      if (!res.ok) {
        setError(res.error || "Failed to load comparison.");
        setReport(null);
      } else {
        setReport(res.data);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [selectedIdx, candidates, precomputed, live]);

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-base font-semibold tracking-tight text-ink">
          {t(lang, "compareHeading")}
        </h2>
        <p className="text-xs text-ink-muted">{t(lang, "compareSub")}</p>
      </div>

      {!candidates.length ? (
        <div className="rounded-2xl border border-dashed border-border-strong bg-surface p-8 text-center">
          <GitCompare className="mx-auto h-7 w-7 text-ink-subtle" />
          <h3 className="mt-2 text-sm font-semibold text-ink">{t(lang, "compareEmpty")}</h3>
          <p className="mx-auto mt-1 max-w-md text-xs text-ink-muted">
            {t(lang, "compareEmptyDesc")}
          </p>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-surface p-3.5">
            <label className="flex flex-1 flex-wrap items-center gap-2 text-xs font-medium text-ink-muted">
              <span>{lang === "zh" ? "版本对比组" : "Version pair"}</span>
              <select
                value={selectedIdx}
                onChange={(e) => setSelectedIdx(Number(e.target.value))}
                className="min-w-[260px] flex-1 rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-ink"
              >
                {candidates.map((c, idx) => (
                  <option key={`${c.from_run}-${c.to_run}`} value={idx}>
                    {c.v1_skill} ({c.v1_sha256}) → {c.v2_skill} ({c.v2_sha256}) ·{" "}
                    {c.models.join(", ")}
                  </option>
                ))}
              </select>
            </label>
          </div>

          {error && (
            <div className="rounded-xl border border-bad/30 bg-bad-soft px-4 py-3 text-xs text-bad">
              {error}
            </div>
          )}

          {loading && (
            <div className="rounded-xl border border-border bg-surface p-6 text-center text-xs text-ink-muted">
              {lang === "zh" ? "正在计算版本差异…" : "Computing version diff…"}
            </div>
          )}

          {!loading && report && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-surface px-4 py-3">
                <div className="flex items-center gap-2 font-semibold text-ink">
                  <span>{report.v1_skill}</span>
                  <ArrowRight className="h-4 w-4 text-ink-subtle" />
                  <span>{report.v2_skill}</span>
                </div>
                <span className="rounded-full bg-surface-2 px-2.5 py-0.5 font-mono text-[11px] text-ink-muted">
                  {report.shared_baseline
                    ? t(lang, "sharedBaseline")
                    : t(lang, "separateBaseline")}
                </span>
              </div>

              {report.warnings.map((w, idx) => (
                <div
                  key={idx}
                  className="rounded-xl border border-warn/30 bg-warn-soft px-4 py-2.5 text-xs text-warn"
                >
                  {w}
                </div>
              ))}

              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {report.models.map((model) => {
                  const row = report.comparisons[model];
                  if (!row) return null;
                  return (
                    <div
                      key={model}
                      className="rounded-2xl border border-border bg-surface p-4 shadow-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="font-mono text-sm font-semibold text-ink">{model}</h3>
                        <ActionBadge action={row.action} lang={lang} />
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-ink-muted">{row.reason}</p>

                      <div className="mt-4 space-y-2.5">
                        {[
                          { label: "Baseline", rate: row.baseline_rate, cls: "bg-ink-subtle" },
                          { label: "v1", rate: row.v1_rate, cls: "bg-warn" },
                          { label: "v2", rate: row.v2_rate, cls: "bg-good" },
                        ].map((bar) => (
                          <div key={bar.label} className="grid grid-cols-[64px_1fr_56px] items-center gap-2 text-xs">
                            <span className="font-mono text-ink-muted">{bar.label}</span>
                            <div className="h-2.5 overflow-hidden rounded-full bg-surface-2">
                              <div
                                className={`h-full rounded-full ${bar.cls}`}
                                style={{ width: `${Math.max(0, Math.min(100, (bar.rate ?? 0) * 100))}%` }}
                              />
                            </div>
                            <span className="text-right font-mono font-semibold text-ink">
                              {fmtPct(bar.rate)}
                            </span>
                          </div>
                        ))}
                      </div>

                      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3 font-mono text-[11px] text-ink-muted">
                        <span>
                          v2 − v1:{" "}
                          <strong
                            className={
                              (row.v2_vs_v1_delta ?? 0) > 0
                                ? "text-good"
                                : (row.v2_vs_v1_delta ?? 0) < 0
                                  ? "text-bad"
                                  : "text-ink"
                            }
                          >
                            {fmtPp(row.v2_vs_v1_delta)}
                          </strong>
                        </span>
                        <span>
                          reads {fmtPct(row.read_rate_v1)} → {fmtPct(row.read_rate_v2)}
                        </span>
                      </div>

                      <div className="mt-3 flex flex-wrap gap-1.5 text-[11px]">
                        {row.improved_tasks.map((id) => (
                          <span
                            key={`imp-${id}`}
                            className="rounded-md bg-good-soft px-2 py-0.5 font-mono text-good"
                          >
                            +{id}
                          </span>
                        ))}
                        {row.regressed_tasks.map((id) => (
                          <span
                            key={`reg-${id}`}
                            className="rounded-md bg-bad-soft px-2 py-0.5 font-mono text-bad"
                          >
                            −{id}
                          </span>
                        ))}
                        {row.unchanged_tasks.length > 0 && (
                          <span className="rounded-md bg-surface-2 px-2 py-0.5 font-mono text-ink-subtle">
                            ={row.unchanged_tasks.length} {t(lang, "unchangedTasks")}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
