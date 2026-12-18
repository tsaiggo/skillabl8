import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BookMarked,
  CheckCircle2,
  FlaskConical,
  Loader2,
  Play,
  Plus,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { apiFetch } from "../api";
import type {
  ActiveCheckJob,
  BenchmarkSpec,
  CheckPreview,
  EnvironmentStatus,
  InstalledSkill,
  Language,
  TrackId,
  WorkbenchConfig,
} from "../types";
import { TRACK_META, t } from "../i18n";
import { PROVIDER_QUICK_MODELS } from "../modelMeta";
import { TrackBadge } from "./Badges";

type CheckSource = "benchmark" | "author" | "universal";

export function CheckStudioView({
  lang,
  benchmarks,
  environment,
  config,
  query,
  onCompleted,
}: {
  lang: Language;
  benchmarks: BenchmarkSpec[];
  environment?: EnvironmentStatus;
  config: WorkbenchConfig;
  query: string;
  onCompleted: (skill: string | null, firstModel: string | null) => Promise<void>;
}) {
  const [skills, setSkills] = useState<InstalledSkill[] | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [skillTrack, setSkillTrack] = useState<TrackId | "all">("all");
  const [selectedSkillPath, setSelectedSkillPath] = useState("");

  const [source, setSource] = useState<CheckSource>("benchmark");
  const [benchmark, setBenchmark] = useState("auto");
  const [agent, setAgent] = useState<"codex" | "claude" | "api">(config.default_agent);
  const [provider, setProvider] = useState(config.default_provider);
  const [baseUrl, setBaseUrl] = useState(config.default_base_url);
  const [models, setModels] = useState<string[]>(config.default_models.slice(0, 4));
  const [quickProvider, setQuickProvider] = useState<string>(PROVIDER_QUICK_MODELS[0].providerId);
  const [modelDraft, setModelDraft] = useState("");
  const [runs, setRuns] = useState(config.default_runs || 1);
  const [retries, setRetries] = useState(config.default_retries ?? 2);
  const [generatorModel, setGeneratorModel] = useState(config.default_generator_model);
  const [universalCases, setUniversalCases] = useState(8);
  const [modality, setModality] = useState<"auto" | "text" | "visual">("auto");
  const [allowExternal, setAllowExternal] = useState(false);

  const [preview, setPreview] = useState<CheckPreview | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const [job, setJob] = useState<ActiveCheckJob | null>(null);

  const previewSeq = useRef(0);
  const pollTimer = useRef<number | null>(null);

  const selectedSkill = useMemo(
    () => skills?.find((s) => s.path === selectedSkillPath) ?? null,
    [skills, selectedSkillPath],
  );

  // Initial load of installed skills + any running check job
  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      apiFetch<{ skills: InstalledSkill[]; warnings: string[] }>("/api/skills"),
      apiFetch<ActiveCheckJob>("/api/runs/active"),
    ]).then(([skRes, jobRes]) => {
      if (cancelled) return;
      if (skRes.ok) {
        setSkills(skRes.data.skills || []);
        setWarnings(skRes.data.warnings || []);
      } else {
        setSkills([]);
        setError(skRes.error || "Could not scan installed skills.");
      }
      if (jobRes.ok && jobRes.data.state !== "idle") {
        setJob(jobRes.data);
      }
    });
    return () => {
      cancelled = true;
      if (pollTimer.current) window.clearTimeout(pollTimer.current);
    };
  }, []);

  // Poll while a job is running
  useEffect(() => {
    if (!job || job.state !== "running") return;
    pollTimer.current = window.setTimeout(async () => {
      const res = await apiFetch<ActiveCheckJob>("/api/runs/active");
      if (!res.ok) return;
      setJob(res.data);
      if (res.data.state === "complete" || res.data.state === "cancelled") {
        await onCompleted(res.data.skill, res.data.models[0] ?? models[0] ?? null);
      }
    }, 700);
    return () => {
      if (pollTimer.current) window.clearTimeout(pollTimer.current);
    };
  }, [job, models, onCompleted]);

  // Auto-refresh free preview whenever plan parameters change
  useEffect(() => {
    if (!selectedSkillPath) {
      setPreview(null);
      return;
    }
    const seq = ++previewSeq.current;
    void apiFetch<CheckPreview>("/api/runs/preview", {
      method: "POST",
      body: {
        skill: selectedSkillPath,
        source,
        benchmark,
        models,
        runs,
        generator_model: generatorModel,
        universal_cases: universalCases,
        modality,
        allow_external: allowExternal,
      },
    }).then((res) => {
      if (seq !== previewSeq.current) return;
      if (!res.ok) {
        setPreview(null);
        setError(res.error || "Could not build preview.");
      } else {
        setError("");
        setPreview((prev) => {
          if (prev && prev.trials !== res.data.trials) setConfirm(false);
          return res.data;
        });
      }
    });
  }, [
    selectedSkillPath,
    source,
    benchmark,
    models,
    runs,
    generatorModel,
    universalCases,
    modality,
    allowExternal,
  ]);

  const filteredSkills = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (skills || []).filter((s) => {
      if (skillTrack !== "all" && s.track !== skillTrack) return false;
      if (!q) return true;
      return s.name.toLowerCase().includes(q) || s.description.toLowerCase().includes(q);
    });
  }, [skills, skillTrack, query]);

  const trackCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const s of skills || []) counts[s.track] = (counts[s.track] || 0) + 1;
    return counts;
  }, [skills]);

  function selectSkill(skill: InstalledSkill) {
    setSelectedSkillPath(skill.path);
    setConfirm(false);
    setAllowExternal(false);
    setBenchmark("auto");
    // Smartly pick the best default evaluation source for this skill!
    if (skill.matched_packs.length > 0) setSource("benchmark");
    else if (skill.author_evals_count > 0) setSource("author");
    else setSource("universal");
  }

  function addModel(raw?: string) {
    const val = (raw ?? modelDraft).trim();
    if (!raw) setModelDraft("");
    if (!val || val.startsWith("-") || models.includes(val)) return;
    if (models.length >= 4) {
      setError(lang === "zh" ? "单次最多同时测试 4 个模型。" : "At most 4 models per check.");
      return;
    }
    setModels([...models, val]);
    setConfirm(false);
  }

  function toggleFavoriteModel(m: string) {
    if (models.includes(m)) {
      setModels(models.filter((x) => x !== m));
      setConfirm(false);
    } else {
      addModel(m);
    }
  }

  async function handleStart() {
    if (!preview || !preview.ready || !confirm) return;
    setError("");
    const res = await apiFetch<ActiveCheckJob>("/api/runs", {
      method: "POST",
      body: {
        skill: selectedSkillPath,
        source,
        benchmark,
        models,
        runs,
        retries,
        agent,
        provider,
        base_url: baseUrl,
        generator_model: generatorModel,
        universal_cases: universalCases,
        modality,
        allow_external: allowExternal,
        confirm: true,
        trials: preview.trials,
      },
    });
    if (!res.ok) {
      setError(res.error || "Could not start evaluation.");
      return;
    }
    setJob(res.data);
  }

  async function handleCancel() {
    const res = await apiFetch<ActiveCheckJob>("/api/runs/cancel", { method: "POST", body: {} });
    if (res.ok) setJob(res.data);
  }

  const running = job?.state === "running";
  const canStart = Boolean(preview?.ready && confirm && models.length > 0 && !running);
  const progressPct =
    job && job.total > 0 ? Math.min(100, Math.round((100 * job.completed) / job.total)) : 0;

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold tracking-tight text-ink">
          {t(lang, "checkHeading")}
        </h2>
        <p className="text-xs text-ink-muted">{t(lang, "checkSub")}</p>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[360px_1fr]">
        {/* Left: Installed Skills Browser */}
        <section className="flex flex-col rounded-2xl border border-border bg-surface p-4 shadow-xs">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">{t(lang, "installedSkills")}</h3>
            <span className="font-mono text-xs text-ink-subtle">
              {skills ? skills.length : "…"}
            </span>
          </div>

          <div className="mt-2.5 flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => setSkillTrack("all")}
              className={`rounded-md border px-2 py-1 text-[11px] font-medium ${
                skillTrack === "all"
                  ? "border-good/40 bg-good-soft text-good"
                  : "border-border bg-canvas text-ink-muted hover:border-border-strong"
              }`}
            >
              {t(lang, "allTracks")} {skills ? skills.length : ""}
            </button>
            {(Object.keys(TRACK_META) as TrackId[]).map((tid) => (
              <button
                key={tid}
                type="button"
                onClick={() => setSkillTrack(tid)}
                className={`rounded-md border px-2 py-1 text-[11px] font-medium ${
                  skillTrack === tid
                    ? "border-good/40 bg-good-soft text-good"
                    : "border-border bg-canvas text-ink-muted hover:border-border-strong"
                }`}
              >
                {lang === "zh" ? TRACK_META[tid].shortZh : TRACK_META[tid].shortEn}{" "}
                <span className="font-mono opacity-75">{trackCounts[tid] || 0}</span>
              </button>
            ))}
          </div>

          {warnings.length > 0 && (
            <div className="mt-2.5 rounded-lg bg-warn-soft px-2.5 py-2 text-[11px] text-warn">
              {warnings[0]}
            </div>
          )}

          <div className="mt-3 max-h-[600px] space-y-1.5 overflow-y-auto pr-1">
            {skills === null ? (
              <div className="flex items-center gap-2 p-4 text-xs text-ink-muted">
                <Loader2 className="h-4 w-4 animate-spin" />
                {lang === "zh" ? "正在扫描本机 Skill…" : "Scanning installed skills…"}
              </div>
            ) : filteredSkills.length === 0 ? (
              <p className="p-4 text-center text-xs text-ink-muted">{t(lang, "noResultsTitle")}</p>
            ) : (
              filteredSkills.map((sk) => {
                const active = sk.path === selectedSkillPath;
                return (
                  <button
                    key={sk.path}
                    type="button"
                    onClick={() => selectSkill(sk)}
                    className={`w-full rounded-xl border p-2.5 text-left transition-all ${
                      active
                        ? "border-accent bg-accent/5 ring-1 ring-accent"
                        : "border-border bg-canvas/50 hover:border-border-strong"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="text-xs font-semibold text-ink">{sk.name}</span>
                      <TrackBadge track={sk.track} lang={lang} />
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink-muted">
                      {sk.description}
                    </p>
                    <div className="mt-1.5 flex flex-wrap gap-1 font-mono text-[10px]">
                      {sk.matched_packs.length > 0 && (
                        <span className="rounded bg-good-soft px-1.5 py-0.5 text-good">
                          pack: {sk.matched_packs.join(",")}
                        </span>
                      )}
                      {sk.author_evals_count > 0 && (
                        <span className="rounded bg-retire-soft px-1.5 py-0.5 text-retire">
                          author evals: {sk.author_evals_count}
                        </span>
                      )}
                      {sk.matched_packs.length === 0 && sk.author_evals_count === 0 && (
                        <span className="rounded bg-surface-2 px-1.5 py-0.5 text-ink-subtle">
                          universal ready
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </section>

        {/* Right: 3-Step Guided Evaluation Composer */}
        <section className="space-y-4 rounded-2xl border border-border bg-surface p-5 shadow-xs">
          {/* Step 1: Source */}
          <div className="space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-subtle">
              {t(lang, "step1Title")}
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(
                [
                  {
                    id: "benchmark",
                    label: t(lang, "sourceBenchmark"),
                    icon: FlaskConical,
                    hint: selectedSkill?.matched_packs.length
                      ? selectedSkill.matched_packs.join(", ")
                      : "8 packs",
                  },
                  {
                    id: "author",
                    label: t(lang, "sourceAuthor"),
                    icon: BookMarked,
                    hint: selectedSkill
                      ? `${selectedSkill.author_evals_count} cases`
                      : "evals.json",
                  },
                  {
                    id: "universal",
                    label: t(lang, "sourceUniversal"),
                    icon: Sparkles,
                    hint: lang === "zh" ? "适用任意 Skill" : "Any skill",
                  },
                ] as const
              ).map((opt) => {
                const Icon = opt.icon;
                const active = source === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setSource(opt.id);
                      setConfirm(false);
                    }}
                    className={`rounded-xl border p-3 text-left transition-all ${
                      active
                        ? "border-accent bg-accent/5 ring-1 ring-accent"
                        : "border-border bg-canvas/50 hover:border-border-strong"
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                      <Icon className="h-3.5 w-3.5 text-accent" />
                      <span>{opt.label}</span>
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-ink-subtle">{opt.hint}</div>
                  </button>
                );
              })}
            </div>

            {source === "benchmark" && (
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex flex-1 flex-col gap-1 text-xs text-ink-muted">
                  <span>{t(lang, "packLabel")}</span>
                  <select
                    value={benchmark}
                    onChange={(e) => {
                      setBenchmark(e.target.value);
                      setConfirm(false);
                    }}
                    className="rounded-lg border border-border bg-canvas px-3 py-2 text-xs text-ink"
                  >
                    <option value="auto">{t(lang, "packAuto")}</option>
                    {benchmarks.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.id} ({b.track || "workflow"}) · {b.targets}+{b.controls}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            {source === "universal" && (
              <div className="grid grid-cols-1 gap-3 rounded-xl border border-border bg-canvas/50 p-3.5 sm:grid-cols-3">
                <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                  <span>{t(lang, "generatorModelLabel")}</span>
                  <input
                    type="text"
                    value={generatorModel}
                    onChange={(e) => {
                      setGeneratorModel(e.target.value);
                      setConfirm(false);
                    }}
                    placeholder="gpt-5.4 or anthropic:claude-sonnet-4-5"
                    className="rounded-lg border border-border bg-surface px-3 py-1.5 font-mono text-xs text-ink"
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    <span>{lang === "zh" ? "总题数" : "Cases"}</span>
                    <input
                      type="number"
                      min={5}
                      max={22}
                      value={universalCases}
                      onChange={(e) => {
                        setUniversalCases(Math.max(5, Math.min(22, Number(e.target.value) || 8)));
                        setConfirm(false);
                      }}
                      className="rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-xs text-ink"
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    <span>{t(lang, "modalityLabel")}</span>
                    <select
                      value={modality}
                      onChange={(e) => {
                        setModality(e.target.value as "auto" | "text" | "visual");
                        setConfirm(false);
                      }}
                      className="rounded-lg border border-border bg-surface px-2 py-1.5 text-xs text-ink"
                    >
                      <option value="auto">auto</option>
                      <option value="text">text</option>
                      <option value="visual">visual</option>
                    </select>
                  </label>
                </div>
              </div>
            )}

            {source === "universal" && preview?.brief && (
              <div className="rounded-xl border border-border bg-surface-2/40 p-3.5 text-xs">
                <div className="font-semibold text-ink">{t(lang, "briefPreviewTitle")}</div>
                <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[11px] text-ink-muted">
                  <span className="rounded bg-surface px-2 py-0.5">
                    domain: {preview.brief.domain}
                  </span>
                  <span className="rounded bg-surface px-2 py-0.5">
                    track: {preview.brief.track}
                  </span>
                  <span className="rounded bg-surface px-2 py-0.5">
                    modality: {preview.brief.modality}
                  </span>
                </div>
                <ul className="mt-2 list-disc space-y-0.5 pl-4 text-ink-muted">
                  {preview.brief.core_capabilities.slice(0, 4).map((c, idx) => (
                    <li key={idx}>{c}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* Step 2: Models & Runner */}
          <div className="space-y-3 border-t border-border pt-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-subtle">
              {t(lang, "step2Title")}
            </h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                <span>{t(lang, "runnerLabel")}</span>
                <select
                  value={agent}
                  onChange={(e) => setAgent(e.target.value as "codex" | "claude" | "api")}
                  className="rounded-lg border border-border bg-canvas px-3 py-2 text-xs text-ink"
                >
                  <option value="codex" disabled={environment && !environment.codex_cli}>
                    Codex CLI {environment && !environment.codex_cli ? "(not installed)" : ""}
                  </option>
                  <option value="claude" disabled={environment && !environment.claude_cli}>
                    Claude CLI {environment && !environment.claude_cli ? "(not installed)" : ""}
                  </option>
                  <option value="api">Direct API (Multi-Vendor)</option>
                </select>
              </label>

              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                <span>{t(lang, "repeatsLabel")}</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setRuns(Math.max(1, runs - 1));
                      setConfirm(false);
                    }}
                    className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs hover:border-border-strong"
                  >
                    −
                  </button>
                  <span className="w-6 text-center font-mono text-sm font-semibold text-ink">
                    {runs}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setRuns(Math.min(5, runs + 1));
                      setConfirm(false);
                    }}
                    className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs hover:border-border-strong"
                  >
                    +
                  </button>
                </div>
              </label>

              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                <span>{t(lang, "retriesLabel")}</span>
                <input
                  type="number"
                  min={0}
                  max={5}
                  value={retries}
                  onChange={(e) => setRetries(Math.max(0, Math.min(5, Number(e.target.value) || 0)))}
                  className="rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-ink"
                />
              </label>
            </div>

            {(agent === "api" || source === "universal") && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  <span>{t(lang, "providerLabel")}</span>
                  <select
                    value={provider}
                    onChange={(e) => setProvider(e.target.value as WorkbenchConfig["default_provider"])}
                    className="rounded-lg border border-border bg-canvas px-3 py-2 text-xs text-ink"
                  >
                    <option value="">{t(lang, "providerAuto")}</option>
                    <option value="openai">OpenAI (CODEX_API_KEY)</option>
                    <option value="anthropic">Anthropic (ANTHROPIC_API_KEY)</option>
                    <option value="gemini">Gemini (GEMINI_API_KEY)</option>
                    <option value="openai-compat">OpenAI-Compatible</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  <span>{t(lang, "baseUrlLabel")}</span>
                  <input
                    type="text"
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder="https://api.example.com/v1"
                    className="rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-ink"
                  />
                </label>
              </div>
            )}

            {/* Provider-Grouped Quick Model Picker */}
            <div className="space-y-2 rounded-xl border border-border bg-canvas/55 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-ink-muted">
                  {lang === "zh" ? "按 Provider 快捷选模型" : "Quick-pick models by Provider"}
                </span>
                <div className="flex flex-wrap items-center gap-1 font-mono text-[10.5px]">
                  {PROVIDER_QUICK_MODELS.map((grp) => (
                    <button
                      key={grp.providerId}
                      type="button"
                      onClick={() => setQuickProvider(grp.providerId)}
                      className={`rounded-md px-2 py-0.5 transition-colors ${
                        quickProvider === grp.providerId
                          ? "bg-ink font-semibold text-surface"
                          : "text-ink-muted hover:text-ink"
                      }`}
                    >
                      {grp.provider}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(
                  PROVIDER_QUICK_MODELS.find((g) => g.providerId === quickProvider)?.models ?? []
                ).map((m) => {
                  const active = models.includes(m);
                  return (
                    <button
                      key={m}
                      type="button"
                      onClick={() => toggleFavoriteModel(m)}
                      className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                        active
                          ? "border-ink bg-surface font-semibold text-ink"
                          : "border-border bg-surface/70 text-ink-muted hover:border-border-strong hover:text-ink"
                      }`}
                    >
                      {active ? "✓ " : "+ "}
                      {m}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Favorite models quick chips */}
            {config.default_models.length > 0 && (
              <div className="space-y-1">
                <div className="text-[11px] text-ink-subtle">{t(lang, "favoriteModels")}</div>
                <div className="flex flex-wrap gap-1.5">
                  {config.default_models.map((m) => {
                    const active = models.includes(m);
                    return (
                      <button
                        key={m}
                        type="button"
                        onClick={() => toggleFavoriteModel(m)}
                        className={`rounded-lg border px-2.5 py-1 font-mono text-xs transition-colors ${
                          active
                            ? "border-accent bg-accent/10 text-accent"
                            : "border-border bg-canvas text-ink-muted hover:border-border-strong"
                        }`}
                      >
                        {active ? "✓ " : "+ "}
                        {m}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="flex gap-2">
              <input
                type="text"
                value={modelDraft}
                onChange={(e) => setModelDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addModel();
                  }
                }}
                placeholder={t(lang, "addModelPlaceholder")}
                className="flex-1 rounded-lg border border-border bg-canvas px-3 py-2 font-mono text-xs text-ink"
              />
              <button
                type="button"
                onClick={() => addModel()}
                className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface-2 px-3 py-2 text-xs font-medium text-ink hover:border-border-strong"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, "addModelBtn")}
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {models.length === 0 ? (
                <span className="text-xs text-ink-subtle">
                  {lang === "zh" ? "尚未选择被测模型。" : "No target models added yet."}
                </span>
              ) : (
                models.map((m) => (
                  <span
                    key={m}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-2 px-2.5 py-1 font-mono text-xs text-ink"
                  >
                    {m}
                    <button
                      type="button"
                      onClick={() => {
                        setModels(models.filter((x) => x !== m));
                        setConfirm(false);
                      }}
                      className="text-ink-subtle hover:text-bad"
                      aria-label={`Remove ${m}`}
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))
              )}
            </div>
          </div>

          {/* Step 3: Preview, Confirm & Live Progress */}
          <div className="space-y-3 border-t border-border pt-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-subtle">
              {t(lang, "step3Title")}
            </h3>

            {preview ? (
              <div className="rounded-xl border border-border bg-canvas p-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div className="font-mono text-lg font-bold text-ink">
                    {preview.trials} {lang === "zh" ? "次对照试验" : "trials"}
                    {preview.synthesis_calls > 0 && (
                      <span className="ml-2 text-xs font-normal text-accent">
                        +{preview.synthesis_calls} synthesis
                      </span>
                    )}
                  </div>
                  <span className="font-mono text-xs text-ink-muted">{preview.formula}</span>
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ink-muted">{preview.reason}</p>
                {preview.manual > 0 && (
                  <p className="mt-1.5 text-xs text-warn">
                    {lang === "zh"
                      ? `其中 ${preview.manual} 道开放题将在运行后支持人工盲评或一键 LLM Judge。`
                      : `${preview.manual} open-ended task(s) can be graded via Blind Review or LLM Judge after completion.`}
                  </p>
                )}
                {preview.has_external_deps && (
                  <label className="mt-2.5 flex items-start gap-2 rounded-lg border border-warn/30 bg-warn-soft px-3 py-2 text-xs text-warn">
                    <input
                      type="checkbox"
                      checked={allowExternal}
                      onChange={(e) => setAllowExternal(e.target.checked)}
                      className="mt-0.5 accent-warn"
                    />
                    <span>{t(lang, "allowExternal")}</span>
                  </label>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-border px-4 py-4 text-xs text-ink-muted">
                {lang === "zh"
                  ? "从左侧选择一个 Skill 即可免费预览精确调用次数。"
                  : "Pick a skill on the left to preview exact trial counts for free."}
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-bad/30 bg-bad-soft px-3.5 py-2.5 text-xs text-bad">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <label className="flex items-start gap-2 text-xs text-ink">
              <input
                type="checkbox"
                checked={confirm}
                onChange={(e) => setConfirm(e.target.checked)}
                className="mt-0.5 accent-good"
              />
              <span>{t(lang, "confirmSpend")}</span>
            </label>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                disabled={!canStart}
                onClick={handleStart}
                className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-surface transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-35"
              >
                <Play className="h-3.5 w-3.5" />
                {t(lang, "startCheckBtn")}
              </button>
              {running && (
                <button
                  type="button"
                  onClick={handleCancel}
                  disabled={job?.cancelling}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-bad/40 bg-bad-soft px-3.5 py-2.5 text-xs font-semibold text-bad hover:bg-bad/15 disabled:opacity-50"
                >
                  <Square className="h-3.5 w-3.5" />
                  {job?.cancelling ? t(lang, "cancelling") : t(lang, "cancelCheckBtn")}
                </button>
              )}
            </div>

            {/* Live Progress & Event Stream */}
            {job && job.state !== "idle" && (
              <div className="space-y-2.5 rounded-xl border border-border bg-canvas p-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
                    {job.state === "running" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
                    ) : job.state === "complete" ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-good" />
                    ) : (
                      <AlertTriangle className="h-3.5 w-3.5 text-bad" />
                    )}
                    {job.skill} · {job.stage}
                  </span>
                  <span className="font-mono text-ink-muted">
                    {job.completed}/{job.total} ({progressPct}%)
                  </span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-surface-2">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      job.state === "failed"
                        ? "bg-bad"
                        : job.state === "cancelled"
                          ? "bg-warn"
                          : "bg-good"
                    }`}
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
                {job.error && <p className="text-xs text-bad">{job.error}</p>}
                {job.events.length > 0 && (
                  <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-border bg-surface p-2.5 font-mono text-[11px]">
                    {job.events
                      .slice()
                      .reverse()
                      .map((ev, i) => (
                        <div key={i} className="flex items-baseline gap-2">
                          <span className="shrink-0 text-ink-subtle">{ev.time}</span>
                          <span
                            className={
                              ev.kind === "error"
                                ? "text-bad"
                                : ev.kind === "complete"
                                  ? "text-good"
                                  : "text-ink"
                            }
                          >
                            {ev.message}
                          </span>
                        </div>
                      ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
