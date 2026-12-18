import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ChevronDown,
  Download,
  Eye,
  FlaskConical,
  GitCompare,
  History,
  KeyRound,
  Lock,
  Moon,
  RefreshCw,
  Settings,
  Shield,
  Sun,
} from "lucide-react";
import { apiFetch, getStoredToken, setStoredToken } from "./api";
import type {
  BootPayload,
  Language,
  MatrixCell,
  PublicRun,
  TrackId,
  WorkbenchConfig,
  WorkbenchSnapshot,
} from "./types";
import { t } from "./i18n";
import { describeModel } from "./modelMeta";
import { type ActionFilter, MatrixView } from "./components/MatrixView";
import { type GatePerspective } from "./components/SkillGateStage";
import { type CaseDrawerTarget, CaseEvidenceDrawer } from "./components/CaseEvidenceDrawer";
import { type InspectedSelection, InspectorDrawer } from "./components/InspectorDrawer";
import { RunsView } from "./components/RunsView";
import { CompareView } from "./components/CompareView";
import { CheckStudioView } from "./components/CheckStudioView";
import { ReviewJudgeView } from "./components/ReviewJudgeView";
import { ReferenceView } from "./components/ReferenceView";
import { LanUnlockModal, SettingsModal } from "./components/Modals";

type NavTab = "matrix" | "check" | "runs" | "compare" | "review" | "reference";

const FALLBACK_CONFIG: WorkbenchConfig = {
  default_agent: "codex",
  default_models: [],
  default_judge_model: "",
  default_generator_model: "",
  default_provider: "",
  default_base_url: "",
  default_retries: 2,
  default_runs: 1,
  language: "zh",
};

export function App({ boot }: { boot: BootPayload }) {
  const [snapshot, setSnapshot] = useState<WorkbenchSnapshot>(boot.snapshot);
  const [config, setConfig] = useState<WorkbenchConfig>(boot.config ?? FALLBACK_CONFIG);
  const [authorized, setAuthorized] = useState<boolean>(boot.authorized);
  const [lang, setLang] = useState<Language>(boot.config?.language ?? "zh");
  const [dark, setDark] = useState<boolean>(() =>
    document.documentElement.classList.contains("dark"),
  );

  const defaultSkill = useMemo(() => {
    const sk = boot.snapshot.skills.find((name) => {
      const row = boot.snapshot.matrix[name];
      if (!row) return false;
      const acts = new Set(Object.values(row).map((c) => c.action));
      return acts.has("retire") || acts.has("remove");
    });
    return sk ?? boot.snapshot.skills[0] ?? "";
  }, [boot.snapshot.skills, boot.snapshot.matrix]);

  const [tab, setTab] = useState<NavTab>("matrix");
  const [perspective, setPerspective] = useState<GatePerspective>("skill");
  const [activeSkill, setActiveSkill] = useState(defaultSkill);
  const [activeModel, setActiveModel] = useState(boot.snapshot.models[0] ?? "");
  const [query, setQuery] = useState("");
  const [filterTrack, setFilterTrack] = useState<TrackId | "all">("all");
  const [filterProvider, setFilterProvider] = useState<string>("all");
  const [filterAction, setFilterAction] = useState<ActionFilter>("all");
  const [inspected, setInspected] = useState<InspectedSelection | null>(null);
  const [caseTarget, setCaseTarget] = useState<CaseDrawerTarget | null>(null);
  const [reviewTargetRun, setReviewTargetRun] = useState<string | null>(null);
  const [reviewInitialMode, setReviewInitialMode] = useState<"human" | "judge">("human");

  const [studioOpen, setStudioOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [unlockOpen, setUnlockOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const studioRef = useRef<HTMLDivElement | null>(null);

  const canOperate = boot.live && authorized;

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      localStorage.setItem("skillabl8_theme", dark ? "dark" : "light");
    } catch {
      // ignore
    }
  }, [dark]);

  useEffect(() => {
    if (!studioOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (studioRef.current && !studioRef.current.contains(e.target as Node)) {
        setStudioOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setStudioOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [studioOpen]);

  useEffect(() => {
    if (snapshot.skills.length && !snapshot.skills.includes(activeSkill)) {
      setActiveSkill(snapshot.skills[0]);
    }
    if (snapshot.models.length && !snapshot.models.includes(activeModel)) {
      setActiveModel(snapshot.models[0]);
    }
  }, [snapshot.skills, snapshot.models, activeSkill, activeModel]);

  useEffect(() => {
    if (filterProvider === "all") return;
    const matching = snapshot.models.filter(
      (m) => describeModel(m).providerId === filterProvider,
    );
    if (matching.length === 0) {
      setFilterProvider("all");
    } else if (!matching.includes(activeModel)) {
      setActiveModel(matching[0]);
    }
  }, [filterProvider, snapshot.models, activeModel]);

  useEffect(() => {
    if (!boot.live || !boot.lan || authorized) return;
    const saved = getStoredToken();
    if (!saved) return;
    void apiFetch<{ authorized: boolean }>("/api/auth/status").then(async (res) => {
      if (res.ok && res.data.authorized) {
        const [snapRes, cfgRes] = await Promise.all([
          apiFetch<WorkbenchSnapshot>("/api/snapshot"),
          apiFetch<WorkbenchConfig>("/api/config"),
        ]);
        if (snapRes.ok) setSnapshot(snapRes.data);
        if (cfgRes.ok) {
          setConfig(cfgRes.data);
          setLang(cfgRes.data.language);
        }
        setAuthorized(true);
      } else {
        setStoredToken("");
      }
    });
  }, [boot.live, boot.lan, authorized]);

  const refreshSnapshot = useCallback(async () => {
    if (!boot.live) return;
    setRefreshing(true);
    const res = await apiFetch<WorkbenchSnapshot>("/api/snapshot");
    setRefreshing(false);
    if (res.ok) setSnapshot(res.data);
  }, [boot.live]);

  const openReviewForRun = useCallback(
    (runId: string, mode: "human" | "judge") => {
      setStudioOpen(false);
      if (!canOperate) {
        setUnlockOpen(true);
        return;
      }
      setInspected(null);
      setReviewTargetRun(runId);
      setReviewInitialMode(mode);
      setTab("review");
    },
    [canOperate],
  );

  const handleSelectCell = useCallback((skill: string, model: string, _cell: MatrixCell) => {
    setActiveSkill(skill);
    setActiveModel(model);
  }, []);

  const handleInspectRunModel = useCallback((run: PublicRun, model: string) => {
    const result = run.model_results[model];
    if (!result) return;
    setInspected({
      skill: run.skill,
      model,
      track: run.track,
      runId: run.id,
      created: run.created,
      agent: run.agent,
      hasManualTasks: run.has_manual_tasks,
      hasSavedReview: run.has_saved_review,
      judge: run.judge,
      result,
    });
  }, []);

  const handleCheckCompleted = useCallback(
    async (skill: string | null, firstModel: string | null) => {
      await refreshSnapshot();
      if (skill) setActiveSkill(skill);
      if (firstModel) setActiveModel(firstModel);
      setTab("matrix");
    },
    [refreshSnapshot],
  );

  function selectTab(next: NavTab) {
    setStudioOpen(false);
    if ((next === "check" || next === "review") && boot.live && !authorized) {
      setUnlockOpen(true);
      return;
    }
    setTab(next);
  }

  function handleLockSession() {
    setStudioOpen(false);
    setStoredToken("");
    setAuthorized(false);
    if (tab === "check" || tab === "review") setTab("matrix");
    void refreshSnapshot();
  }

  const subPageTitles: Record<Exclude<NavTab, "matrix">, { title: string; desc: string }> = {
    compare: {
      title: lang === "zh" ? "Skill 版本对比（v1 → v2）" : "Skill Version Comparison",
      desc:
        lang === "zh"
          ? "同一测试集上的版本差异、净 Lift 与 Skill Read 变化。"
          : "Paired diff across skill versions sharing a frozen eval suite.",
    },
    runs: {
      title: lang === "zh" ? "历史运行记录" : "Verified Experiment Runs",
      desc:
        lang === "zh"
          ? "每条 Run 均通过 SHA-256 证据校验，点击模型可查看单题明细。"
          : "Every run is cryptographically verified before entering the benchmark matrix.",
    },
    check: {
      title: lang === "zh" ? "发起 Paired Eval" : "New Paired Evaluation",
      desc:
        lang === "zh"
          ? "选择本机 Skill、题源与被测模型，免费预览 Trial 次数后启动。"
          : "Configure skill, eval source, and models with exact trial previews.",
    },
    review: {
      title: "Blind Review & LLM Judge",
      desc:
        lang === "zh"
          ? "隐藏模型与 Baseline/Enabled 身份，支持画廊盲评或正反双轮 LLM Judge。"
          : "Unbiased A/B human grading and order-swapped cross-family LLM Judge.",
    },
    reference: {
      title: lang === "zh" ? "Tracks、Benchmark Packs 与 Runtime" : "Tracks, Packs & Runtime",
      desc:
        lang === "zh"
          ? "六大能力赛道分类规范、内置共享题包与本机运行环境。"
          : "Evaluation track taxonomy, built-in packs, and machine runtime status.",
    },
  };

  const { kpis } = snapshot;

  return (
    <div className="min-h-screen bg-canvas text-ink antialiased">
      {/* Ultra-Clean Minimalist Top Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-border/80 bg-canvas/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1160px] items-center justify-between gap-2 px-4 sm:gap-4 sm:px-8">
          {/* Left: Minimal Geometric 3-Bar Lift Mark + Serif Wordmark */}
          <button
            type="button"
            onClick={() => selectTab("matrix")}
            className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap text-ink hover:opacity-80"
          >
            <span className="inline-flex h-4 items-end gap-[2px]" aria-hidden="true">
              <i className="block h-[42%] w-[3px] rounded-[1px] bg-ink/40" />
              <i className="block h-[70%] w-[3px] rounded-[1px] bg-ink/75" />
              <i className="block h-full w-[3px] rounded-[1px] bg-good" />
            </span>
            <span className="font-display text-[19px] font-normal tracking-tight sm:text-[20px]">
              SkillAbl8
            </span>
          </button>

          {/* Right: Quiet Studio Menu + Language + Theme (Zero Center Tabs!) */}
          <div className="flex shrink-0 items-center gap-1 sm:gap-1.5">
            <div ref={studioRef} className="relative">
              <button
                type="button"
                onClick={() => setStudioOpen((v) => !v)}
                className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                  studioOpen || tab !== "matrix"
                    ? "border-border-strong bg-surface text-ink"
                    : "border-transparent text-ink-muted hover:border-border hover:bg-surface hover:text-ink"
                }`}
              >
                <span>Studio</span>
                <ChevronDown className="h-3 w-3 opacity-70" />
              </button>

              {studioOpen && (
                <div className="absolute right-0 mt-2 w-56 overflow-hidden rounded-xl border border-border bg-surface p-1.5 shadow-xl">
                  {boot.live && (
                    <>
                      <button
                        type="button"
                        onClick={() => selectTab("check")}
                        className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                      >
                        <span className="inline-flex items-center gap-2">
                          <FlaskConical className="h-3.5 w-3.5 text-ink-muted" />
                          <span>{lang === "zh" ? "发起 Eval" : "Run Check"}</span>
                        </span>
                        {!authorized && <Lock className="h-3 w-3 text-ink-subtle" />}
                      </button>
                      <button
                        type="button"
                        onClick={() => selectTab("review")}
                        className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                      >
                        <span className="inline-flex items-center gap-2">
                          <Eye className="h-3.5 w-3.5 text-ink-muted" />
                          <span>Blind Review</span>
                        </span>
                        {!authorized ? (
                          <Lock className="h-3 w-3 text-ink-subtle" />
                        ) : kpis.pending_blind_runs > 0 ? (
                          <span className="font-mono text-[10px] text-warn">
                            {kpis.pending_blind_runs}
                          </span>
                        ) : null}
                      </button>
                      <div className="my-1 border-t border-border" />
                    </>
                  )}

                  <button
                    type="button"
                    onClick={() => selectTab("compare")}
                    className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                  >
                    <span className="inline-flex items-center gap-2">
                      <GitCompare className="h-3.5 w-3.5 text-ink-muted" />
                      <span>{lang === "zh" ? "版本对比 (v1→v2)" : "Compare v1 → v2"}</span>
                    </span>
                    {snapshot.compare_candidates.length > 0 && (
                      <span className="font-mono text-[10px] text-ink-subtle">
                        {snapshot.compare_candidates.length}
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => selectTab("runs")}
                    className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                  >
                    <span className="inline-flex items-center gap-2">
                      <History className="h-3.5 w-3.5 text-ink-muted" />
                      <span>{lang === "zh" ? "运行记录 (Runs)" : "Experiment Runs"}</span>
                    </span>
                    <span className="font-mono text-[10px] text-ink-subtle">
                      {kpis.total_runs}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => selectTab("reference")}
                    className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                  >
                    <Shield className="h-3.5 w-3.5 text-ink-muted" />
                    <span>Tracks & Env</span>
                  </button>

                  {boot.live && (
                    <>
                      <div className="my-1 border-t border-border" />
                      <a
                        href="/api/export.html"
                        download="skillabl8-workbench.html"
                        onClick={() => setStudioOpen(false)}
                        className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                      >
                        <Download className="h-3.5 w-3.5 text-ink-muted" />
                        <span>{lang === "zh" ? "导出静态页" : "Export HTML"}</span>
                      </a>
                      <button
                        type="button"
                        onClick={() => {
                          setStudioOpen(false);
                          void refreshSnapshot();
                        }}
                        className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 text-ink-muted ${refreshing ? "animate-spin" : ""}`}
                        />
                        <span>{t(lang, "refresh")}</span>
                      </button>
                    </>
                  )}

                  {canOperate && (
                    <button
                      type="button"
                      onClick={() => {
                        setStudioOpen(false);
                        setSettingsOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas"
                    >
                      <Settings className="h-3.5 w-3.5 text-ink-muted" />
                      <span>{t(lang, "settings")}</span>
                    </button>
                  )}

                  {boot.live && boot.lan && (
                    <>
                      <div className="my-1 border-t border-border" />
                      {authorized ? (
                        <button
                          type="button"
                          onClick={handleLockSession}
                          className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs text-ink-muted hover:bg-canvas hover:text-ink"
                        >
                          <Lock className="h-3.5 w-3.5" />
                          <span>{t(lang, "lockOperator")}</span>
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setStudioOpen(false);
                            setUnlockOpen(true);
                          }}
                          className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-ink hover:bg-canvas"
                        >
                          <KeyRound className="h-3.5 w-3.5 text-ink-muted" />
                          <span>{lang === "zh" ? "解锁操作权限" : "Unlock Operator"}</span>
                        </button>
                      )}
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      setLang((l) => (l === "zh" ? "en" : "zh"));
                      setStudioOpen(false);
                    }}
                    className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs text-ink hover:bg-canvas sm:hidden"
                  >
                    <span>{lang === "zh" ? "Switch to English" : "切换为中文"}</span>
                    <span className="font-mono text-[10px] text-ink-subtle">
                      {lang === "zh" ? "EN" : "中"}
                    </span>
                  </button>
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={() => setLang((l) => (l === "zh" ? "en" : "zh"))}
              className="hidden shrink-0 rounded-full px-2 py-1.5 font-mono text-[11px] text-ink-muted hover:text-ink sm:inline-flex"
              title="Toggle language"
            >
              {lang === "zh" ? "EN" : "中"}
            </button>
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-surface hover:text-ink"
              aria-label="Toggle theme"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      </header>

      {/* Main Centered Editorial Container */}
      <main className="mx-auto max-w-[1160px] px-5 pt-8 pb-20 sm:px-8 sm:pt-10">
        {tab === "matrix" ? (
          <div className="space-y-12">
            {/* Calm Typographic Editorial Header (Zero Boxes!) */}
            <section className="flex flex-col justify-between gap-6 border-b border-border/80 pb-7 md:flex-row md:items-end">
              <div className="max-w-xl space-y-2">
                <h1 className="font-display text-[30px] leading-[1.15] font-normal tracking-tight text-ink sm:text-[36px]">
                  {lang === "zh"
                    ? "Agent Skill 实证评测"
                    : "Paired Skill Ablation Benchmarks"}
                </h1>
                <p className="text-[13.5px] leading-relaxed text-ink-muted">
                  {lang === "zh"
                    ? "隔离对比 Baseline 与启用 Skill 的真实通过率，判断每个 Skill 值得保留（Pass）、已被模型内化（Retire）还是引发退化（Block）。"
                    : "Isolated paired trials measuring whether each skill helps (Pass), is already internalized (Retire), or regresses a model (Block)."}
                </p>
              </div>

              {/* Pure Typographic Summary Counters */}
              <div className="flex shrink-0 items-baseline gap-7 sm:gap-9">
                <div>
                  <div className="font-mono text-2xl font-semibold tracking-tight text-good">
                    {kpis.keep_cells}
                  </div>
                  <div className="mt-0.5 font-mono text-[10.5px] tracking-wider text-ink-subtle uppercase">
                    PASS
                  </div>
                </div>
                <div className="h-7 w-[1px] bg-border" />
                <div>
                  <div className="font-mono text-2xl font-semibold tracking-tight text-retire">
                    {kpis.retire_cells}
                  </div>
                  <div className="mt-0.5 font-mono text-[10.5px] tracking-wider text-ink-subtle uppercase">
                    RETIRE
                  </div>
                </div>
                <div className="h-7 w-[1px] bg-border" />
                <div>
                  <div className="font-mono text-2xl font-semibold tracking-tight text-bad">
                    {kpis.remove_cells}
                  </div>
                  <div className="mt-0.5 font-mono text-[10.5px] tracking-wider text-ink-subtle uppercase">
                    BLOCK
                  </div>
                </div>
                {kpis.review_cells > 0 && (
                  <>
                    <div className="h-7 w-[1px] bg-border" />
                    <div>
                      <div className="font-mono text-2xl font-semibold tracking-tight text-warn">
                        {kpis.review_cells}
                      </div>
                      <div className="mt-0.5 font-mono text-[10.5px] tracking-wider text-ink-subtle uppercase">
                        REVIEW
                      </div>
                    </div>
                  </>
                )}
              </div>
            </section>

            {/* Showcase Gate + Clean Matrix */}
            <MatrixView
              snapshot={snapshot}
              lang={lang}
              perspective={perspective}
              activeSkill={activeSkill}
              activeModel={activeModel}
              query={query}
              onQueryChange={setQuery}
              filterTrack={filterTrack}
              filterProvider={filterProvider}
              filterAction={filterAction}
              canOperate={canOperate}
              onPerspectiveChange={setPerspective}
              onSelectSkill={setActiveSkill}
              onSelectModel={setActiveModel}
              onFilterTrack={setFilterTrack}
              onFilterProvider={setFilterProvider}
              onFilterAction={setFilterAction}
              onSelectCell={handleSelectCell}
              onGoCheck={() => selectTab("check")}
              onOpenReview={(id) => openReviewForRun(id, "human")}
              onOpenJudge={(id) => openReviewForRun(id, "judge")}
              onInspectCase={(runId, model, taskId) =>
                setCaseTarget({ mode: "case", runId, model, taskId })
              }
              onInspectSuite={(runId) =>
                setCaseTarget({ mode: "suite", runId, model: activeModel })
              }
            />
          </div>
        ) : (
          <div className="space-y-6">
            <div className="border-b border-border/80 pb-5">
              <button
                type="button"
                onClick={() => selectTab("matrix")}
                className="inline-flex items-center gap-1.5 font-mono text-[11px] text-ink-subtle hover:text-ink"
              >
                <ArrowLeft className="h-3 w-3" />
                <span>{lang === "zh" ? "返回评测展厅" : "Back to Benchmarks"}</span>
              </button>
              <h1 className="font-display mt-2 text-[28px] font-normal tracking-tight text-ink">
                {subPageTitles[tab].title}
              </h1>
              <p className="mt-1 text-[13px] text-ink-muted">{subPageTitles[tab].desc}</p>
            </div>

            {tab === "runs" && (
              <RunsView
                runs={snapshot.runs}
                lang={lang}
                query={query}
                filterTrack={filterTrack}
                canOperate={canOperate}
                onInspectRunModel={handleInspectRunModel}
                onOpenReview={(id) => openReviewForRun(id, "human")}
                onOpenJudge={(id) => openReviewForRun(id, "judge")}
              />
            )}

            {tab === "compare" && (
              <CompareView
                live={boot.live}
                candidates={snapshot.compare_candidates}
                precomputed={snapshot.precomputed_compares}
                lang={lang}
                onInspectCase={(runId, model, taskId) =>
                  setCaseTarget({ mode: "case", runId, model, taskId })
                }
              />
            )}

            {tab === "check" && canOperate && (
              <CheckStudioView
                lang={lang}
                benchmarks={snapshot.benchmarks}
                environment={snapshot.environment}
                config={config}
                query={query}
                onCompleted={handleCheckCompleted}
              />
            )}

            {tab === "review" && canOperate && (
              <ReviewJudgeView
                runs={snapshot.runs}
                lang={lang}
                config={config}
                initialRunId={reviewTargetRun}
                initialMode={reviewInitialMode}
                onSnapshotUpdated={setSnapshot}
              />
            )}

            {tab === "reference" && (
              <ReferenceView
                lang={lang}
                environment={snapshot.environment}
                tracks={snapshot.tracks}
                benchmarks={snapshot.benchmarks}
              />
            )}
          </div>
        )}

        {/* Calm Editorial Methodology & Verification Footer */}
        <footer className="mt-16 flex flex-col justify-between gap-2 border-t border-border/70 pt-6 font-mono text-[10.5px] text-ink-subtle sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <span className="font-semibold text-ink-muted">SkillAbl8</span>
            <span>·</span>
            <span>Paired Isolation</span>
            <span>·</span>
            <span>Exact Sign Test (p &lt; 0.05)</span>
            <span>·</span>
            <span>Verified Skill Read</span>
            <span>·</span>
            <span>SHA-256 Ledger</span>
          </div>
          <div className="shrink-0">
            {kpis.skills_count} skills · {kpis.models_count} models · {kpis.total_runs} verified runs
          </div>
        </footer>
      </main>

      {/* Inspector Drawer for Runs View */}
      <InspectorDrawer
        item={inspected}
        lang={lang}
        canOperate={canOperate}
        onClose={() => setInspected(null)}
        onOpenReview={(id) => openReviewForRun(id, "human")}
        onOpenJudge={(id) => openReviewForRun(id, "judge")}
        onInspectCase={(runId, model, taskId) =>
          setCaseTarget({ mode: "case", runId, model, taskId })
        }
      />

      {/* Case Evidence & Eval Suite Drawer */}
      <CaseEvidenceDrawer
        target={caseTarget}
        live={boot.live}
        lang={lang}
        onClose={() => setCaseTarget(null)}
        onSelectTarget={setCaseTarget}
        onRequestUnlock={() => setUnlockOpen(true)}
      />

      {/* Modals */}
      <SettingsModal
        open={settingsOpen}
        lang={lang}
        config={config}
        onClose={() => setSettingsOpen(false)}
        onSaved={(next) => {
          setConfig(next);
          setLang(next.language);
        }}
      />
      <LanUnlockModal
        open={unlockOpen}
        lang={lang}
        onClose={() => setUnlockOpen(false)}
        onUnlocked={({ config: nextCfg, snapshot: nextSnap }) => {
          setConfig(nextCfg);
          setLang(nextCfg.language);
          setSnapshot(nextSnap);
          setAuthorized(true);
        }}
      />
    </div>
  );
}
