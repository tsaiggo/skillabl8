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
  Search,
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

  // Auto-restore operator token in LAN mode if already present in sessionStorage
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
    setMobileNavOpen(false);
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
    { id: "matrix", label: t(lang, "navMatrix"), icon: LayoutGrid },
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
      label: t(lang, "navCompare"),
      icon: GitCompare,
      badge: snapshot.compare_candidates.length || undefined,
    },
    {
      id: "review",
      label: t(lang, "navReview"),
      icon: Scale,
      badge: snapshot.kpis.pending_blind_runs || undefined,
      locked: boot.live && !authorized,
      hidden: !boot.live,
    },
    { id: "reference", label: t(lang, "navReference"), icon: BookOpen },
  ];

  const activeNavLabel = navItems.find((i) => i.id === tab)?.label ?? "SkillAbl8";

  const statusMeta = !boot.live
    ? { label: t(lang, "modeStatic"), dot: "bg-ink-subtle" }
    : !boot.lan
      ? { label: t(lang, "modeLocal"), dot: "bg-good" }
      : authorized
        ? { label: t(lang, "modeLanOperator"), dot: "bg-good" }
        : { label: t(lang, "modeLanReadonly"), dot: "bg-warn" };

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between">
      <div>
        {/* Brand Header (flush 52px matching top command bar) */}
        <div className="flex h-[52px] items-center justify-between border-b border-border px-4">
          <div className="flex items-center gap-2.5">
            <span
              className="flex h-6 w-6 items-end justify-center gap-[2px] rounded-md border border-good/30 bg-good-soft p-1"
              aria-hidden="true"
            >
              <i className="block h-[42%] w-[3px] rounded-[1px] bg-good/70" />
              <i className="block h-[72%] w-[3px] rounded-[1px] bg-good/85" />
              <i className="block h-full w-[3px] rounded-[1px] bg-good" />
            </span>
            <span className="text-[13px] font-semibold tracking-tight text-ink">SkillAbl8</span>
            <span className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-ink-subtle">
              Studio
            </span>
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            className="rounded-md p-1 text-ink-muted hover:text-ink lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="space-y-0.5 p-2.5" aria-label="Primary">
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
                  className={`relative flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-[12.5px] transition-colors ${
                    active
                      ? "bg-elevated font-medium text-ink shadow-[inset_0_0_0_1px_var(--sb-border)]"
                      : "text-ink-muted hover:bg-elevated/55 hover:text-ink"
                  }`}
                >
                  {active && (
                    <span className="absolute top-1.5 bottom-1.5 left-0 w-[2.5px] rounded-r-full bg-good" />
                  )}
                  <span className="flex items-center gap-2.5">
                    <Icon
                      className={`h-3.5 w-3.5 shrink-0 ${active ? "text-good" : "text-ink-subtle"}`}
                    />
                    <span>{item.label}</span>
                  </span>
                  {item.locked ? (
                    <Lock className="h-3 w-3 text-ink-subtle/70" />
                  ) : item.badge !== undefined ? (
                    <span className="font-mono text-[10.5px] text-ink-subtle">{item.badge}</span>
                  ) : null}
                </button>
              );
            })}
        </nav>
      </div>

      {/* Whisper-Quiet Bottom Rail Footer */}
      <div className="space-y-2 border-t border-border p-3">
        {/* Session Status & Compact LAN Operator Action */}
        <div className="flex items-center justify-between gap-2 rounded-lg border border-border bg-surface px-2.5 py-1.5">
          <div className="flex min-w-0 items-center gap-2">
            <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${statusMeta.dot}`} />
            <span className="truncate text-[11px] font-medium text-ink-muted">
              {statusMeta.label}
            </span>
          </div>
          {boot.live && boot.lan && !authorized && (
            <button
              type="button"
              onClick={() => setUnlockOpen(true)}
              className="inline-flex shrink-0 items-center gap-1 rounded-md bg-elevated px-2 py-0.5 text-[10.5px] font-medium text-ink hover:bg-surface-2"
              title={t(lang, "unlockOperator")}
            >
              <KeyRound className="h-3 w-3 text-warn" />
              <span>{lang === "zh" ? "解锁" : "Unlock"}</span>
            </button>
          )}
          {boot.live && boot.lan && authorized && (
            <button
              type="button"
              onClick={lockLanSession}
              className="shrink-0 rounded-md p-1 text-ink-subtle hover:bg-elevated hover:text-ink"
              title={t(lang, "lockOperator")}
            >
              <Lock className="h-3 w-3" />
            </button>
          )}
        </div>

        {/* Utility Icons Row */}
        <div className="flex items-center gap-1.5">
          {canOperate && (
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border bg-surface px-2 py-1.5 text-[11px] font-medium text-ink-muted hover:border-border-strong hover:text-ink"
            >
              <Settings className="h-3.5 w-3.5" />
              <span>{t(lang, "settings")}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setLang((l) => (l === "zh" ? "en" : "zh"))}
            className="flex items-center justify-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink-muted hover:border-border-strong hover:text-ink"
            title="Switch language"
          >
            <Globe className="h-3.5 w-3.5" />
            <span>{lang === "zh" ? "EN" : "中"}</span>
          </button>
          <button
            type="button"
            onClick={() => setDark((d) => !d)}
            className="flex items-center justify-center rounded-lg border border-border bg-surface p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
            aria-label="Toggle theme"
          >
            {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      {/* Desktop Carbon Rail */}
      <aside className="sticky top-0 hidden h-screen w-[224px] shrink-0 border-r border-border bg-rail lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 flex bg-black/50 backdrop-blur-[2px] lg:hidden"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="h-full w-64 border-r border-border bg-rail shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Workspace */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Flush 52px Command Header */}
        <header className="sticky top-0 z-20 flex h-[52px] items-center justify-between gap-3 border-b border-border bg-canvas/85 px-4 backdrop-blur-md sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="rounded-lg border border-border p-1.5 text-ink-muted lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-baseline gap-2.5 truncate">
              <h1 className="text-[13.5px] font-semibold tracking-tight text-ink">
                {activeNavLabel}
              </h1>
              <span className="hidden font-mono text-[11px] text-ink-subtle md:inline">
                {snapshot.kpis.skills_count} skills · {snapshot.kpis.models_count} models ·{" "}
                {snapshot.kpis.total_runs} runs
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="relative w-44 sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t(lang, "searchPlaceholder")}
                className="w-full rounded-lg border border-border bg-surface py-1.5 pr-2.5 pl-8 text-xs text-ink placeholder:text-ink-subtle focus:border-border-strong focus:outline-none"
              />
            </div>

            {boot.live && (
              <>
                <a
                  href="/api/export.html"
                  download="skillabl8-workbench.html"
                  className="hidden items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-[11.5px] font-medium text-ink-muted hover:border-border-strong hover:text-ink sm:inline-flex"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{t(lang, "exportStatic")}</span>
                </a>
                <button
                  type="button"
                  onClick={refreshSnapshot}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 py-1.5 text-[11.5px] font-medium text-ink-muted hover:border-border-strong hover:text-ink"
                  title={t(lang, "refresh")}
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                </button>
              </>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1360px] flex-1 px-4 py-5 sm:px-6">
          {tab === "matrix" && (
            <MatrixView
              snapshot={snapshot}
              lang={lang}
              query={query}
              filterTrack={filterTrack}
              filterAction={filterAction}
              selectedKey={inspected ? `${inspected.skill}::${inspected.model}` : null}
              canOperate={canOperate}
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
      </div>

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
