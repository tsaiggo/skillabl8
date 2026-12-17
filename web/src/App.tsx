import { useCallback, useEffect, useState } from "react";
import {
  BookOpen,
  Download,
  FlaskConical,
  GitCompare,
  Globe,
  History,
  KeyRound,
  LayoutGrid,
  Lock,
  Menu,
  Moon,
  RefreshCw,
  Scale,
  Settings,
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

  const [tab, setTab] = useState<NavTab>("matrix");
  const [query, setQuery] = useState("");
  const [filterTrack, setFilterTrack] = useState<TrackId | "all">("all");
  const [filterAction, setFilterAction] = useState<ActionFilter>("all");
  const [inspected, setInspected] = useState<InspectedSelection | null>(null);
  const [reviewTargetRun, setReviewTargetRun] = useState<string | null>(null);
  const [reviewInitialMode, setReviewInitialMode] = useState<"human" | "judge">("human");

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [unlockOpen, setUnlockOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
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

  const handleSelectCell = useCallback((skill: string, model: string, cell: MatrixCell) => {
    setInspected({
      skill,
      model,
      track: cell.track,
      runId: cell.run_id,
      created: cell.created,
      agent: cell.agent,
      hasManualTasks: cell.has_manual_tasks,
      hasSavedReview: cell.has_saved_review,
      judge: cell.judge,
      result: cell,
    });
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
        if (skill && firstModel && res.data.matrix[skill]?.[firstModel]) {
          handleSelectCell(skill, firstModel, res.data.matrix[skill][firstModel]);
        }
      }
    },
    [handleSelectCell],
  );

  function selectTab(next: NavTab) {
    if ((next === "check" || next === "review") && boot.live && !authorized) {
      setUnlockOpen(true);
      return;
    }
    setTab(next);
    setMobileMenuOpen(false);
  }

  function lockLanSession() {
    setStoredToken("");
    setAuthorized(false);
    if (tab === "check" || tab === "review") setTab("matrix");
    void refreshSnapshot();
  }

  const navItems: Array<{
    id: NavTab;
    label: string;
    icon: typeof LayoutGrid;
    badge?: number;
    locked?: boolean;
    hidden?: boolean;
  }> = [
    { id: "matrix", label: lang === "zh" ? "链路与矩阵" : "Gate & Matrix", icon: LayoutGrid },
    {
      id: "check",
      label: t(lang, "navCheck"),
      icon: FlaskConical,
      locked: boot.live && !authorized,
      hidden: !boot.live,
    },
    { id: "runs", label: t(lang, "navRuns"), icon: History, badge: snapshot.kpis.total_runs },
    {
      id: "compare",
      label: lang === "zh" ? "v1 → v2" : "Compare",
      icon: GitCompare,
      badge: snapshot.compare_candidates.length || undefined,
    },
    {
      id: "review",
      label: lang === "zh" ? "盲评与裁判" : "Review",
      icon: Scale,
      badge: snapshot.kpis.pending_blind_runs || undefined,
      locked: boot.live && !authorized,
      hidden: !boot.live,
    },
    { id: "reference", label: lang === "zh" ? "赛道参考" : "Reference", icon: BookOpen },
  ];

  const statusMeta = !boot.live
    ? { label: t(lang, "modeStatic"), dot: "bg-ink-subtle" }
    : !boot.lan
      ? { label: t(lang, "modeLocal"), dot: "bg-good" }
      : authorized
        ? { label: t(lang, "modeLanOperator"), dot: "bg-good" }
        : { label: t(lang, "modeLanReadonly"), dot: "bg-warn" };

  return (
    <div className="min-h-screen bg-canvas text-ink">
      {/* Magpie-inspired Floating Frosted Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-border bg-canvas/82 backdrop-blur-md">
        <div className="mx-auto flex h-[60px] max-w-[1180px] items-center justify-between gap-4 px-4 sm:px-6">
          {/* Brand */}
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => selectTab("matrix")}
              className="flex items-center gap-2.5 text-left"
            >
              <span
                className="flex h-7 w-7 items-end justify-center gap-[2px] rounded-lg bg-ink p-1.5"
                aria-hidden="true"
              >
                <i className="block h-[42%] w-[3.5px] rounded-[1px] bg-good/75" />
                <i className="block h-[72%] w-[3.5px] rounded-[1px] bg-good/90" />
                <i className="block h-full w-[3.5px] rounded-[1px] bg-good" />
              </span>
              <span className="text-[15px] font-bold tracking-tight text-ink">SkillAbl8</span>
            </button>

            <span className="hidden items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-0.5 text-[11px] font-medium text-ink-muted sm:inline-flex">
              <span className={`h-1.5 w-1.5 rounded-full ${statusMeta.dot}`} />
              <span>{statusMeta.label}</span>
            </span>
          </div>

          {/* Center Clean Horizontal Nav */}
          <nav className="hidden items-center gap-1 lg:flex" aria-label="Primary">
            {navItems
              .filter((item) => !item.hidden)
              .map((item) => {
                const active = tab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => selectTab(item.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] transition-colors ${
                      active
                        ? "bg-elevated font-semibold text-ink shadow-[inset_0_0_0_1px_var(--sb-border)]"
                        : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <span>{item.label}</span>
                    {item.locked ? (
                      <Lock className="h-3 w-3 opacity-60" />
                    ) : item.badge !== undefined ? (
                      <span className="font-mono text-[10.5px] text-ink-subtle">{item.badge}</span>
                    ) : null}
                  </button>
                );
              })}
          </nav>

          {/* Right Utility Controls */}
          <div className="flex items-center gap-1.5">
            {boot.live && boot.lan && !authorized && (
              <button
                type="button"
                onClick={() => setUnlockOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:border-border-strong"
              >
                <KeyRound className="h-3.5 w-3.5 text-warn" />
                <span className="hidden sm:inline">{lang === "zh" ? "解锁操作" : "Unlock"}</span>
              </button>
            )}
            {boot.live && boot.lan && authorized && (
              <button
                type="button"
                onClick={lockLanSession}
                className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink"
                title={t(lang, "lockOperator")}
              >
                <Lock className="h-3.5 w-3.5" />
              </button>
            )}
            {canOperate && (
              <button
                type="button"
                onClick={() => setSettingsOpen(true)}
                className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink"
                title={t(lang, "settings")}
              >
                <Settings className="h-3.5 w-3.5" />
              </button>
            )}
            {boot.live && (
              <>
                <a
                  href="/api/export.html"
                  download="skillabl8-workbench.html"
                  className="hidden items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink sm:inline-flex"
                  title={t(lang, "exportStatic")}
                >
                  <Download className="h-3.5 w-3.5" />
                </a>
                <button
                  type="button"
                  onClick={refreshSnapshot}
                  className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink"
                  title={t(lang, "refresh")}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => setLang((l) => (l === "zh" ? "en" : "zh"))}
              className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-xs text-ink-muted hover:border-border-strong hover:text-ink"
              title="Switch language"
            >
              <Globe className="h-3.5 w-3.5" />
              <span>{lang === "zh" ? "EN" : "中"}</span>
            </button>
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted hover:border-border-strong hover:text-ink"
              aria-label="Toggle theme"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => setMobileMenuOpen((v) => !v)}
              className="inline-flex items-center justify-center rounded-lg border border-border bg-surface p-2 text-ink-muted lg:hidden"
              aria-label="Toggle navigation"
            >
              {mobileMenuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {/* Mobile Nav Dropdown */}
        {mobileMenuOpen && (
          <div className="border-t border-border bg-surface px-4 py-3 lg:hidden">
            <div className="grid grid-cols-2 gap-1.5">
              {navItems
                .filter((item) => !item.hidden)
                .map((item) => {
                  const Icon = item.icon;
                  const active = tab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => selectTab(item.id)}
                      className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs font-medium ${
                        active
                          ? "border-border-strong bg-elevated text-ink"
                          : "border-transparent text-ink-muted"
                      }`}
                    >
                      <span className="flex items-center gap-2">
                        <Icon className="h-3.5 w-3.5" />
                        <span>{item.label}</span>
                      </span>
                      {item.locked && <Lock className="h-3 w-3 opacity-60" />}
                    </button>
                  );
                })}
            </div>
          </div>
        )}
      </header>

      {/* Main Centered Editorial Container */}
      <main className="mx-auto w-full max-w-[1180px] px-4 py-8 sm:px-6">
        {tab === "matrix" && (
          <MatrixView
            snapshot={snapshot}
            lang={lang}
            query={query}
            onQueryChange={setQuery}
            filterTrack={filterTrack}
            filterAction={filterAction}
            selectedKey={inspected ? `${inspected.skill}::${inspected.model}` : null}
            canOperate={canOperate}
            isLanLocked={boot.live && boot.lan && !authorized}
            onFilterTrack={setFilterTrack}
            onFilterAction={setFilterAction}
            onSelectCell={handleSelectCell}
            onGoCheck={() => selectTab("check")}
          />
        )}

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
      </main>

      {/* Right-Side Precision Inspector Drawer */}
      <InspectorDrawer
        item={inspected}
        lang={lang}
        canOperate={canOperate}
        onClose={() => setInspected(null)}
        onOpenReview={(id) => openReviewForRun(id, "human")}
        onOpenJudge={(id) => openReviewForRun(id, "judge")}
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
