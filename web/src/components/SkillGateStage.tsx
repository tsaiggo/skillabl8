import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Eye,
  Pause,
  Play,
  Plus,
  RotateCw,
  Scale,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import type { DecisionAction, Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { EVIDENCE_LABEL, TRACK_META, fmtDeltaNum, fmtPct, fmtPp, t } from "../i18n";
import { ActionBadge, TrackIcon, actionTone } from "./Badges";

interface TreeGeom {
  leg1: string;
  leg2: string;
  branches: Record<string, { d: string; labelX: number; labelY: number; midX: number; midY: number }>;
}

interface Pkt {
  x: number;
  y: number;
  opacity: number;
  r: number;
  color: string;
}

function verdictKind(action: DecisionAction): "keep" | "retire" | "remove" | "review" {
  if (action === "keep" || action === "install" || action === "ship_v2") return "keep";
  if (action === "retire" || action === "retire_both") return "retire";
  if (action === "remove" || action === "keep_v1") return "remove";
  return "review";
}

function wireColor(kind: "keep" | "retire" | "remove" | "review"): string {
  switch (kind) {
    case "keep":
      return "var(--sb-good)";
    case "retire":
      return "var(--sb-retire)";
    case "remove":
      return "var(--sb-bad)";
    default:
      return "var(--sb-warn)";
  }
}

function branchPillLabel(kind: "keep" | "retire" | "remove" | "review", lang: Language): string {
  if (lang === "zh") {
    return kind === "keep"
      ? "YES · 放行"
      : kind === "retire"
        ? "已内化"
        : kind === "remove"
          ? "NO · 拦截"
          : "待复核";
  }
  return kind === "keep"
    ? "YES · PASS"
    : kind === "retire"
      ? "RETIRE"
      : kind === "remove"
        ? "NO · BLOCK"
        : "REVIEW";
}

function cardRoleLabel(kind: "keep" | "retire" | "remove" | "review", lang: Language): string {
  if (lang === "zh") {
    return kind === "keep"
      ? "ROUTED · 放行加载"
      : kind === "retire"
        ? "INTERNALIZED · 建议退役"
        : kind === "remove"
          ? "BLOCKED · 触发退化"
          : "APPROVAL · 等待盲评";
  }
  return kind === "keep"
    ? "ROUTED · PASS"
    : kind === "retire"
      ? "INTERNALIZED · RETIRE"
      : kind === "remove"
        ? "BLOCKED · REGRESSION"
        : "APPROVAL · REVIEW";
}

export function SkillGateStage({
  snapshot,
  lang,
  activeSkill,
  activeModel,
  canOperate,
  onSelectSkill,
  onSelectModel,
  onOpenReview,
  onOpenJudge,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  activeSkill: string;
  activeModel: string;
  canOperate: boolean;
  onSelectSkill: (skill: string) => void;
  onSelectModel: (model: string) => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
}) {
  const skills = snapshot.skills;
  const models = snapshot.models;
  const activeRow = snapshot.matrix[activeSkill] ?? {};
  const activeTrack: TrackId = snapshot.skill_tracks[activeSkill] ?? "workflow";
  const trackMeta = TRACK_META[activeTrack] ?? TRACK_META.workflow;
  const selectedCell: MatrixCell | undefined = activeRow[activeModel] ?? Object.values(activeRow)[0];

  const [autoPlay, setAutoPlay] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [pulseSeq, setPulseSeq] = useState(1);
  const [gateTick, setGateTick] = useState(false);
  const [phaseReached, setPhaseReached] = useState(true);
  const [topPkt, setTopPkt] = useState<Pkt | null>(null);
  const [branchPkts, setBranchPkts] = useState<Record<string, Pkt | null>>({});

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const skillRef = useRef<HTMLDivElement | null>(null);
  const runnerRef = useRef<HTMLDivElement | null>(null);
  const gateRef = useRef<HTMLDivElement | null>(null);
  const modelRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const leg1Ref = useRef<SVGPathElement | null>(null);
  const leg2Ref = useRef<SVGPathElement | null>(null);
  const branchRefs = useRef<Record<string, SVGPathElement | null>>({});

  const [geom, setGeom] = useState<TreeGeom>({ leg1: "", leg2: "", branches: {} });

  // Measure crisp Crewline orthogonal-rounded vertical decision tree paths
  const measure = useCallback(() => {
    const root = canvasRef.current;
    const sk = skillRef.current;
    const rn = runnerRef.current;
    const gt = gateRef.current;
    if (!root || !sk || !rn || !gt) return;

    const rr = root.getBoundingClientRect();
    const skR = sk.getBoundingClientRect();
    const rnR = rn.getBoundingClientRect();
    const gtR = gt.getBoundingClientRect();

    const cx = skR.left + skR.width / 2 - rr.left;
    const leg1 = `M ${cx.toFixed(1)} ${(skR.bottom - rr.top).toFixed(1)} L ${cx.toFixed(1)} ${(rnR.top - rr.top).toFixed(1)}`;
    const leg2 = `M ${cx.toFixed(1)} ${(rnR.bottom - rr.top).toFixed(1)} L ${cx.toFixed(1)} ${(gtR.top - rr.top).toFixed(1)}`;

    const gx = gtR.left + gtR.width / 2 - rr.left;
    const gy = gtR.bottom - rr.top;
    const branches: TreeGeom["branches"] = {};

    for (const model of models) {
      const mEl = modelRefs.current[model];
      if (!mEl) continue;
      const mR = mEl.getBoundingClientRect();
      const tx = mR.left + mR.width / 2 - rr.left;
      const ty = mR.top - rr.top;
      const midY = gy + Math.min(26, (ty - gy) * 0.36);
      const dx = tx - gx;
      const r = Math.min(12, Math.abs(dx) / 2, Math.max(4, (ty - gy) * 0.22));

      let d: string;
      if (Math.abs(dx) < 3) {
        d = `M ${gx.toFixed(1)} ${gy.toFixed(1)} L ${tx.toFixed(1)} ${ty.toFixed(1)}`;
      } else {
        const sgn = dx > 0 ? 1 : -1;
        d = [
          `M ${gx.toFixed(1)} ${gy.toFixed(1)}`,
          `L ${gx.toFixed(1)} ${(midY - r).toFixed(1)}`,
          `Q ${gx.toFixed(1)} ${midY.toFixed(1)} ${(gx + sgn * r).toFixed(1)} ${midY.toFixed(1)}`,
          `L ${(tx - sgn * r).toFixed(1)} ${midY.toFixed(1)}`,
          `Q ${tx.toFixed(1)} ${midY.toFixed(1)} ${tx.toFixed(1)} ${(midY + r).toFixed(1)}`,
          `L ${tx.toFixed(1)} ${ty.toFixed(1)}`,
        ].join(" ");
      }
      const pillY = midY + (ty - midY) * 0.52;
      branches[model] = {
        d,
        labelX: tx,
        labelY: pillY,
        midX: tx,
        midY: pillY,
      };
    }

    setGeom({ leg1, leg2, branches });
  }, [models]);

  useLayoutEffect(() => {
    measure();
    const el = canvasRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [measure, activeSkill, models]);

  // Trigger clean 60fps packet animation down the decision tree whenever skill or replay changes
  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setPhaseReached(true);
      setTopPkt(null);
      setBranchPkts({});
      return;
    }

    setPhaseReached(false);
    setGateTick(false);

    let raf = 0;
    let ticked = false;
    let reached = false;
    const t0 = performance.now();
    const T1 = 360;
    const T2 = 340;
    const T3 = 920;
    const TOTAL = T1 + T2 + T3;

    const frame = (now: number) => {
      const dt = now - t0;
      if (dt <= T1) {
        const p = leg1Ref.current;
        if (p) {
          const pt = p.getPointAtLength(p.getTotalLength() * (dt / T1));
          setTopPkt({ x: pt.x, y: pt.y, opacity: 1, r: 4, color: "var(--sb-ink)" });
        }
        setBranchPkts({});
      } else if (dt <= T1 + T2) {
        const p = leg2Ref.current;
        if (p) {
          const pt = p.getPointAtLength(p.getTotalLength() * ((dt - T1) / T2));
          setTopPkt({ x: pt.x, y: pt.y, opacity: 1, r: 4, color: "var(--sb-ink)" });
        }
      } else {
        setTopPkt(null);
        if (!ticked) {
          ticked = true;
          setGateTick(true);
          window.setTimeout(() => setGateTick(false), 400);
        }
        const f = Math.min(1, (dt - T1 - T2) / T3);
        const ease = 1 - Math.pow(1 - f, 2.2);
        const next: Record<string, Pkt | null> = {};

        for (const model of models) {
          const cell = activeRow[model];
          const pEl = branchRefs.current[model];
          if (!cell || !pEl) {
            next[model] = null;
            continue;
          }
          const kind = verdictKind(cell.action);
          const len = pEl.getTotalLength();
          if (kind === "keep") {
            const pt = pEl.getPointAtLength(len * ease);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: f > 0.9 ? (1 - f) * 10 : 1,
              r: 4.2,
              color: wireColor("keep"),
            };
          } else if (kind === "retire") {
            const pt = pEl.getPointAtLength(len * Math.min(0.7, ease * 0.75));
            const fade = f < 0.6 ? 1 : Math.max(0, 1 - (f - 0.6) / 0.4);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: fade,
              r: 4 + (1 - fade) * 3.5,
              color: wireColor("retire"),
            };
          } else if (kind === "remove") {
            const frac =
              f < 0.6
                ? (f / 0.6) * 0.78
                : 0.78 - Math.sin(((f - 0.6) / 0.4) * Math.PI * 0.75) * 0.16;
            const pt = pEl.getPointAtLength(len * Math.max(0, frac));
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: f < 0.78 ? 1 : Math.max(0, (1 - f) / 0.22),
              r: 4.2,
              color: wireColor("remove"),
            };
          } else {
            const pt = pEl.getPointAtLength(len * Math.min(0.55, ease * 0.6));
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: f < 0.85 ? 0.9 : Math.max(0, (1 - f) * 6),
              r: 3.8,
              color: wireColor("review"),
            };
          }
        }
        setBranchPkts(next);
        if (f >= 0.65 && !reached) {
          reached = true;
          setPhaseReached(true);
        }
      }

      if (dt < TOTAL) {
        raf = requestAnimationFrame(frame);
      } else {
        setTopPkt(null);
        setBranchPkts({});
        setPhaseReached(true);
      }
    };

    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [activeSkill, pulseSeq, models, activeRow]);

  useEffect(() => {
    if (!autoPlay || hovered || skills.length <= 1) return;
    const id = window.setInterval(() => {
      const idx = skills.indexOf(activeSkill);
      onSelectSkill(skills[(idx + 1) % skills.length]);
      setPulseSeq((n) => n + 1);
    }, 4800);
    return () => window.clearInterval(id);
  }, [autoPlay, hovered, skills, activeSkill, onSelectSkill]);

  const summaryCounts = useMemo(() => {
    let pass = 0;
    let retire = 0;
    let block = 0;
    let review = 0;
    for (const m of models) {
      const c = activeRow[m];
      if (!c) continue;
      const k = verdictKind(c.action);
      if (k === "keep") pass += 1;
      else if (k === "retire") retire += 1;
      else if (k === "remove") block += 1;
      else review += 1;
    }
    return { pass, retire, block, review };
  }, [models, activeRow]);

  if (!skills.length || !models.length) return null;

  const firstCell = Object.values(activeRow)[0];
  const totalTasks = firstCell?.tasks.length ?? 0;

  return (
    <section
      className="grid grid-cols-1 border-b border-border lg:grid-cols-[minmax(0,1fr)_328px]"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {/* Left/Center: Crewline Dotted Porcelain Decision Canvas */}
      <div className="porcelain-dots flex flex-col">
        {/* Skill Switcher Toolbar inside Canvas — Single Crisp Row */}
        <div className="flex items-center justify-between gap-2 border-b border-border/80 bg-surface/85 px-3.5 py-2 backdrop-blur-xs">
          <div className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {skills.map((sk) => {
              const on = sk === activeSkill;
              return (
                <button
                  key={sk}
                  type="button"
                  onClick={() => {
                    onSelectSkill(sk);
                    setPulseSeq((n) => n + 1);
                  }}
                  className={`shrink-0 whitespace-nowrap rounded-md px-2 py-1 font-mono text-[11px] transition-colors ${
                    on
                      ? "bg-ink font-semibold text-surface"
                      : "text-ink-muted hover:bg-surface-2 hover:text-ink"
                  }`}
                >
                  {sk}
                </button>
              );
            })}
          </div>
          <div className="flex shrink-0 items-center gap-1 border-l border-border pl-2">
            <button
              type="button"
              onClick={() => setPulseSeq((n) => n + 1)}
              className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-1 font-mono text-[10.5px] font-medium text-ink-muted hover:border-border-strong hover:text-ink"
            >
              <RotateCw className="h-3 w-3" />
              <span>{lang === "zh" ? "重放" : "REPLAY"}</span>
            </button>
            <button
              type="button"
              onClick={() => setAutoPlay((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 font-mono text-[10.5px] font-medium ${
                autoPlay
                  ? "border-good/35 bg-good-soft text-good"
                  : "border-border bg-surface text-ink-muted hover:text-ink"
              }`}
            >
              {autoPlay ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
              <span>{autoPlay ? (lang === "zh" ? "轮播中" : "AUTO") : lang === "zh" ? "轮播" : "AUTO"}</span>
            </button>
          </div>
        </div>

        {/* Vertical-to-Branching Crewline Decision Tree */}
        <div
          ref={canvasRef}
          className="relative flex flex-1 flex-col items-center justify-center px-5 py-8 sm:px-8"
        >
          {/* Dynamic SVG Connectors & Traveling Packets */}
          <svg
            className="pointer-events-none absolute inset-0 hidden h-full w-full overflow-visible sm:block"
            aria-hidden="true"
          >
            {geom.leg1 && (
              <>
                <path
                  ref={leg1Ref}
                  d={geom.leg1}
                  fill="none"
                  stroke="var(--sb-border-strong)"
                  strokeWidth="1.5"
                />
                <path
                  d={geom.leg1}
                  fill="none"
                  stroke="var(--sb-ink-subtle)"
                  strokeWidth="1.5"
                  className="wire-live"
                  opacity={0.45}
                />
              </>
            )}
            {geom.leg2 && (
              <>
                <path
                  ref={leg2Ref}
                  d={geom.leg2}
                  fill="none"
                  stroke="var(--sb-border-strong)"
                  strokeWidth="1.5"
                />
                <path
                  d={geom.leg2}
                  fill="none"
                  stroke="var(--sb-ink-subtle)"
                  strokeWidth="1.5"
                  className="wire-live"
                  opacity={0.45}
                />
              </>
            )}

            {models.map((model) => {
              const br = geom.branches[model];
              const cell = activeRow[model];
              if (!br || !cell) return null;
              const kind = verdictKind(cell.action);
              const col = wireColor(kind);
              const cls =
                kind === "keep"
                  ? "wire-live"
                  : kind === "retire"
                    ? "wire-retire"
                    : kind === "remove"
                      ? "wire-blocked"
                      : "wire-review";
              return (
                <g key={model}>
                  <path
                    ref={(el) => {
                      branchRefs.current[model] = el;
                    }}
                    d={br.d}
                    fill="none"
                    stroke={col}
                    strokeWidth={kind === "keep" ? 1.8 : 1.5}
                    opacity={0.28}
                  />
                  <path
                    d={br.d}
                    fill="none"
                    stroke={col}
                    strokeWidth={kind === "keep" ? 1.8 : 1.5}
                    className={cls}
                    opacity={kind === "keep" ? 0.9 : 0.72}
                  />
                </g>
              );
            })}

            {topPkt && (
              <circle
                cx={topPkt.x}
                cy={topPkt.y}
                r={topPkt.r}
                fill={topPkt.color}
                opacity={topPkt.opacity}
              />
            )}

            {models.map((model) => {
              const p = branchPkts[model];
              if (!p || p.opacity <= 0.02) return null;
              return (
                <g key={`bp-${model}`}>
                  <circle cx={p.x} cy={p.y} r={p.r + 3.5} fill={p.color} opacity={p.opacity * 0.22} />
                  <circle cx={p.x} cy={p.y} r={p.r} fill={p.color} opacity={p.opacity} />
                </g>
              );
            })}
          </svg>

          {/* Node 1: Candidate Skill Package */}
          <div
            ref={skillRef}
            className="node-card relative z-10 w-full max-w-[300px] overflow-hidden rounded-xl border border-border bg-surface"
          >
            <div className="flex items-center justify-between border-b border-border bg-elevated/70 px-3.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-wider text-ink-subtle">
              <span className="inline-flex items-center gap-1.5">
                <TrackIcon track={activeTrack} className="h-3 w-3 text-ink-muted" />
                <span>SKILL · {activeTrack}</span>
              </span>
              <span>SKILL.md</span>
            </div>
            <div className="px-3.5 py-3">
              <div className="text-[13.5px] font-semibold tracking-tight text-ink">
                {activeSkill}
              </div>
              <div className="mt-1 font-mono text-[10.5px] text-ink-subtle">
                {lang === "zh" ? `${trackMeta.zh} · ${trackMeta.riskZh}` : `${trackMeta.en} · ${trackMeta.riskEn}`}
              </div>
            </div>
          </div>

          {/* Crewline "+" micro node connector badge */}
          <div className="relative z-10 my-2.5 flex h-5 w-5 items-center justify-center rounded-full border border-border-strong bg-surface text-ink-subtle">
            <Plus className="h-3 w-3" />
          </div>

          {/* Node 2: Isolated Ablation Runner */}
          <div
            ref={runnerRef}
            className="node-card relative z-10 w-full max-w-[300px] overflow-hidden rounded-xl border-[1.5px] border-ink bg-surface"
          >
            <div className="flex items-center justify-between border-b border-border bg-elevated/60 px-3.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
              <span>ABLATION · ISOLATED RUNNER</span>
              <span className="text-good">PAIRED</span>
            </div>
            <div className="flex items-center justify-between gap-3 px-3.5 py-3">
              <div>
                <div className="text-[13px] font-semibold text-ink">
                  {lang === "zh" ? "基线 vs 启用 隔离对照" : "Baseline vs Enabled Trials"}
                </div>
                <div className="mt-0.5 font-mono text-[10.5px] text-ink-subtle">
                  {totalTasks} TASKS · {models.length} MODELS · READ VERIFY
                </div>
              </div>
              <span className="flex h-7 w-7 shrink-0 items-end justify-center gap-[2px] rounded-lg bg-ink p-1.5">
                <i className="block h-[42%] w-[3px] rounded-[1px] bg-good/75" />
                <i className="block h-[72%] w-[3px] rounded-[1px] bg-good/90" />
                <i className="block h-full w-[3px] rounded-[1px] bg-good" />
              </span>
            </div>
          </div>

          {/* Vertical spacer into Gate */}
          <div className="h-7" />

          {/* Floating Crewline Branch Pills positioned directly in canvasRef coordinates */}
          {models.map((model) => {
            const br = geom.branches[model];
            const cell = activeRow[model];
            if (!br || !cell) return null;
            const kind = verdictKind(cell.action);
            const tone = actionTone(cell.action);
            return (
              <span
                key={`lbl-${model}`}
                style={{ left: br.labelX, top: br.labelY }}
                className={`pointer-events-none absolute z-20 hidden -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[9.5px] font-bold tracking-wider uppercase shadow-2xs sm:inline-flex ${tone.pill}`}
              >
                {kind === "remove" && <span className="text-[10px] leading-none">×</span>}
                <span>{branchPillLabel(kind, lang)}</span>
              </span>
            );
          })}

          {/* Node 3: Signature Solid Black Crewline Decision Pill ("IF ...") */}
          <div
            ref={gateRef}
            className={`relative z-10 inline-flex items-center gap-2 rounded-full bg-ink px-5 py-2.5 text-xs font-medium text-surface shadow-md ${
              gateTick ? "anim-tick" : ""
            }`}
          >
            <span className="font-mono text-[10px] font-bold tracking-wider uppercase opacity-65">
              IF
            </span>
            <span>
              {lang === "zh"
                ? "启用 Skill 显著优于基线且无对照退化？"
                : "Skill beats baseline without regressions?"}
            </span>
          </div>

          {/* Generous Vertical Branching Wire Zone */}
          <div className="h-[72px] w-full" />

          {/* Bottom Row: Target Model Outcome Cards (Crewline Two-Tone Cards!) */}
          <div
            className={`relative z-10 grid w-full gap-3.5 ${
              models.length === 1
                ? "max-w-[280px] grid-cols-1"
                : models.length === 2
                  ? "max-w-[560px] grid-cols-1 sm:grid-cols-2"
                  : "grid-cols-1 sm:grid-cols-3"
            }`}
          >
            {models.map((model) => {
              const cell = activeRow[model];
              if (!cell) return null;
              const kind = verdictKind(cell.action);
              const tone = actionTone(cell.action);
              const isSelected = model === activeModel;
              const basePct = Math.max(0, Math.min(100, (cell.baseline_rate ?? 0) * 100));
              const enPct = Math.max(0, Math.min(100, (cell.enabled_rate ?? 0) * 100));

              const Icon =
                kind === "keep"
                  ? CheckCircle2
                  : kind === "retire"
                    ? Sparkles
                    : kind === "remove"
                      ? ShieldAlert
                      : Clock;

              return (
                <button
                  key={model}
                  ref={(el) => {
                    modelRefs.current[model] = el;
                  }}
                  type="button"
                  onClick={() => onSelectModel(model)}
                  className={`node-card group flex flex-col overflow-hidden rounded-xl border bg-surface text-left transition-all ${
                    isSelected
                      ? "border-[1.5px] border-ink ring-2 ring-ink/10"
                      : "border-border hover:border-border-strong"
                  } ${phaseReached && kind === "remove" ? "anim-hit" : ""}`}
                >
                  {/* Signature Crewline pastel tinted header band */}
                  <div
                    className={`flex items-center justify-between border-b border-border/60 px-3 py-1.5 font-mono text-[9.5px] font-bold tracking-wider uppercase ${tone.headerBg}`}
                  >
                    <span className="inline-flex items-center gap-1 truncate">
                      <Icon className="h-3 w-3 shrink-0" />
                      <span className="truncate">{cardRoleLabel(kind, lang)}</span>
                    </span>
                  </div>

                  {/* Crisp pure-white body */}
                  <div className="space-y-2.5 p-3.5">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="truncate font-mono text-xs font-semibold text-ink">
                        {model}
                      </span>
                      <span
                        className={`font-mono text-sm font-bold tracking-tight ${
                          (cell.target_delta ?? 0) > 0
                            ? "text-good"
                            : (cell.target_delta ?? 0) < 0
                              ? "text-bad"
                              : "text-ink"
                        }`}
                      >
                        {fmtPp(cell.target_delta)}
                      </span>
                    </div>

                    <div className="space-y-1">
                      <div className="relative h-1.5 overflow-hidden rounded-full bg-surface-2">
                        <div
                          className={`h-full rounded-full transition-all duration-500 ${tone.bar}`}
                          style={{ width: `${enPct}%` }}
                        />
                        <span
                          className="absolute top-0 bottom-0 w-[2px] bg-ink"
                          style={{ left: `calc(${basePct}% - 1px)` }}
                        />
                      </div>
                      <div className="flex items-center justify-between font-mono text-[10px] text-ink-subtle">
                        <span>
                          {Math.round(basePct)}% → {Math.round(enPct)}%
                        </span>
                        <span>
                          {cell.total_reads > 0
                            ? `${Math.round((100 * cell.verified_reads) / cell.total_reads)}% read`
                            : cell.effect}
                        </span>
                      </div>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Compact Canvas Legend Footer */}
          <div className="mt-6 flex flex-wrap items-center justify-center gap-4 font-mono text-[10.5px] text-ink-subtle">
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-good" />
              {summaryCounts.pass} {lang === "zh" ? "放行" : "routed"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-retire" />
              {summaryCounts.retire} {lang === "zh" ? "已内化退役" : "retired"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-bad" />
              {summaryCounts.block} {lang === "zh" ? "退化拦截" : "blocked"}
            </span>
            {summaryCounts.review > 0 && (
              <span className="inline-flex items-center gap-1.5">
                <i className="h-2 w-2 rounded-full bg-warn" />
                {summaryCounts.review} {lang === "zh" ? "待复核" : "review"}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Right Docked Crewline Inspector Panel ("SELECTED ROUTE") */}
      <aside className="flex flex-col border-t border-border bg-surface lg:border-t-0 lg:border-l">
        <div className="border-b border-border px-5 py-3.5">
          <div className="font-mono text-[10px] font-semibold uppercase tracking-widest text-ink-subtle">
            {lang === "zh" ? "SELECTED ROUTE · 选中链路详情" : "SELECTED ROUTE"}
          </div>
          {selectedCell && (
            <div className="mt-2 flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate text-sm font-semibold text-ink">{activeModel}</div>
                <div className="mt-0.5 font-mono text-[11px] text-ink-subtle">
                  {activeSkill} · #{selectedCell.run_id.slice(0, 8)}
                </div>
              </div>
              <ActionBadge action={selectedCell.action} lang={lang} compact />
            </div>
          )}
        </div>

        {selectedCell ? (
          <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
            {/* Reason Block */}
            <div className="space-y-1">
              <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                {lang === "zh" ? "判定依据" : "DECISION REASON"}
              </div>
              <div className="rounded-lg border border-border bg-canvas px-3 py-2.5 leading-relaxed text-ink-muted">
                {selectedCell.reason}
              </div>
            </div>

            {/* Structured Route Metadata Fields (Crewline Inspector aesthetic) */}
            <div className="space-y-2.5">
              <div>
                <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                  {lang === "zh" ? "基线 → 启用通过率" : "BASELINE → ENABLED"}
                </div>
                <div className="mt-1 flex items-center justify-between rounded-lg border border-border bg-surface px-3 py-2 font-mono text-xs">
                  <span className="text-ink-muted">
                    {fmtPct(selectedCell.baseline_rate)} →{" "}
                    <strong className="text-ink">{fmtPct(selectedCell.enabled_rate)}</strong>
                  </span>
                  <span
                    className={`font-bold ${
                      (selectedCell.target_delta ?? 0) > 0
                        ? "text-good"
                        : (selectedCell.target_delta ?? 0) < 0
                          ? "text-bad"
                          : "text-ink-muted"
                    }`}
                  >
                    {fmtPp(selectedCell.target_delta)}
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    {lang === "zh" ? "证据来源" : "EVIDENCE"}
                  </div>
                  <div className="mt-1 truncate rounded-lg border border-border bg-surface px-2.5 py-2 font-mono text-[11px] text-ink">
                    {EVIDENCE_LABEL[selectedCell.evidence_basis]?.[lang] ??
                      selectedCell.evidence_basis}
                  </div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    {lang === "zh" ? "读取校验" : "READS"}
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-2 font-mono text-[11px] text-ink">
                    {selectedCell.verified_reads}/{selectedCell.total_reads} verified
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    TOKENS Δ
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-2 font-mono text-[11px] text-ink">
                    {fmtDeltaNum(selectedCell.tokens_delta, "tok")}
                  </div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    LATENCY Δ
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-2 font-mono text-[11px] text-ink">
                    {fmtDeltaNum(selectedCell.latency_delta_ms, "ms")}
                  </div>
                </div>
              </div>
            </div>

            {/* Crewline Iconic Mini Vertical Histogram Card ("TASK OUTCOMES") */}
            <div className="rounded-xl border border-border bg-canvas/70 p-3.5">
              <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-subtle">
                {lang === "zh" ? "TASK OUTCOMES · 逐题胜负" : "TASK OUTCOMES"}
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2">
                <div>
                  <div className="text-[10px] text-ink-subtle">{lang === "zh" ? "净胜" : "Wins"}</div>
                  <div className="font-mono text-lg font-bold text-ink">{selectedCell.task_wins}</div>
                </div>
                <div>
                  <div className="text-[10px] text-ink-subtle">{lang === "zh" ? "持平" : "Ties"}</div>
                  <div className="font-mono text-lg font-bold text-ink">{selectedCell.ties}</div>
                </div>
                <div>
                  <div className="text-[10px] text-ink-subtle">{lang === "zh" ? "退化" : "Losses"}</div>
                  <div
                    className={`font-mono text-lg font-bold ${
                      selectedCell.task_losses > 0 ? "text-bad" : "text-ink"
                    }`}
                  >
                    {selectedCell.task_losses}
                  </div>
                </div>
              </div>

              {/* Miniature crisp vertical bar chart (one bar per task) */}
              {selectedCell.tasks.length > 0 && (
                <div className="mt-3 flex h-10 items-end gap-1.5 border-t border-border/70 pt-2.5">
                  {selectedCell.tasks.map((tk) => {
                    const delta = tk.delta ?? 0;
                    const barColor =
                      delta > 0 ? "bg-ink" : delta < 0 ? "bg-bad" : "bg-border-strong";
                    const heightPct =
                      delta > 0 ? 100 : delta < 0 ? 85 : tk.enabled_passes > 0 ? 55 : 22;
                    return (
                      <div
                        key={tk.task_id}
                        className="group relative flex h-full flex-1 flex-col justify-end"
                        title={`${tk.task_id}: ${tk.baseline_passes}/${tk.complete_pairs} → ${tk.enabled_passes}/${tk.complete_pairs} (${fmtPp(tk.delta)})`}
                      >
                        <div
                          className={`w-full rounded-t-[3px] transition-opacity group-hover:opacity-75 ${barColor}`}
                          style={{ height: `${heightPct}%` }}
                        />
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Compact per-task rows */}
              {selectedCell.tasks.length > 0 && (
                <div className="mt-2.5 max-h-36 space-y-1 overflow-y-auto border-t border-border/60 pt-2 font-mono text-[10.5px]">
                  {selectedCell.tasks.map((tk) => (
                    <div key={tk.task_id} className="flex items-center justify-between gap-2">
                      <span className="truncate text-ink-muted">{tk.task_id}</span>
                      <span className="shrink-0">
                        <span className="text-ink-subtle">
                          {tk.baseline_passes}→{tk.enabled_passes}/{tk.complete_pairs}
                        </span>
                        <span
                          className={`ml-2 font-semibold ${
                            (tk.delta ?? 0) > 0
                              ? "text-good"
                              : (tk.delta ?? 0) < 0
                                ? "text-bad"
                                : "text-ink-subtle"
                          }`}
                        >
                          {fmtPp(tk.delta)}
                        </span>
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {canOperate && selectedCell.has_manual_tasks && (
              <div className="flex gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onOpenReview(selectedCell.run_id)}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-2 font-mono text-[11px] font-medium text-ink hover:border-border-strong"
                >
                  <Eye className="h-3.5 w-3.5" />
                  <span>{t(lang, "drawerOpenReview")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onOpenJudge(selectedCell.run_id)}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-ink px-3 py-2 font-mono text-[11px] font-semibold text-surface hover:opacity-90"
                >
                  <Scale className="h-3.5 w-3.5" />
                  <span>Judge</span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="p-5 text-xs text-ink-subtle">
            {lang === "zh" ? "点击左侧任意模型节点查看详情。" : "Select a model route to inspect."}
          </div>
        )}
      </aside>
    </section>
  );
}
