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
        <section className="space-y-2.5">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
              {t(lang, "envHeading")}
            </h2>
            <p className="mt-0.5 text-[11px] text-ink-subtle">{t(lang, "envSub")}</p>
          </div>
          <div className="panel-sheen overflow-hidden rounded-xl border border-border bg-surface">
            <div className="grid grid-cols-2 divide-x divide-y divide-border sm:grid-cols-5 sm:divide-y-0">
              {(
                [
                  ["Codex CLI", environment.codex_cli],
                  ["Claude CLI", environment.claude_cli],
                  ["Chromium", environment.visual_browser],
                  [
                    environment.docker_version ? `Docker ${environment.docker_version}` : "Docker",
                    environment.docker_sandbox,
                  ],
                  ["Local Sandbox", environment.local_sandbox],
                ] as const
              ).map(([label, ok]) => (
                <div key={label} className="flex items-center justify-between px-4 py-3 text-xs">
                  <span className="font-medium text-ink">{label}</span>
                  <span
                    className={`h-2 w-2 rounded-full ${ok ? "bg-good" : "bg-border-strong"}`}
                    title={ok ? t(lang, "ready") : t(lang, "unavailable")}
                  />
                </div>
              ))}
            </div>
            {environment.credentials && (
              <div className="grid grid-cols-2 divide-x divide-y divide-border border-t border-border bg-elevated/35 sm:grid-cols-4 sm:divide-y-0">
                {(
                  [
                    ["CODEX_API_KEY", environment.credentials.codex_api_key],
                    ["ANTHROPIC_API_KEY", environment.credentials.anthropic_api_key],
                    ["GEMINI_API_KEY", environment.credentials.gemini_api_key],
                    ["SKILLABL8 / OPENAI KEY", environment.credentials.compat_api_key],
                  ] as const
                ).map(([envName, set]) => (
                  <div key={envName} className="flex items-center justify-between px-4 py-2.5">
                    <span className="font-mono text-[10.5px] text-ink-muted">{envName}</span>
                    <span
                      className={`font-mono text-[10px] font-semibold ${
                        set ? "text-good" : "text-ink-subtle"
                      }`}
                    >
                      {set ? t(lang, "ready") : t(lang, "unavailable")}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      )}

      {/* Six Tracks Table */}
      <section className="space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
          {t(lang, "tracksRefHeading")}
        </h2>
        <div className="panel-sheen overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-border bg-elevated/60 font-mono text-[10.5px] uppercase tracking-wider text-ink-subtle">
              <tr>
                <th className="px-4 py-2.5">Track</th>
                <th className="px-3 py-2.5">{lang === "zh" ? "评测重点" : "What it measures"}</th>
                <th className="px-3 py-2.5">{lang === "zh" ? "内化速度" : "Internalization"}</th>
                <th className="px-4 py-2.5">{lang === "zh" ? "推荐判分层" : "Graders"}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {tracks.map((tr) => {
                const meta = TRACK_META[tr.id];
                return (
                  <tr key={tr.id} className="hover:bg-elevated/40">
                    <td className="px-4 py-3">
                      <TrackBadge track={tr.id} lang={lang} />
                      <div className="mt-0.5 font-mono text-[10px] text-ink-subtle">{tr.id}</div>
                    </td>
                    <td className="px-3 py-3 text-ink-muted">{tr.description}</td>
                    <td className="px-3 py-3 font-mono text-[11px] text-ink">
                      {lang === "zh" ? meta.riskZh : tr.internalization_risk}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-ink-subtle">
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
      <section className="space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
          {t(lang, "packsRefHeading")}
        </h2>
        <div className="panel-sheen overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="border-b border-border bg-elevated/60 font-mono text-[10.5px] uppercase tracking-wider text-ink-subtle">
              <tr>
                <th className="px-4 py-2.5">Pack</th>
                <th className="px-3 py-2.5">Track</th>
                <th className="px-3 py-2.5">Targets</th>
                <th className="px-3 py-2.5">Controls</th>
                <th className="px-4 py-2.5">Graders</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {benchmarks.map((b) => (
                <tr key={b.id} className="hover:bg-elevated/40">
                  <td className="px-4 py-2.5 font-mono font-semibold text-ink">{b.id}</td>
                  <td className="px-3 py-2.5">
                    <TrackBadge track={b.track ?? "workflow"} lang={lang} />
                  </td>
                  <td className="px-3 py-2.5 font-mono text-ink-muted">{b.targets}</td>
                  <td className="px-3 py-2.5 font-mono text-ink-muted">{b.controls}</td>
                  <td className="px-4 py-2.5 font-mono text-ink-subtle">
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
