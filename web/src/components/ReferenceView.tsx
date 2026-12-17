import { CheckCircle2, KeyRound, Terminal, XCircle } from "lucide-react";
import type { BenchmarkSpec, EnvironmentStatus, Language, TrackSpec } from "../types";
import { TRACK_META, t } from "../i18n";
import { TrackBadge } from "./Badges";

export function ReferenceView({
  lang,
  environment,
  tracks,
  benchmarks,
}: {
  lang: Language;
  environment?: EnvironmentStatus;
  tracks: TrackSpec[];
  benchmarks: BenchmarkSpec[];
}) {
  return (
    <div className="space-y-6">
      {environment && (
        <section className="space-y-3">
          <div>
            <h2 className="text-base font-semibold tracking-tight text-ink">
              {t(lang, "envHeading")}
            </h2>
            <p className="text-xs text-ink-muted">{t(lang, "envSub")}</p>
          </div>
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
            {(
              [
                ["Codex CLI", environment.codex_cli, Terminal],
                ["Claude CLI", environment.claude_cli, Terminal],
                ["Chromium", environment.visual_browser, Terminal],
                [
                  environment.docker_version ? `Docker ${environment.docker_version}` : "Docker",
                  environment.docker_sandbox,
                  Terminal,
                ],
                ["Local Sandbox", environment.local_sandbox, Terminal],
              ] as const
            ).map(([label, ok, Icon]) => (
              <div
                key={label}
                className="flex items-center justify-between rounded-xl border border-border bg-surface px-3.5 py-3"
              >
                <div className="flex items-center gap-2 text-xs font-medium text-ink">
                  <Icon className="h-3.5 w-3.5 text-ink-subtle" />
                  <span>{label}</span>
                </div>
                {ok ? (
                  <CheckCircle2 className="h-4 w-4 text-good" />
                ) : (
                  <XCircle className="h-4 w-4 text-ink-subtle/60" />
                )}
              </div>
            ))}
          </div>

          {environment.credentials && (
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              {(
                [
                  ["CODEX_API_KEY", environment.credentials.codex_api_key],
                  ["ANTHROPIC_API_KEY", environment.credentials.anthropic_api_key],
                  ["GEMINI_API_KEY", environment.credentials.gemini_api_key],
                  ["SKILLABL8 / OPENAI KEY", environment.credentials.compat_api_key],
                ] as const
              ).map(([envName, set]) => (
                <div
                  key={envName}
                  className="flex items-center justify-between rounded-xl border border-border bg-surface px-3.5 py-2.5"
                >
                  <div className="flex items-center gap-1.5 font-mono text-[11px] text-ink">
                    <KeyRound className="h-3.5 w-3.5 text-ink-subtle" />
                    <span>{envName}</span>
                  </div>
                  <span
                    className={`rounded-md px-2 py-0.5 font-mono text-[10px] font-semibold ${
                      set ? "bg-good-soft text-good" : "bg-surface-2 text-ink-subtle"
                    }`}
                  >
                    {set ? t(lang, "ready") : t(lang, "unavailable")}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Six Tracks Table */}
      <section className="space-y-2.5">
        <h2 className="text-sm font-semibold tracking-tight text-ink">
          {t(lang, "tracksRefHeading")}
        </h2>
        <div className="overflow-x-auto rounded-2xl border border-border bg-surface shadow-xs">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-border bg-surface-2/50 font-mono text-[11px] uppercase tracking-wider text-ink-subtle">
              <tr>
                <th className="px-4 py-3">Track</th>
                <th className="px-3 py-3">{lang === "zh" ? "评测重点" : "What it measures"}</th>
                <th className="px-3 py-3">{lang === "zh" ? "内化速度" : "Internalization"}</th>
                <th className="px-3 py-3">{lang === "zh" ? "推荐判分层" : "Graders"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {tracks.map((tr) => {
                const meta = TRACK_META[tr.id];
                return (
                  <tr key={tr.id} className="hover:bg-canvas/50">
                    <td className="px-4 py-3">
                      <TrackBadge track={tr.id} lang={lang} />
                      <div className="mt-0.5 font-mono text-[10px] text-ink-subtle">{tr.id}</div>
                    </td>
                    <td className="px-3 py-3 text-ink-muted">{tr.description}</td>
                    <td className="px-3 py-3 font-mono text-ink">
                      {lang === "zh" ? meta.riskZh : tr.internalization_risk}
                    </td>
                    <td className="px-3 py-3 font-mono text-ink-muted">
                      {tr.recommended_evaluators.join(", ")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Shared Benchmark Packs */}
      <section className="space-y-2.5">
        <h2 className="text-sm font-semibold tracking-tight text-ink">
          {t(lang, "packsRefHeading")}
        </h2>
        <div className="overflow-x-auto rounded-2xl border border-border bg-surface shadow-xs">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-border bg-surface-2/50 font-mono text-[11px] uppercase tracking-wider text-ink-subtle">
              <tr>
                <th className="px-4 py-3">Pack</th>
                <th className="px-3 py-3">Track</th>
                <th className="px-3 py-3">Targets</th>
                <th className="px-3 py-3">Controls</th>
                <th className="px-3 py-3">Graders</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {benchmarks.map((b) => (
                <tr key={b.id} className="hover:bg-canvas/50">
                  <td className="px-4 py-3 font-mono font-semibold text-ink">{b.id}</td>
                  <td className="px-3 py-3">
                    <TrackBadge track={b.track ?? "workflow"} lang={lang} />
                  </td>
                  <td className="px-3 py-3 font-mono text-ink-muted">{b.targets}</td>
                  <td className="px-3 py-3 font-mono text-ink-muted">{b.controls}</td>
                  <td className="px-3 py-3 font-mono text-ink-muted">
                    {(b.evaluators || []).join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
