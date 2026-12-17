import { useCallback, useEffect, useState } from "react";
import {
  BookOpen,
  Download,
  FlaskConical,
  GitCompare,
  Globe,
  History,
  LayoutGrid,
  Lock,
  Menu,
  Moon,
  RefreshCw,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  Unlock,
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
  const [dark, setDark] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem("skillabl8_theme");
      if (saved === "dark") return true;
      if (saved === "light") return false;
    } catch {
      // ignore
    }
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  });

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

  // If in LAN mode and sessionStorage already holds a valid operator token, auto-restore it.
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

  const modeBadge = !boot.live
    ? { label: t(lang, "modeStatic"), cls: "bg-surface-2 text-ink-muted" }
    : !boot.lan
      ? { label: t(lang, "modeLocal"), cls: "bg-good-soft text-good" }
      : authorized
        ? { label: t(lang, "modeLanOperator"), cls: "bg-good-soft text-good" }
        : { label: t(lang, "modeLanReadonly"), cls: "bg-warn-soft text-warn" };

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between p-4">
      <div className="space-y-6">
        {/* Brand */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span
              className="flex h-8 w-8 items-end justify-center gap-[2px] rounded-xl bg-ink p-1.5"
              aria-hidden="true"
            >
              <i className="block h-[40%] w-[4px] rounded-[1px] bg-good" />
              <i className="block h-[70%] w-[4px] rounded-[1px] bg-good" />
              <i className="block h-full w-[4px] rounded-[1px] bg-good" />
            </span>
            <div>
              <div className="text-sm font-bold tracking-tight text-ink">SkillAbl8</div>
              <div className="text-[11px] text-ink-subtle">{t(lang, "subtitle")}</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen(false)}
            className="rounded-lg p-1 text-ink-muted lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Mode Pill */}
        <div className="space-y-2">
          <div
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-mono text-[11px] font-semibold ${modeBadge.cls}`}
          >
            {boot.lan ? (
              authorized ? (
                <ShieldCheck className="h-3.5 w-3.5" />
              ) : (
                <Lock className="h-3.5 w-3.5" />
              )
            ) : (
              <span className="h-1.5 w-1.5 rounded-full bg-current" />
            )}
            <span>{modeBadge.label}</span>
          </div>
          {boot.live && boot.lan && !authorized && (
            <button
              type="button"
              onClick={() => setUnlockOpen(true)}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-warn/40 bg-warn-soft px-2.5 py-1.5 text-xs font-semibold text-warn hover:bg-warn/20"
            >
              <Unlock className="h-3.5 w-3.5" />
              {t(lang, "unlockOperator")}
            </button>
          )}
          {boot.live && boot.lan && authorized && (
            <button
              type="button"
              onClick={lockLanSession}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-border bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink-muted hover:text-ink"
            >
              <Lock className="h-3.5 w-3.5" />
              {t(lang, "lockOperator")}
            </button>
          )}
        </div>

        {/* Navigation */}
        <nav className="space-y-1" aria-label="Primary">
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
                  className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-xs font-medium transition-colors ${
                    active
                      ? "bg-ink text-surface shadow-xs"
                      : "text-ink-muted hover:bg-surface-2 hover:text-ink"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4 shrink-0" />
                    <span>{item.label}</span>
                  </span>
                  {item.locked ? (
                    <Lock className="h-3 w-3 opacity-60" />
                  ) : item.badge !== undefined ? (
                    <span
                      className={`rounded-md px-1.5 py-0.5 font-mono text-[10px] ${
                        active ? "bg-white/15 text-surface" : "bg-surface-2 text-ink-muted"
                      }`}
                    >
                      {item.badge}
                    </span>
                  ) : null}
                </button>
              );
            })}
        </nav>
      </div>

      {/* Bottom Utility Controls */}
      <div className="space-y-2 border-t border-border pt-3">
        {canOperate && (
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-ink-muted hover:bg-surface-2 hover:text-ink"
          >
            <Settings className="h-3.5 w-3.5" />
            <span>{t(lang, "settings")}</span>
          </button>
        )}
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setLang((l) => (l === "zh" ? "en" : "zh"))}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink-muted hover:border-border-strong hover:text-ink"
          >
            <Globe className="h-3.5 w-3.5" />
            <span>{lang === "zh" ? "EN" : "中文"}</span>
          </button>
          <button
            type="button"
            onClick={() => setDark((d) => !d)}
            className="flex items-center justify-center rounded-lg border border-border bg-canvas p-1.5 text-ink-muted hover:border-border-strong hover:text-ink"
            aria-label="Toggle theme"
          >
            {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      {/* Desktop Sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 border-r border-border bg-surface lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 flex bg-black/40 lg:hidden"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="h-full w-64 border-r border-border bg-surface shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-border bg-surface/90 px-4 py-3 backdrop-blur-md sm:px-6">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="rounded-lg border border-border p-1.5 text-ink-muted lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="relative max-w-md flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-subtle" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t(lang, "searchPlaceholder")}
                className="w-full rounded-xl border border-border bg-canvas py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-ink-subtle focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div className="flex items-center gap-2">
            {boot.live && (
              <>
                <a
                  href="/api/export.html"
                  download="skillabl8-workbench.html"
                  className="hidden items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:border-border-strong hover:text-ink sm:inline-flex"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{t(lang, "exportStatic")}</span>
                </a>
                <button
                  type="button"
                  onClick={refreshSnapshot}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:border-border-strong hover:text-ink"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                  <span className="hidden sm:inline">{t(lang, "refresh")}</span>
                </button>
              </>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1280px] flex-1 px-4 py-6 sm:px-6">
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

      {/* Right-side Inspector Drawer */}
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
