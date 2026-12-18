import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Cpu,
  Download,
  FlaskConical,
  Globe,
  KeyRound,
  Layers,
  Lock,
  Menu,
  Moon,
  RefreshCw,
  Settings,
  Shield,
  Sun,
  X,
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
  const [filterAction, setFilterAction] = useState<ActionFilter>("all");
  const [inspected, setInspected] = useState<InspectedSelection | null>(null);
  const [caseTarget, setCaseTarget] = useState<CaseDrawerTarget | null>(null);
  const [reviewTargetRun, setReviewTargetRun] = useState<string | null>(null);
  const [reviewInitialMode, setReviewInitialMode] = useState<"human" | "judge">("human");

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [unlockOpen, setUnlockOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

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
    if (snapshot.skills.length && !snapshot.skills.includes(activeSkill)) {
      setActiveSkill(snapshot.skills[0]);
    }
    if (snapshot.models.length && !snapshot.models.includes(activeModel)) {
      setActiveModel(snapshot.models[0]);
    }
  }, [snapshot.skills, snapshot.models, activeSkill, activeModel]);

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

  const handleSelectCell = useCallback((skill: string, model: string, _cell: MatrixCell) => {
    setActiveSkill(skill);
    setActiveModel(model);
  }, []);

  const handleInspectRunModel = useCallback((run: PublicRun, model: string) => {
    const mr = run.model_results[model];
    if (!mr) return;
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
      result: mr,
    });
  }, []);

  const openReviewForRun = useCallback((runId: string, mode: "human" | "judge") => {
    setInspected(null);
    setReviewTargetRun(runId);
    setReviewInitialMode(mode);
    setTab("review");
  }, []);

  const handleCheckCompleted = useCallback(
    async (skill: string | null, firstModel: string | null) => {
      const res = await apiFetch<WorkbenchSnapshot>("/api/snapshot");
      if (res.ok) {
        setSnapshot(res.data);
        setTab("matrix");
        if (skill) setActiveSkill(skill);
        if (firstModel) setActiveModel(firstModel);
      }
    },
    [],
  );

  function selectTab(next: NavTab) {
    if ((next === "check" || next === "review") && boot.live && !authorized) {
      setUnlockOpen(true);
      return;
    }
    setTab(next);
    setMobileNavOpen(false);
  }

  function lockLanSession() {
    setStoredToken("");
    setAuthorized(false);
    if (tab === "check" || tab === "review") setTab("matrix");
    void refreshSnapshot();
  }

  const navGroups: Array<{
    heading: string;
    icon: typeof Activity;
    items: Array<{
      id: NavTab;
      code: string;
      zh: string;
      badge?: number;
      locked?: boolean;
      hidden?: boolean;
    }>;
  }> = [
    {
      heading: "OBSERVE",
      icon: Activity,
      items: [
        { id: "matrix", code: "GATE FLOW", zh: "Ablation Gate" },
        { id: "runs", code: "RUNS", zh: "Runs 记录", badge: snapshot.kpis.total_runs },
        {
          id: "compare",
          code: "COMPARE",
          zh: "Compare v1→v2",
          badge: snapshot.compare_candidates.length || undefined,
        },
      ],
    },
    {
      heading: "EVALUATE",
      icon: FlaskConical,
      items: [
        {
          id: "check",
          code: "CHECK STUDIO",
          zh: "发起 Eval",
          locked: boot.live && !authorized,
          hidden: !boot.live,
        },
        {
          id: "review",
          code: "BLIND REVIEW",
          zh: "Blind Review",
          badge: snapshot.kpis.pending_blind_runs || undefined,
          locked: boot.live && !authorized,
          hidden: !boot.live,
        },
      ],
    },
    {
      heading: "CONTROL",
      icon: Shield,
      items: [{ id: "reference", code: "TRACKS & ENV", zh: "Tracks & Env" }],
    },
  ];

  const headerMeta: Record<NavTab, { crumb: string; title: string }> = {
    matrix: {
      crumb:
        perspective === "model"
          ? "OBSERVE / ABLATION GATE · BY MODEL"
          : "OBSERVE / ABLATION GATE · BY SKILL",
      title:
        perspective === "model"
          ? activeModel || "Target Model"
          : activeSkill || "SkillAbl8 Observatory",
    },
    check: {
      crumb: "EVALUATE / CHECK STUDIO",
      title: lang === "zh" ? "发起 Paired Eval" : "New Paired Evaluation",
    },
    runs: {
      crumb: "OBSERVE / EXPERIMENT LEDGER",
      title: lang === "zh" ? "已核验 Runs 记录" : "Verified Experiment Runs",
    },
    compare: {
      crumb: "OBSERVE / ITERATION DIFF",
      title: lang === "zh" ? "Skill 版本对比（v1 → v2）" : "Skill Version Comparison",
    },
    review: {
      crumb: "EVALUATE / BLIND GRADING",
      title: "Blind Review & LLM Judge",
    },
    reference: {
      crumb: "CONTROL / TAXONOMY & RUNTIME",
      title: lang === "zh" ? "Tracks、Packs 与本机 Runtime" : "Tracks, Packs & Machine",
    },
  };

  const badgeText = !boot.live
    ? "STATIC"
    : !boot.lan
      ? "LIVE"
      : authorized
        ? "LAN OPERATOR"
        : "LAN READ-ONLY";

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between px-4 py-5">
      <div className="space-y-7">
        {/* Crewline Serif Brand Wordmark */}
        <div className="flex items-center justify-between px-1">
          <button
            type="button"
            onClick={() => selectTab("matrix")}
            className="flex items-baseline gap-2 text-left"
          >
            <span className="font-display text-[21px] font-normal tracking-tight text-ink">
              SkillAbl8
            </span>
          </button>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            className="rounded-md p-1 text-ink-muted hover:text-ink lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Grouped Monospace Nav (Crewline MONITOR / ORCHESTRATE / CONTROL style) */}
        <nav className="space-y-6" aria-label="Primary">
          {navGroups.map((group) => {
            const visibleItems = group.items.filter((i) => !i.hidden);
            if (!visibleItems.length) return null;
            const GroupIcon = group.icon;
            return (
              <div key={group.heading} className="space-y-1.5">
                <div className="flex items-center gap-1.5 px-1 font-mono text-[10px] font-semibold tracking-widest text-ink-subtle uppercase">
                  <GroupIcon className="h-3 w-3 opacity-75" />
                  <span>{group.heading}</span>
                </div>
                <div className="space-y-0.5 pl-4">
                  {visibleItems.map((item) => {
                    const active = tab === item.id;
                    const label = lang === "zh" ? item.zh : item.code;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => selectTab(item.id)}
                        className={`flex w-full items-center justify-between rounded-md px-1.5 py-1.5 text-left font-mono text-[11.5px] tracking-wide transition-colors ${
                          active
                            ? "font-semibold text-ink"
                            : "text-ink-subtle hover:text-ink"
                        }`}
                      >
                        <span className="flex items-center gap-1 truncate">
                          {active && <span className="text-ink-subtle">../</span>}
                          <span>{label}</span>
                          {active && (
                            <span
                              className="ml-0.5 inline-block h-3 w-[5px] bg-ink"
                              aria-hidden="true"
                            />
                          )}
                        </span>
                        {item.locked ? (
                          <Lock className="h-3 w-3 shrink-0 opacity-50" />
                        ) : item.badge !== undefined ? (
                          <span className="text-[10px] text-ink-subtle">{item.badge}</span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </nav>
      </div>

      {/* Whisper-Quiet Porcelain Bottom Controls */}
      <div className="space-y-2 border-t border-border/80 pt-3">
        {canOperate && (
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 font-mono text-[11px] text-ink-muted hover:bg-surface hover:text-ink"
          >
            <Settings className="h-3.5 w-3.5" />
            <span>{t(lang, "settings")}</span>
          </button>
        )}
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setLang((l) => (l === "zh" ? "en" : "zh"))}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-md border border-border bg-surface px-2 py-1.5 font-mono text-[11px] text-ink-muted hover:border-border-strong hover:text-ink"
          >
            <Globe className="h-3.5 w-3.5" />
            <span>{lang === "zh" ? "EN" : "中文"}</span>
          </button>
          <button
            type="button"
            onClick={() => setDark((d) => !d)}
            className="flex items-center justify-center rounded-md border border-border bg-surface p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
            aria-label="Toggle theme"
          >
            {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>
          {boot.live && boot.lan && authorized && (
            <button
              type="button"
              onClick={lockLanSession}
              className="flex items-center justify-center rounded-md border border-border bg-surface p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
              title={t(lang, "lockOperator")}
            >
              <Lock className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-rail text-ink">
      {/* Left Porcelain Navigation Rail */}
      <aside className="sticky top-0 hidden h-screen w-[212px] shrink-0 lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 flex bg-black/35 backdrop-blur-[1px] lg:hidden"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="h-full w-60 border-r border-border bg-rail shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Framed Porcelain Studio Sheet */}
      <div className="flex min-w-0 flex-1 flex-col p-2 sm:p-3 lg:pl-0">
        <div className="sheet-frame flex min-h-[calc(100vh-16px)] flex-1 flex-col overflow-hidden rounded-2xl border border-border bg-surface sm:min-h-[calc(100vh-24px)]">
          {/* Crewline-style Studio Sheet Top Bar */}
          <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-surface px-5 py-3.5 sm:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                className="rounded-md border border-border p-1.5 text-ink-muted lg:hidden"
                aria-label="Open navigation"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <div className="font-mono text-[10px] font-medium tracking-widest text-ink-subtle uppercase">
                  {headerMeta[tab].crumb}
                </div>
                <div className="mt-0.5 flex flex-wrap items-center gap-2.5">
                  <h1 className="font-display truncate text-[22px] leading-tight font-normal text-ink sm:text-[25px]">
                    {headerMeta[tab].title}
                  </h1>
                  <span className="rounded-md bg-live-soft px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider text-live uppercase">
                    {badgeText}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {tab === "matrix" && (
                <div className="inline-flex items-center rounded-lg border border-border bg-elevated p-0.5 font-mono text-[11px]">
                  <button
                    type="button"
                    onClick={() => setPerspective("skill")}
                    className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-semibold transition-colors ${
                      perspective === "skill"
                        ? "bg-surface text-ink shadow-2xs"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <Layers className="h-3 w-3" />
                    <span>By Skill</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setPerspective("model")}
                    className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-semibold transition-colors ${
                      perspective === "model"
                        ? "bg-surface text-ink shadow-2xs"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <Cpu className="h-3 w-3" />
                    <span>By Model</span>
                  </button>
                </div>
              )}

              <span className="hidden font-mono text-[11px] text-ink-subtle xl:inline">
                {snapshot.kpis.skills_count} skills · {snapshot.kpis.models_count} models ·{" "}
                {snapshot.kpis.total_runs} runs
              </span>

              {boot.live && (
                <>
                  <button
                    type="button"
                    onClick={refreshSnapshot}
                    className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink"
                    title={t(lang, "refresh")}
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                  </button>
                  <a
                    href="/api/export.html"
                    download="skillabl8-workbench.html"
                    className="hidden items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-2 font-mono text-[11px] font-semibold tracking-wide text-ink uppercase hover:border-border-strong sm:inline-flex"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>{lang === "zh" ? "导出静态页" : "EXPORT HTML"}</span>
                  </a>
                </>
              )}

              {canOperate ? (
                <button
                  type="button"
                  onClick={() => selectTab("check")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-2 font-mono text-[11px] font-semibold tracking-wide text-surface uppercase hover:opacity-88"
                >
                  <FlaskConical className="h-3.5 w-3.5" />
                  <span>{lang === "zh" ? "发起 Eval" : "RUN CHECK"}</span>
                </button>
              ) : boot.live && boot.lan && !authorized ? (
                <button
                  type="button"
                  onClick={() => setUnlockOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-3.5 py-2 font-mono text-[11px] font-semibold tracking-wide text-surface uppercase hover:opacity-88"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  <span>{lang === "zh" ? "解锁操作" : "UNLOCK OPERATOR"}</span>
                </button>
              ) : null}
            </div>
          </header>

          {/* Studio Body */}
          <main className="flex-1">
            {tab === "matrix" && (
              <MatrixView
                snapshot={snapshot}
                lang={lang}
                perspective={perspective}
                activeSkill={activeSkill}
                activeModel={activeModel}
                query={query}
                onQueryChange={setQuery}
                filterTrack={filterTrack}
                filterAction={filterAction}
                canOperate={canOperate}
                onPerspectiveChange={setPerspective}
                onSelectSkill={setActiveSkill}
                onSelectModel={setActiveModel}
                onFilterTrack={setFilterTrack}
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
            )}

            {tab !== "matrix" && (
              <div className="p-5 sm:p-6">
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
          </main>
        </div>
      </div>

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
