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
  onInspectCase,
}: {
  live: boolean;
  candidates: CompareCandidate[];
  precomputed: CompareReport[];
  lang: Language;
  onInspectCase?: (runId: string, model: string, taskId: string) => void;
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

  if (!candidates.length) {
    return (
      <div className="rounded-xl border border-dashed border-border-strong bg-surface p-10 text-center">
        <GitCompare className="mx-auto h-6 w-6 text-ink-subtle" />
        <h3 className="mt-2.5 text-sm font-semibold text-ink">{t(lang, "compareEmpty")}</h3>
        <p className="mx-auto mt-1 max-w-md text-xs text-ink-muted">
          {t(lang, "compareEmptyDesc")}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3">
        <label className="flex flex-1 flex-wrap items-center gap-2.5 text-xs text-ink-muted">
          <span className="font-medium">{lang === "zh" ? "版本对" : "Pair"}</span>
          <select
            value={selectedIdx}
            onChange={(e) => setSelectedIdx(Number(e.target.value))}
            className="min-w-[260px] flex-1 rounded-lg border border-border bg-canvas px-3 py-1.5 font-mono text-xs text-ink"
          >
            {candidates.map((c, idx) => (
              <option key={`${c.from_run}-${c.to_run}`} value={idx}>
                {c.v1_skill} ({c.v1_sha256}) → {c.v2_skill} ({c.v2_sha256}) ·{" "}
                {c.models.join(", ")}
              </option>
            ))}
          </select>
        </label>
        {report && (
          <span className="rounded-md border border-border bg-elevated px-2.5 py-1 font-mono text-[10.5px] text-ink-muted">
            {report.shared_baseline ? t(lang, "sharedBaseline") : t(lang, "separateBaseline")}
          </span>
        )}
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
        <div className="overflow-hidden rounded-xl border border-border bg-surface">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-elevated/50 px-5 py-3">
            <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink">
              <span>{report.v1_skill}</span>
              <span className="rounded bg-canvas px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-ink-muted ring-1 ring-border">
                v1 · {candidates[selectedIdx]?.v1_sha256 ?? report.v1_run_id.slice(0, 8)}
              </span>
              <ArrowRight className="h-3.5 w-3.5 text-ink-subtle" />
              {report.v2_skill !== report.v1_skill && <span>{report.v2_skill}</span>}
              <span className="rounded bg-good-soft px-1.5 py-0.5 font-mono text-[10.5px] font-semibold text-good ring-1 ring-good/25">
                v2 · {candidates[selectedIdx]?.v2_sha256 ?? report.v2_run_id.slice(0, 8)}
              </span>
            </div>
            <span className="font-mono text-[11px] text-ink-subtle">
              {report.models.length} models
            </span>
          </div>

          {report.warnings.map((w, idx) => (
            <div
              key={idx}
              className="border-b border-border bg-warn-wash px-5 py-2 text-xs text-warn"
            >
              {w}
            </div>
          ))}

          <div className="grid grid-cols-1 divide-y divide-border lg:grid-cols-3 lg:divide-x lg:divide-y-0">
            {report.models.map((model) => {
              const row = report.comparisons[model];
              if (!row) return null;
              return (
                <div key={model} className="flex flex-col justify-between p-5">
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="font-mono text-sm font-semibold text-ink">{model}</h3>
                      <ActionBadge action={row.action} lang={lang} compact />
                    </div>
                    <p className="mt-2 text-xs leading-relaxed text-ink-muted">{row.reason}</p>

                    <div className="mt-4 space-y-2.5">
                      {[
                        { label: "Base", rate: row.baseline_rate, cls: "bg-ink-subtle" },
                        { label: "v1", rate: row.v1_rate, cls: "bg-warn" },
                        { label: "v2", rate: row.v2_rate, cls: "bg-good" },
                      ].map((bar) => (
                        <div
                          key={bar.label}
                          className="grid grid-cols-[40px_1fr_48px] items-center gap-2 text-xs"
                        >
                          <span className="font-mono text-[11px] text-ink-subtle">{bar.label}</span>
                          <div className="h-1.5 overflow-hidden rounded-full bg-surface-2">
                            <div
                              className={`h-full rounded-full ${bar.cls}`}
                              style={{
                                width: `${Math.max(0, Math.min(100, (bar.rate ?? 0) * 100))}%`,
                              }}
                            />
                          </div>
                          <span className="text-right font-mono text-[11px] font-semibold text-ink">
                            {fmtPct(bar.rate)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="mt-5 space-y-2.5 border-t border-border pt-3">
                    <div className="flex items-center justify-between font-mono text-[11px] text-ink-muted">
                      <span>
                        v2 − v1{" "}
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
                      <span className="text-ink-subtle">
                        read {fmtPct(row.read_rate_v1)}→{fmtPct(row.read_rate_v2)}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1 font-mono text-[10px]">
                      {row.improved_tasks.map((id) => (
                        <button
                          key={`imp-${id}`}
                          type="button"
                          onClick={() => onInspectCase?.(report.v2_run_id, model, id)}
                          className="rounded border border-good/25 bg-good-soft px-1.5 py-0.5 text-good transition-opacity hover:opacity-80"
                          title={lang === "zh" ? "点击查看 v2 案例对比" : "Inspect v2 case diff"}
                        >
                          +{id}
                        </button>
                      ))}
                      {row.regressed_tasks.map((id) => (
                        <button
                          key={`reg-${id}`}
                          type="button"
                          onClick={() => onInspectCase?.(report.v2_run_id, model, id)}
                          className="rounded border border-bad/25 bg-bad-soft px-1.5 py-0.5 text-bad transition-opacity hover:opacity-80"
                          title={lang === "zh" ? "点击查看 v2 案例对比" : "Inspect v2 case diff"}
                        >
                          −{id}
                        </button>
                      ))}
                      {row.unchanged_tasks.length > 0 && (
                        <span className="rounded bg-surface-2 px-1.5 py-0.5 text-ink-subtle">
                          ={row.unchanged_tasks.length}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
