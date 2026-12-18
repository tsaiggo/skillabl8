import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  ChevronRight,
  Clock,
  Cpu,
  Eye,
  FileCode2,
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
import { describeModel } from "../modelMeta";
import { ActionBadge, TrackIcon, actionTone } from "./Badges";

export type GatePerspective = "skill" | "model";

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

type BranchKind = "keep" | "retire" | "remove" | "review" | "empty";

function verdictKind(action: DecisionAction): "keep" | "retire" | "remove" | "review" {
  if (action === "keep" || action === "install" || action === "ship_v2") return "keep";
  if (action === "retire" || action === "retire_both") return "retire";
  if (action === "remove" || action === "keep_v1") return "remove";
  return "review";
}

function wireColor(kind: BranchKind): string {
  switch (kind) {
    case "keep":
      return "var(--sb-good)";
    case "retire":
      return "var(--sb-retire)";
    case "remove":
      return "var(--sb-bad)";
    case "review":
      return "var(--sb-warn)";
    default:
      return "var(--sb-border-strong)";
  }
}

function branchPillLabel(kind: BranchKind): string {
  switch (kind) {
    case "keep":
      return "YES · PASS";
    case "retire":
      return "RETIRE";
    case "remove":
      return "NO · BLOCK";
    case "review":
      return "REVIEW";
    default:
      return "0 ITEMS";
  }
}

function cardRoleLabel(kind: "keep" | "retire" | "remove" | "review", lang: Language): string {
  if (lang === "zh") {
    return kind === "keep"
      ? "ROUTED · 放行加载"
      : kind === "retire"
        ? "INTERNALIZED · 可退役"
        : kind === "remove"
          ? "BLOCKED · REGRESSION"
          : "REVIEW · 待盲评";
  }
  return kind === "keep"
    ? "ROUTED · PASS"
    : kind === "retire"
      ? "INTERNALIZED · RETIRE"
      : kind === "remove"
        ? "BLOCKED · REGRESSION"
        : "APPROVAL · REVIEW";
}

interface BucketItem {
  skill: string;
  cell: MatrixCell;
  kind: "keep" | "retire" | "remove" | "review";
}

export function SkillGateStage({
  snapshot,
  lang,
  perspective,
  activeSkill,
  activeModel,
  canOperate,
  onSelectSkill,
  onSelectModel,
  onOpenReview,
  onOpenJudge,
  onInspectCase,
  onInspectSuite,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  perspective: GatePerspective;
  activeSkill: string;
  activeModel: string;
  canOperate: boolean;
  onSelectSkill: (skill: string) => void;
  onSelectModel: (model: string) => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
  onInspectCase: (runId: string, model: string, taskId: string) => void;
  onInspectSuite: (runId: string) => void;
}) {
  const skills = snapshot.skills;
  const models = snapshot.models;
  const activeRow = snapshot.matrix[activeSkill] ?? {};
  const activeTrack: TrackId = snapshot.skill_tracks[activeSkill] ?? "workflow";
  const trackMeta = TRACK_META[activeTrack] ?? TRACK_META.workflow;
  const selectedCell: MatrixCell | undefined = activeRow[activeModel] ?? Object.values(activeRow)[0];
  const activeModelMeta = describeModel(activeModel);

  // Model-centric buckets (By Model perspective)
  const modelBuckets = useMemo(() => {
    const pass: BucketItem[] = [];
    const mid: BucketItem[] = [];
    const block: BucketItem[] = [];
    let deltaSum = 0;
    let deltaCount = 0;
    for (const sk of skills) {
      const cell = snapshot.matrix[sk]?.[activeModel];
      if (!cell) continue;
      if (cell.target_delta != null) {
        deltaSum += cell.target_delta;
        deltaCount += 1;
      }
      const kind = verdictKind(cell.action);
      const item: BucketItem = { skill: sk, cell, kind };
      if (kind === "keep") pass.push(item);
      else if (kind === "remove") block.push(item);
      else mid.push(item);
    }
    pass.sort((a, b) => (b.cell.target_delta ?? 0) - (a.cell.target_delta ?? 0));
    mid.sort((a, b) => (b.cell.target_delta ?? 0) - (a.cell.target_delta ?? 0));
    block.sort((a, b) => (a.cell.target_delta ?? 0) - (b.cell.target_delta ?? 0));
    const hasRetire = mid.some((i) => i.kind === "retire");
    const hasReview = mid.some((i) => i.kind === "review");
    const midKind: BranchKind = hasRetire ? "retire" : hasReview ? "review" : "empty";
    return {
      pass,
      mid,
      block,
      midKind,
      total: pass.length + mid.length + block.length,
      avgDelta: deltaCount ? deltaSum / deltaCount : null,
    };
  }, [skills, snapshot.matrix, activeModel]);

  // Unified list of branch keys & kinds for both Skill View and Model View
  const branchSpecs = useMemo<Array<{ key: string; kind: BranchKind }>>(() => {
    if (perspective === "skill") {
      return models
        .filter((m) => Boolean(activeRow[m]))
        .map((m) => ({ key: m, kind: verdictKind(activeRow[m].action) }));
    }
    return [
      { key: "bucket-pass", kind: modelBuckets.pass.length ? "keep" : "empty" },
      { key: "bucket-mid", kind: modelBuckets.midKind },
      { key: "bucket-block", kind: modelBuckets.block.length ? "remove" : "empty" },
    ];
  }, [perspective, models, activeRow, modelBuckets]);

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
  const targetRefs = useRef<Record<string, HTMLElement | null>>({});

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

    for (const spec of branchSpecs) {
      const el = targetRefs.current[spec.key];
      if (!el) continue;
      const mR = el.getBoundingClientRect();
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
      branches[spec.key] = {
        d,
        labelX: tx,
        labelY: pillY,
        midX: tx,
        midY: pillY,
      };
    }

    setGeom({ leg1, leg2, branches });
  }, [branchSpecs]);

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
  }, [measure, activeSkill, activeModel, perspective]);

  // 60fps packet animation down the decision tree whenever focus, perspective, or replay changes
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
    const T1 = 340;
    const T2 = 320;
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

        for (const spec of branchSpecs) {
          const pEl = branchRefs.current[spec.key];
          if (!pEl || spec.kind === "empty") {
            next[spec.key] = null;
            continue;
          }
          const len = pEl.getTotalLength();
          if (spec.kind === "keep") {
            const pt = pEl.getPointAtLength(len * ease);
            next[spec.key] = {
              x: pt.x,
              y: pt.y,
              opacity: f > 0.9 ? (1 - f) * 10 : 1,
              r: 4.2,
              color: wireColor("keep"),
            };
          } else if (spec.kind === "retire") {
            const pt = pEl.getPointAtLength(len * Math.min(0.7, ease * 0.75));
            const fade = f < 0.6 ? 1 : Math.max(0, 1 - (f - 0.6) / 0.4);
            next[spec.key] = {
              x: pt.x,
              y: pt.y,
              opacity: fade,
              r: 4 + (1 - fade) * 3.5,
              color: wireColor("retire"),
            };
          } else if (spec.kind === "remove") {
            const frac =
              f < 0.6
                ? (f / 0.6) * 0.78
                : 0.78 - Math.sin(((f - 0.6) / 0.4) * Math.PI * 0.75) * 0.16;
            const pt = pEl.getPointAtLength(len * Math.max(0, frac));
            next[spec.key] = {
              x: pt.x,
              y: pt.y,
              opacity: f < 0.78 ? 1 : Math.max(0, (1 - f) / 0.22),
              r: 4.2,
              color: wireColor("remove"),
            };
          } else {
            const pt = pEl.getPointAtLength(len * Math.min(0.55, ease * 0.6));
            next[spec.key] = {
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
  }, [activeSkill, activeModel, perspective, pulseSeq, branchSpecs]);

  // Auto-cycle either skills or models depending on active perspective
  useEffect(() => {
    if (!autoPlay || hovered) return;
    if (perspective === "skill" && skills.length > 1) {
      const id = window.setInterval(() => {
        const idx = skills.indexOf(activeSkill);
        onSelectSkill(skills[(idx + 1) % skills.length]);
        setPulseSeq((n) => n + 1);
      }, 4800);
      return () => window.clearInterval(id);
    }
    if (perspective === "model" && models.length > 1) {
      const id = window.setInterval(() => {
        const idx = models.indexOf(activeModel);
        onSelectModel(models[(idx + 1) % models.length]);
        setPulseSeq((n) => n + 1);
      }, 4800);
      return () => window.clearInterval(id);
    }
  }, [autoPlay, hovered, perspective, skills, models, activeSkill, activeModel, onSelectSkill, onSelectModel]);

  const summaryCounts = useMemo(() => {
    if (perspective === "model") {
      return {
        pass: modelBuckets.pass.length,
        retire: modelBuckets.mid.filter((i) => i.kind === "retire").length,
        block: modelBuckets.block.length,
        review: modelBuckets.mid.filter((i) => i.kind === "review").length,
      };
    }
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
  }, [perspective, modelBuckets, models, activeRow]);

  if (!skills.length || !models.length) return null;

  const firstCell = selectedCell ?? Object.values(activeRow)[0];
  const suiteTargets = firstCell?.suite_targets ?? firstCell?.tasks.length ?? 0;
  const suiteControls = firstCell?.suite_controls ?? 0;
  const suiteRuns = firstCell?.runs ?? 1;
  const suiteEvaluators = firstCell?.evaluators ?? [];
  const suiteLabel = firstCell?.benchmark_id
    ? `pack:${firstCell.benchmark_id}`
    : firstCell?.suite_source || "suite";

  return (
    <section
      className="grid grid-cols-1 border-b border-border lg:grid-cols-[minmax(0,1fr)_336px]"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {/* Left/Center: Crewline Dotted Porcelain Decision Canvas */}
      <div className="porcelain-dots flex flex-col">
        {/* Single-Row Entity Switcher Toolbar inside Canvas */}
        <div className="flex items-center justify-between gap-2 border-b border-border/80 bg-surface/90 px-3.5 py-2 backdrop-blur-xs">
          {/* Entity Pills (Skills or Models) */}
          <div className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {perspective === "skill"
              ? skills.map((sk) => {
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
                })
              : models.map((m) => {
                  const on = m === activeModel;
                  const meta = describeModel(m);
                  return (
                    <button
                      key={m}
                      type="button"
                      onClick={() => {
                        onSelectModel(m);
                        setPulseSeq((n) => n + 1);
                      }}
                      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1 font-mono text-[11px] transition-colors ${
                        on
                          ? "bg-ink font-semibold text-surface"
                          : "text-ink-muted hover:bg-surface-2 hover:text-ink"
                      }`}
                    >
                      <span>{m}</span>
                      {meta.tier && (
                        <span
                          className={`text-[9.5px] uppercase ${
                            on ? "opacity-70" : "text-ink-subtle"
                          }`}
                        >
                          {meta.tier}
                        </span>
                      )}
                    </button>
                  );
                })}
          </div>

          {/* Replay & Auto Controls */}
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
          className="relative flex flex-1 flex-col items-center justify-center px-5 py-7 sm:px-7"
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

            {branchSpecs.map((spec) => {
              const br = geom.branches[spec.key];
              if (!br) return null;
              const col = wireColor(spec.kind);
              const cls =
                spec.kind === "keep"
                  ? "wire-live"
                  : spec.kind === "retire"
                    ? "wire-retire"
                    : spec.kind === "remove"
                      ? "wire-blocked"
                      : spec.kind === "review"
                        ? "wire-review"
                        : "wire-blocked";
              return (
                <g key={spec.key}>
                  <path
                    ref={(el) => {
                      branchRefs.current[spec.key] = el;
                    }}
                    d={br.d}
                    fill="none"
                    stroke={col}
                    strokeWidth={spec.kind === "keep" ? 1.8 : 1.5}
                    opacity={spec.kind === "empty" ? 0.35 : 0.28}
                  />
                  {spec.kind !== "empty" && (
                    <path
                      d={br.d}
                      fill="none"
                      stroke={col}
                      strokeWidth={spec.kind === "keep" ? 1.8 : 1.5}
                      className={cls}
                      opacity={spec.kind === "keep" ? 0.9 : 0.72}
                    />
                  )}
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

            {branchSpecs.map((spec) => {
              const p = branchPkts[spec.key];
              if (!p || p.opacity <= 0.02) return null;
              return (
                <g key={`bp-${spec.key}`}>
                  <circle cx={p.x} cy={p.y} r={p.r + 3.5} fill={p.color} opacity={p.opacity * 0.22} />
                  <circle cx={p.x} cy={p.y} r={p.r} fill={p.color} opacity={p.opacity} />
                </g>
              );
            })}
          </svg>

          {/* Floating Crewline Branch Pills positioned directly in canvasRef coordinates */}
          {branchSpecs.map((spec) => {
            const br = geom.branches[spec.key];
            if (!br) return null;
            const pillCls =
              spec.kind === "empty"
                ? "border-border bg-surface text-ink-subtle"
                : actionTone(
                    spec.kind === "keep"
                      ? "keep"
                      : spec.kind === "retire"
                        ? "retire"
                        : spec.kind === "remove"
                          ? "remove"
                          : "review",
                  ).pill;
            return (
              <span
                key={`lbl-${spec.key}`}
                style={{ left: br.labelX, top: br.labelY }}
                className={`pointer-events-none absolute z-20 hidden -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[9.5px] font-bold tracking-wider uppercase shadow-2xs sm:inline-flex ${pillCls}`}
              >
                {spec.kind === "remove" && <span className="text-[10px] leading-none">×</span>}
                <span>{branchPillLabel(spec.kind)}</span>
              </span>
            );
          })}

          {/* Node 1: Candidate Skill (Skill View) OR Target Model (Model View) */}
          {perspective === "skill" ? (
            <div
              ref={skillRef}
              className="node-card relative z-10 w-full max-w-[310px] overflow-hidden rounded-xl border border-border bg-surface"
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
          ) : (
            <div
              ref={skillRef}
              className="node-card relative z-10 w-full max-w-[310px] overflow-hidden rounded-xl border border-border bg-surface"
            >
              <div className="flex items-center justify-between border-b border-border bg-elevated/70 px-3.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-wider text-ink-subtle">
                <span className="inline-flex items-center gap-1.5">
                  <Cpu className="h-3 w-3 text-ink-muted" />
                  <span>TARGET MODEL</span>
                </span>
                <span>{activeModelMeta.badge}</span>
              </div>
              <div className="flex items-baseline justify-between gap-3 px-3.5 py-3">
                <div>
                  <div className="font-mono text-[14px] font-semibold tracking-tight text-ink">
                    {activeModel}
                  </div>
                  <div className="mt-0.5 font-mono text-[10.5px] text-ink-subtle">
                    {modelBuckets.total} skills evaluated
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-mono text-[9.5px] uppercase tracking-wider text-ink-subtle">
                    Avg Lift
                  </div>
                  <div
                    className={`font-mono text-sm font-bold ${
                      (modelBuckets.avgDelta ?? 0) > 0
                        ? "text-good"
                        : (modelBuckets.avgDelta ?? 0) < 0
                          ? "text-bad"
                          : "text-ink"
                    }`}
                  >
                    {fmtPp(modelBuckets.avgDelta)}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Crewline "+" micro node connector badge */}
          <div className="relative z-10 my-2.5 flex h-5 w-5 items-center justify-center rounded-full border border-border-strong bg-surface text-ink-subtle">
            <Plus className="h-3 w-3" />
          </div>

          {/* Node 2: Isolated Ablation Runner (Clickable to open full Eval Suite Dataset!) */}
          <div
            ref={runnerRef}
            onClick={() => {
              if (selectedCell) onInspectSuite(selectedCell.run_id);
            }}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if ((e.key === "Enter" || e.key === " ") && selectedCell) {
                e.preventDefault();
                onInspectSuite(selectedCell.run_id);
              }
            }}
            className="node-card group relative z-10 w-full max-w-[310px] cursor-pointer overflow-hidden rounded-xl border-[1.5px] border-ink bg-surface transition-transform hover:-translate-y-[1px]"
          >
            <div className="flex items-center justify-between border-b border-border bg-elevated/60 px-3.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
              <span>ABLATION · ISOLATED RUNNER</span>
              <span className="inline-flex items-center gap-1 text-good">
                <span>{suiteRuns}× PAIRED</span>
              </span>
            </div>
            <div className="flex items-center justify-between gap-3 px-3.5 py-3">
              <div className="min-w-0">
                <div className="text-[13px] font-semibold text-ink">
                  {lang === "zh" ? "Baseline vs Skill 隔离对照" : "Baseline vs Enabled Trials"}
                </div>
                <div className="mt-0.5 truncate font-mono text-[10px] text-ink-subtle">
                  {perspective === "skill"
                    ? `${suiteTargets} TARGETS${suiteControls ? ` + ${suiteControls} CTRL` : ""} · ${models.length} MODELS`
                    : `${modelBuckets.total} SKILLS · PAIRED · READ VERIFY`}
                </div>
                <div className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] text-ink-muted group-hover:text-ink">
                  <FileCode2 className="h-3 w-3" />
                  <span>{lang === "zh" ? "查看测试集" : "Inspect Eval Suite"}</span>
                  <ChevronRight className="h-3 w-3" />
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
          <div className="h-6" />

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
              {perspective === "skill"
                ? lang === "zh"
                  ? "启用 Skill 显著优于 Baseline 且无 Regression？"
                  : "Skill beats baseline without regressions?"
                : lang === "zh"
                  ? `Skill 在 ${activeModel} 上显著优于 Baseline 且无 Regression？`
                  : `Skill beats ${activeModel} baseline without regressions?`}
            </span>
          </div>

          {/* Generous Vertical Branching Wire Zone */}
          <div className="h-[72px] w-full" />

          {/* Bottom Row: Target Model Cards (Skill View) OR 3 Verdict Bucket Cards (Model View) */}
          {perspective === "skill" ? (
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
                const meta = describeModel(model);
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
                      targetRefs.current[model] = el;
                    }}
                    type="button"
                    onClick={() => onSelectModel(model)}
                    className={`node-card group flex flex-col overflow-hidden rounded-xl border bg-surface text-left transition-all ${
                      isSelected
                        ? "border-[1.5px] border-ink ring-2 ring-ink/10"
                        : "border-border hover:border-border-strong"
                    } ${phaseReached && kind === "remove" ? "anim-hit" : ""}`}
                  >
                    <div
                      className={`flex items-center justify-between border-b border-border/60 px-3 py-1.5 font-mono text-[9.5px] font-bold tracking-wider uppercase ${tone.headerBg}`}
                    >
                      <span className="inline-flex items-center gap-1 truncate">
                        <Icon className="h-3 w-3 shrink-0" />
                        <span className="truncate">{cardRoleLabel(kind, lang)}</span>
                      </span>
                    </div>

                    <div className="space-y-2.5 p-3.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate font-mono text-xs font-semibold text-ink">
                            {model}
                          </div>
                          <div className="mt-0.5 truncate font-mono text-[9.5px] text-ink-subtle">
                            {meta.badge}
                          </div>
                        </div>
                        <span
                          className={`shrink-0 font-mono text-sm font-bold tracking-tight ${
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
          ) : (
            /* Model View: 3 Scalable Crewline Verdict Bucket Cards */
            <div className="relative z-10 grid w-full grid-cols-1 gap-3.5 sm:grid-cols-3">
              {/* Bucket 1: PASS / Recommended */}
              <div
                ref={(el) => {
                  targetRefs.current["bucket-pass"] = el;
                }}
                className="node-card flex flex-col overflow-hidden rounded-xl border border-border bg-surface"
              >
                <div className="flex items-center justify-between border-b border-border/60 bg-good-soft/80 px-3 py-1.5 font-mono text-[9.5px] font-bold tracking-wider text-good uppercase">
                  <span className="inline-flex items-center gap-1">
                    <CheckCircle2 className="h-3 w-3" />
                    <span>{lang === "zh" ? "ROUTED · 推荐安装" : "ROUTED · INSTALL"}</span>
                  </span>
                  <span>{modelBuckets.pass.length}</span>
                </div>
                <div className="flex-1 space-y-1 p-2">
                  {modelBuckets.pass.length === 0 ? (
                    <div className="px-2 py-4 text-center font-mono text-[10.5px] text-ink-subtle">
                      0 passing skills
                    </div>
                  ) : (
                    modelBuckets.pass.map((item) => {
                      const on = item.skill === activeSkill;
                      return (
                        <button
                          key={item.skill}
                          type="button"
                          onClick={() => onSelectSkill(item.skill)}
                          className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left font-mono text-[11px] transition-colors ${
                            on
                              ? "border-ink bg-elevated font-semibold text-ink"
                              : "border-transparent hover:border-border hover:bg-canvas text-ink-muted"
                          }`}
                        >
                          <span className="truncate text-ink">{item.skill}</span>
                          <span className="shrink-0 font-bold text-good">
                            {fmtPp(item.cell.target_delta)}
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Bucket 2: RETIRE / REVIEW */}
              <div
                ref={(el) => {
                  targetRefs.current["bucket-mid"] = el;
                }}
                className="node-card flex flex-col overflow-hidden rounded-xl border border-border bg-surface"
              >
                <div
                  className={`flex items-center justify-between border-b border-border/60 px-3 py-1.5 font-mono text-[9.5px] font-bold tracking-wider uppercase ${
                    modelBuckets.midKind === "retire"
                      ? "bg-retire-soft/80 text-retire"
                      : modelBuckets.midKind === "review"
                        ? "bg-warn-soft/90 text-warn"
                        : "bg-elevated/80 text-ink-subtle"
                  }`}
                >
                  <span className="inline-flex items-center gap-1">
                    {modelBuckets.midKind === "review" ? (
                      <Clock className="h-3 w-3" />
                    ) : (
                      <Sparkles className="h-3 w-3" />
                    )}
                    <span>
                      {modelBuckets.midKind === "retire"
                        ? lang === "zh"
                          ? "INTERNALIZED · 可退役"
                          : "INTERNALIZED · RETIRE"
                        : modelBuckets.midKind === "review"
                          ? lang === "zh"
                            ? "REVIEW · 待复核"
                            : "PENDING · REVIEW"
                          : "RETIRE / REVIEW"}
                    </span>
                  </span>
                  <span>{modelBuckets.mid.length}</span>
                </div>
                <div className="flex-1 space-y-1 p-2">
                  {modelBuckets.mid.length === 0 ? (
                    <div className="px-2 py-4 text-center font-mono text-[10.5px] text-ink-subtle">
                      0 retired or pending
                    </div>
                  ) : (
                    modelBuckets.mid.map((item) => {
                      const on = item.skill === activeSkill;
                      return (
                        <button
                          key={item.skill}
                          type="button"
                          onClick={() => onSelectSkill(item.skill)}
                          className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left font-mono text-[11px] transition-colors ${
                            on
                              ? "border-ink bg-elevated font-semibold text-ink"
                              : "border-transparent hover:border-border hover:bg-canvas text-ink-muted"
                          }`}
                        >
                          <span className="truncate text-ink">{item.skill}</span>
                          <span
                            className={`shrink-0 text-[10px] font-bold ${
                              item.kind === "retire" ? "text-retire" : "text-warn"
                            }`}
                          >
                            {item.kind === "retire" ? "RETIRE" : fmtPp(item.cell.target_delta)}
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Bucket 3: BLOCK / Regressions */}
              <div
                ref={(el) => {
                  targetRefs.current["bucket-block"] = el;
                }}
                className={`node-card flex flex-col overflow-hidden rounded-xl border border-border bg-surface ${
                  phaseReached && modelBuckets.block.length > 0 ? "anim-hit" : ""
                }`}
              >
                <div
                  className={`flex items-center justify-between border-b border-border/60 px-3 py-1.5 font-mono text-[9.5px] font-bold tracking-wider uppercase ${
                    modelBuckets.block.length > 0
                      ? "bg-bad-soft/85 text-bad"
                      : "bg-elevated/80 text-ink-subtle"
                  }`}
                >
                  <span className="inline-flex items-center gap-1">
                    <ShieldAlert className="h-3 w-3" />
                    <span>{lang === "zh" ? "BLOCKED · REGRESSION" : "BLOCKED · REMOVE"}</span>
                  </span>
                  <span>{modelBuckets.block.length}</span>
                </div>
                <div className="flex-1 space-y-1 p-2">
                  {modelBuckets.block.length === 0 ? (
                    <div className="px-2 py-4 text-center font-mono text-[10.5px] text-ink-subtle">
                      0 regressions detected
                    </div>
                  ) : (
                    modelBuckets.block.map((item) => {
                      const on = item.skill === activeSkill;
                      return (
                        <button
                          key={item.skill}
                          type="button"
                          onClick={() => onSelectSkill(item.skill)}
                          className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-left font-mono text-[11px] transition-colors ${
                            on
                              ? "border-ink bg-elevated font-semibold text-ink"
                              : "border-transparent hover:border-border hover:bg-canvas text-ink-muted"
                          }`}
                        >
                          <span className="truncate text-ink">{item.skill}</span>
                          <span className="shrink-0 font-bold text-bad">
                            {fmtPp(item.cell.target_delta)}
                          </span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Compact Canvas Legend Footer */}
          <div className="mt-5 flex flex-wrap items-center justify-center gap-4 font-mono text-[10.5px] text-ink-subtle">
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-good" />
              {summaryCounts.pass} PASS
            </span>
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-retire" />
              {summaryCounts.retire} RETIRE
            </span>
            <span className="inline-flex items-center gap-1.5">
              <i className="h-2 w-2 rounded-full bg-bad" />
              {summaryCounts.block} BLOCK
            </span>
            {summaryCounts.review > 0 && (
              <span className="inline-flex items-center gap-1.5">
                <i className="h-2 w-2 rounded-full bg-warn" />
                {summaryCounts.review} REVIEW
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Right Docked Crewline Inspector Panel ("SELECTED ROUTE") */}
      <aside className="flex flex-col border-t border-border bg-surface lg:border-t-0 lg:border-l">
        <div className="border-b border-border px-5 py-3.5">
          <div className="font-mono text-[10px] font-semibold uppercase tracking-widest text-ink-subtle">
            SELECTED ROUTE
          </div>
          {selectedCell && (
            <div className="mt-2 flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="truncate font-mono text-sm font-semibold text-ink">
                    {activeModel}
                  </span>
                  {activeModelMeta.tier && (
                    <span className="shrink-0 rounded border border-border bg-canvas px-1.5 py-0.5 font-mono text-[9.5px] text-ink-subtle">
                      {activeModelMeta.tier}
                    </span>
                  )}
                </div>
                <div className="mt-0.5 truncate font-mono text-[11px] text-ink-subtle">
                  {activeSkill} · #{selectedCell.run_id.slice(0, 8)}
                </div>
              </div>
              <ActionBadge action={selectedCell.action} lang={lang} compact />
            </div>
          )}
        </div>

        {selectedCell ? (
          <div className="flex-1 space-y-3.5 overflow-y-auto px-5 py-4 text-xs">
            {/* Reason Block */}
            <div className="space-y-1">
              <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                {lang === "zh" ? "VERDICT 依据" : "DECISION REASON"}
              </div>
              <div className="rounded-lg border border-border bg-canvas px-3 py-2 leading-relaxed text-ink-muted">
                {selectedCell.reason}
              </div>
            </div>

            {/* Eval Suite Metadata Card (Clickable to inspect full dataset!) */}
            <div className="space-y-1">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                  EVAL SUITE
                </span>
                <button
                  type="button"
                  onClick={() => onInspectSuite(selectedCell.run_id)}
                  className="inline-flex items-center gap-0.5 font-mono text-[10px] font-semibold text-ink hover:underline"
                >
                  <span>{lang === "zh" ? "查看题集" : "Inspect"}</span>
                  <ChevronRight className="h-3 w-3" />
                </button>
              </div>
              <button
                type="button"
                onClick={() => onInspectSuite(selectedCell.run_id)}
                className="flex w-full items-center justify-between gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-left font-mono text-[11px] transition-colors hover:border-border-strong hover:bg-canvas"
              >
                <span className="truncate text-ink">
                  {suiteTargets} targets
                  {suiteControls > 0 ? ` + ${suiteControls} ctrl` : ""} · {suiteRuns}×
                </span>
                <span className="shrink-0 rounded bg-elevated px-1.5 py-0.5 text-[10px] text-ink-muted">
                  {suiteEvaluators.length ? suiteEvaluators.join(",") : suiteLabel}
                </span>
              </button>
            </div>

            {/* Structured Route Metadata Fields */}
            <div className="space-y-2">
              <div>
                <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                  BASELINE → SKILL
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
                    EVIDENCE
                  </div>
                  <div className="mt-1 truncate rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink">
                    {EVIDENCE_LABEL[selectedCell.evidence_basis]?.[lang] ??
                      selectedCell.evidence_basis}
                  </div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    SKILL READ
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink">
                    {selectedCell.verified_reads}/{selectedCell.total_reads} verified
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    TOKENS Δ
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink">
                    {fmtDeltaNum(selectedCell.tokens_delta, "tok")}
                  </div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-ink-subtle">
                    LATENCY Δ
                  </div>
                  <div className="mt-1 rounded-lg border border-border bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink">
                    {fmtDeltaNum(selectedCell.latency_delta_ms, "ms")}
                  </div>
                </div>
              </div>
            </div>

            {/* Crewline Mini Vertical Histogram Card ("TASK OUTCOMES") — Click any task to inspect Case Evidence! */}
            <div className="rounded-xl border border-border bg-canvas/70 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-subtle">
                  TASK OUTCOMES
                </span>
                <span className="font-mono text-[9.5px] text-ink-subtle">
                  {lang === "zh" ? "点单题看对比" : "Click for diff"}
                </span>
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2">
                <div>
                  <div className="font-mono text-[10px] text-ink-subtle">Wins</div>
                  <div className="font-mono text-lg font-bold text-ink">{selectedCell.task_wins}</div>
                </div>
                <div>
                  <div className="font-mono text-[10px] text-ink-subtle">Ties</div>
                  <div className="font-mono text-lg font-bold text-ink">{selectedCell.ties}</div>
                </div>
                <div>
                  <div className="font-mono text-[10px] text-ink-subtle">Losses</div>
                  <div
                    className={`font-mono text-lg font-bold ${
                      selectedCell.task_losses > 0 ? "text-bad" : "text-ink"
                    }`}
                  >
                    {selectedCell.task_losses}
                  </div>
                </div>
              </div>

              {selectedCell.tasks.length > 0 && (
                <div className="mt-3 flex h-10 items-end gap-1.5 border-t border-border/70 pt-2.5">
                  {selectedCell.tasks.map((tk) => {
                    const delta = tk.delta ?? 0;
                    const barColor =
                      delta > 0 ? "bg-ink" : delta < 0 ? "bg-bad" : "bg-border-strong";
                    const heightPct =
                      delta > 0 ? 100 : delta < 0 ? 85 : tk.enabled_passes > 0 ? 55 : 22;
                    return (
                      <button
                        key={tk.task_id}
                        type="button"
                        onClick={() => onInspectCase(selectedCell.run_id, activeModel, tk.task_id)}
                        className="group relative flex h-full flex-1 flex-col justify-end"
                        title={`${tk.task_id}: ${tk.baseline_passes}/${tk.complete_pairs} → ${tk.enabled_passes}/${tk.complete_pairs} (${fmtPp(tk.delta)})`}
                      >
                        <div
                          className={`w-full rounded-t-[3px] transition-opacity group-hover:opacity-70 ${barColor}`}
                          style={{ height: `${heightPct}%` }}
                        />
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Clickable Per-Task Rows */}
              {selectedCell.tasks.length > 0 && (
                <div className="mt-2.5 max-h-40 space-y-0.5 overflow-y-auto border-t border-border/60 pt-2 font-mono text-[10.5px]">
                  {selectedCell.tasks.map((tk) => (
                    <button
                      key={tk.task_id}
                      type="button"
                      onClick={() => onInspectCase(selectedCell.run_id, activeModel, tk.task_id)}
                      className="group flex w-full items-center justify-between gap-1.5 rounded-md px-1.5 py-1 text-left transition-colors hover:bg-surface"
                    >
                      <span className="truncate text-ink-muted group-hover:text-ink">
                        {tk.task_id}
                      </span>
                      <span className="inline-flex shrink-0 items-center gap-1.5">
                        <span className="text-ink-subtle">
                          {tk.baseline_passes}→{tk.enabled_passes}/{tk.complete_pairs}
                        </span>
                        <span
                          className={`whitespace-nowrap text-right font-semibold ${
                            (tk.delta ?? 0) > 0
                              ? "text-good"
                              : (tk.delta ?? 0) < 0
                                ? "text-bad"
                                : "text-ink-subtle"
                          }`}
                        >
                          {fmtPp(tk.delta)}
                        </span>
                        <ChevronRight className="h-3 w-3 text-ink-subtle opacity-45 transition-transform group-hover:translate-x-0.5 group-hover:text-ink group-hover:opacity-100" />
                      </span>
                    </button>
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
            {lang === "zh" ? "点击左侧任意模型或 Skill 节点查看详情。" : "Select a route to inspect."}
          </div>
        )}
      </aside>
    </section>
  );
}
