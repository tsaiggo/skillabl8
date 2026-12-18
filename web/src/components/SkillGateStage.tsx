import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUpRight,
  Cpu,
  Eye,
  Layers,
  RotateCw,
  Scale,
} from "lucide-react";
import type { DecisionAction, Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtDeltaNum, fmtPct, fmtPp, ppTooltip, t } from "../i18n";
import { describeModel } from "../modelMeta";
import { ActionBadge, ActionDot, actionTone } from "./Badges";

export type GatePerspective = "skill" | "model";

interface TreeGeom {
  leg1: string;
  branches: Record<string, { d: string; labelX: number; labelY: number }>;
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
      return "PASS";
    case "retire":
      return "RETIRE";
    case "remove":
      return "BLOCK";
    case "review":
      return "REVIEW";
    default:
      return "NONE";
  }
}

function shortTaskCode(taskId: string, skill: string): string {
  const prefix = `${skill}-`;
  return taskId.startsWith(prefix) ? taskId.slice(prefix.length) : taskId;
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
  onPerspectiveChange,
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
  onPerspectiveChange: (p: GatePerspective) => void;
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

  const [pulseSeq, setPulseSeq] = useState(1);
  const [gateTick, setGateTick] = useState(false);
  const [phaseReached, setPhaseReached] = useState(true);
  const [topPkt, setTopPkt] = useState<Pkt | null>(null);
  const [branchPkts, setBranchPkts] = useState<Record<string, Pkt | null>>({});

  const canvasRef = useRef<HTMLDivElement | null>(null);
  const sourceRef = useRef<HTMLDivElement | null>(null);
  const gateRef = useRef<HTMLDivElement | null>(null);
  const targetRefs = useRef<Record<string, HTMLElement | null>>({});

  const leg1Ref = useRef<SVGPathElement | null>(null);
  const branchRefs = useRef<Record<string, SVGPathElement | null>>({});

  const [geom, setGeom] = useState<TreeGeom>({ leg1: "", branches: {} });

  const measure = useCallback(() => {
    const root = canvasRef.current;
    const src = sourceRef.current;
    const gt = gateRef.current;
    if (!root || !src || !gt) return;

    const rr = root.getBoundingClientRect();
    const sR = src.getBoundingClientRect();
    const gR = gt.getBoundingClientRect();

    const cx = sR.left + sR.width / 2 - rr.left;
    const leg1 = `M ${cx.toFixed(1)} ${(sR.bottom - rr.top).toFixed(1)} L ${cx.toFixed(1)} ${(gR.top - rr.top).toFixed(1)}`;

    const gx = gR.left + gR.width / 2 - rr.left;
    const gy = gR.bottom - rr.top;
    const branches: TreeGeom["branches"] = {};

    for (const spec of branchSpecs) {
      const el = targetRefs.current[spec.key];
      if (!el) continue;
      const mR = el.getBoundingClientRect();
      const tx = mR.left + mR.width / 2 - rr.left;
      const ty = mR.top - rr.top;
      const midY = gy + Math.min(28, (ty - gy) * 0.36);
      const dx = tx - gx;
      const r = Math.min(14, Math.abs(dx) / 2, Math.max(4, (ty - gy) * 0.22));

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
      branches[spec.key] = {
        d,
        labelX: tx,
        labelY: midY + (ty - midY) * 0.52,
      };
    }

    setGeom({ leg1, branches });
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
    const T2 = 900;
    const TOTAL = T1 + T2;

    const frame = (now: number) => {
      const dt = now - t0;
      if (dt <= T1) {
        const p = leg1Ref.current;
        if (p) {
          const pt = p.getPointAtLength(p.getTotalLength() * (dt / T1));
          setTopPkt({ x: pt.x, y: pt.y, opacity: 1, r: 4, color: "var(--sb-ink)" });
        }
        setBranchPkts({});
      } else {
        setTopPkt(null);
        if (!ticked) {
          ticked = true;
          setGateTick(true);
          window.setTimeout(() => setGateTick(false), 380);
        }
        const f = Math.min(1, (dt - T1) / T2);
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

  if (!skills.length || !models.length) return null;

  const firstCell = selectedCell ?? Object.values(activeRow)[0];
  const suiteTargets = firstCell?.suite_targets ?? firstCell?.tasks.length ?? 0;
  const suiteControls = firstCell?.suite_controls ?? 0;
  const suiteRuns = firstCell?.runs ?? 1;

  return (
    <section className="overflow-hidden rounded-2xl border border-border bg-surface sheet-frame">
      {/* Clean Single Control Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/80 px-5 py-3">
        <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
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
                    className={`shrink-0 whitespace-nowrap rounded-full px-3 py-1 font-mono text-[11.5px] transition-colors ${
                      on
                        ? "bg-ink font-medium text-surface"
                        : "text-ink-muted hover:bg-canvas hover:text-ink"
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
                    className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1 font-mono text-[11.5px] transition-colors ${
                      on
                        ? "bg-ink font-medium text-surface"
                        : "text-ink-muted hover:bg-canvas hover:text-ink"
                    }`}
                  >
                    <span>{m}</span>
                    {meta.tier && (
                      <span className={`text-[9.5px] uppercase ${on ? "opacity-70" : "text-ink-subtle"}`}>
                        {meta.tier}
                      </span>
                    )}
                  </button>
                );
              })}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <div className="inline-flex items-center rounded-full border border-border bg-canvas p-0.5 font-mono text-[11px]">
            <button
              type="button"
              onClick={() => {
                onPerspectiveChange("skill");
                setPulseSeq((n) => n + 1);
              }}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-medium transition-colors ${
                perspective === "skill"
                  ? "bg-surface text-ink shadow-2xs"
                  : "text-ink-muted hover:text-ink"
              }`}
            >
              <Layers className="h-3 w-3" />
              <span>Skill</span>
            </button>
            <button
              type="button"
              onClick={() => {
                onPerspectiveChange("model");
                setPulseSeq((n) => n + 1);
              }}
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-medium transition-colors ${
                perspective === "model"
                  ? "bg-surface text-ink shadow-2xs"
                  : "text-ink-muted hover:text-ink"
              }`}
            >
              <Cpu className="h-3 w-3" />
              <span>Model</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => setPulseSeq((n) => n + 1)}
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border border-border bg-surface text-ink-muted hover:border-border-strong hover:text-ink"
            title={lang === "zh" ? "重放链路动画" : "Replay flow"}
          >
            <RotateCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Serene Full-Width 3-Tier Routing Stage */}
      <div
        ref={canvasRef}
        className="porcelain-dots relative flex flex-col items-center px-6 py-10 sm:px-10 sm:py-12"
      >
        {/* Dynamic SVG Connectors & 60fps Traveling Packets */}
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
                opacity={0.4}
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
                  opacity={spec.kind === "empty" ? 0.3 : 0.25}
                />
                {spec.kind !== "empty" && (
                  <path
                    d={br.d}
                    fill="none"
                    stroke={col}
                    strokeWidth={spec.kind === "keep" ? 1.8 : 1.5}
                    className={cls}
                    opacity={spec.kind === "keep" ? 0.88 : 0.7}
                  />
                )}
              </g>
            );
          })}

          {topPkt && (
            <circle cx={topPkt.x} cy={topPkt.y} r={topPkt.r} fill={topPkt.color} opacity={topPkt.opacity} />
          )}

          {branchSpecs.map((spec) => {
            const p = branchPkts[spec.key];
            if (!p || p.opacity <= 0.02) return null;
            return (
              <g key={`bp-${spec.key}`}>
                <circle cx={p.x} cy={p.y} r={p.r + 3.5} fill={p.color} opacity={p.opacity * 0.2} />
                <circle cx={p.x} cy={p.y} r={p.r} fill={p.color} opacity={p.opacity} />
              </g>
            );
          })}
        </svg>

        {/* Sub-pixel Centered Floating Branch Pills */}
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
              className={`pointer-events-none absolute z-20 hidden -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[9.5px] font-bold tracking-wider uppercase sm:inline-flex ${pillCls}`}
            >
              {spec.kind === "remove" && <span>×</span>}
              <span>{branchPillLabel(spec.kind)}</span>
            </span>
          );
        })}

        {/* Tier 1: Single Clean Source Node */}
        {perspective === "skill" ? (
          <div
            ref={sourceRef}
            className="node-card relative z-10 flex w-full max-w-[360px] items-center justify-between gap-4 rounded-xl border border-border bg-surface px-5 py-3.5"
          >
            <div className="min-w-0">
              <div className="font-mono text-[10px] tracking-wider text-ink-subtle uppercase">
                SKILL · {trackMeta.shortEn}
              </div>
              <div className="mt-0.5 truncate text-[15px] font-semibold tracking-tight text-ink">
                {activeSkill}
              </div>
            </div>
            <button
              type="button"
              onClick={() => selectedCell && onInspectSuite(selectedCell.run_id)}
              className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-border bg-canvas px-2.5 py-1.5 font-mono text-[10.5px] text-ink-muted transition-colors hover:border-border-strong hover:text-ink"
            >
              <span>
                {suiteTargets}+{suiteControls} {lang === "zh" ? "题" : "tasks"}
              </span>
              <ArrowUpRight className="h-3 w-3" />
            </button>
          </div>
        ) : (
          <div
            ref={sourceRef}
            className="node-card relative z-10 flex w-full max-w-[360px] items-center justify-between gap-4 rounded-xl border border-border bg-surface px-5 py-3.5"
          >
            <div className="min-w-0">
              <div className="font-mono text-[10px] tracking-wider text-ink-subtle uppercase">
                {activeModelMeta.badge}
              </div>
              <div className="mt-0.5 truncate font-mono text-[15px] font-semibold tracking-tight text-ink">
                {activeModel}
              </div>
            </div>
            <div className="shrink-0 text-right">
              <div className="font-mono text-[9.5px] tracking-wider text-ink-subtle uppercase">
                Avg Lift
              </div>
              <div
                title={ppTooltip(lang)}
                className={`font-mono text-sm font-semibold ${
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
        )}

        {/* Calm Vertical Spacer */}
        <div className="h-9" />

        {/* Tier 2: Iconic Minimal Obsidian Gate Pill */}
        <div
          ref={gateRef}
          className={`relative z-10 inline-flex items-center gap-2.5 rounded-full bg-ink px-5 py-2 text-xs font-medium text-surface shadow-sm ${
            gateTick ? "anim-tick" : ""
          }`}
        >
          <span className="font-semibold">Ablation Gate</span>
          <span className="h-3 w-[1px] bg-surface/25" />
          <span className="font-mono text-[10.5px] opacity-75">
            Baseline vs Skill · {suiteRuns}×
          </span>
        </div>

        {/* Generous Branching Wire Space */}
        <div className="h-[76px] w-full" />

        {/* Tier 3: Spacious Clean White Outcome Cards (2.5px Accent Line — Zero Heavy Header Fills) */}
        {perspective === "skill" ? (
          <div
            className={`relative z-10 grid w-full max-w-[920px] gap-4 ${
              models.length === 1
                ? "max-w-[300px] grid-cols-1"
                : models.length === 2
                  ? "max-w-[620px] grid-cols-1 sm:grid-cols-2"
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

              return (
                <button
                  key={model}
                  ref={(el) => {
                    targetRefs.current[model] = el;
                  }}
                  type="button"
                  onClick={() => onSelectModel(model)}
                  className={`node-card group relative flex flex-col overflow-hidden rounded-xl border bg-surface p-5 text-left transition-all ${
                    isSelected
                      ? "border-ink ring-1 ring-ink"
                      : "border-border hover:border-border-strong"
                  } ${phaseReached && kind === "remove" ? "anim-hit" : ""}`}
                >
                  {/* Surgical 2.5px Top Status Accent Hairline */}
                  <span className={`absolute inset-x-0 top-0 h-[2.5px] ${tone.bar}`} />

                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-mono text-[13px] font-semibold text-ink">
                        {model}
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-ink-subtle">
                        {meta.tier ?? meta.provider}
                      </div>
                    </div>
                    <ActionDot action={cell.action} lang={lang} />
                  </div>

                  <div
                    title={ppTooltip(lang)}
                    className={`mt-4 font-mono text-[24px] leading-none font-semibold tracking-tight ${
                      (cell.target_delta ?? 0) > 0
                        ? "text-good"
                        : (cell.target_delta ?? 0) < 0
                          ? "text-bad"
                          : "text-ink"
                    }`}
                  >
                    {fmtPp(cell.target_delta)}
                  </div>

                  <div className="mt-4 space-y-1.5">
                    <div className="relative h-1 overflow-hidden rounded-full bg-surface-2">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${tone.bar}`}
                        style={{ width: `${enPct}%` }}
                      />
                      <span
                        className="absolute top-0 bottom-0 w-[2px] bg-ink"
                        style={{ left: `calc(${basePct}% - 1px)` }}
                      />
                    </div>
                    <div className="flex items-center justify-between font-mono text-[10.5px] text-ink-subtle">
                      <span>
                        {Math.round(basePct)}% → {Math.round(enPct)}%
                      </span>
                      <span>
                        {cell.total_reads > 0
                          ? `${Math.round((100 * cell.verified_reads) / cell.total_reads)}% read`
                          : ""}
                      </span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          /* Model View: 3 Clean White Verdict Bucket Cards */
          <div className="relative z-10 grid w-full max-w-[920px] grid-cols-1 gap-4 sm:grid-cols-3">
            {/* Pass Bucket */}
            <div
              ref={(el) => {
                targetRefs.current["bucket-pass"] = el;
              }}
              className="node-card relative flex flex-col overflow-hidden rounded-xl border border-border bg-surface p-4"
            >
              <span className="absolute inset-x-0 top-0 h-[2.5px] bg-good" />
              <div className="mb-3 flex items-center justify-between font-mono text-[10.5px] font-semibold tracking-wider text-good uppercase">
                <span>{lang === "zh" ? "推荐安装" : "INSTALL"}</span>
                <span>{modelBuckets.pass.length}</span>
              </div>
              <div className="space-y-1">
                {modelBuckets.pass.length === 0 ? (
                  <div className="py-5 text-center font-mono text-[11px] text-ink-subtle">—</div>
                ) : (
                  modelBuckets.pass.map((item) => {
                    const on = item.skill === activeSkill;
                    return (
                      <button
                        key={item.skill}
                        type="button"
                        onClick={() => onSelectSkill(item.skill)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left font-mono text-[11.5px] transition-colors ${
                          on
                            ? "bg-canvas font-semibold text-ink ring-1 ring-ink"
                            : "text-ink-muted hover:bg-canvas hover:text-ink"
                        }`}
                      >
                        <span className="truncate text-ink">{item.skill}</span>
                        <span className="shrink-0 font-semibold text-good">
                          {fmtPp(item.cell.target_delta)}
                        </span>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {/* Retire / Review Bucket */}
            <div
              ref={(el) => {
                targetRefs.current["bucket-mid"] = el;
              }}
              className="node-card relative flex flex-col overflow-hidden rounded-xl border border-border bg-surface p-4"
            >
              <span
                className={`absolute inset-x-0 top-0 h-[2.5px] ${
                  modelBuckets.midKind === "retire"
                    ? "bg-retire"
                    : modelBuckets.midKind === "review"
                      ? "bg-warn"
                      : "bg-border"
                }`}
              />
              <div
                className={`mb-3 flex items-center justify-between font-mono text-[10.5px] font-semibold tracking-wider uppercase ${
                  modelBuckets.midKind === "retire"
                    ? "text-retire"
                    : modelBuckets.midKind === "review"
                      ? "text-warn"
                      : "text-ink-subtle"
                }`}
              >
                <span>
                  {modelBuckets.midKind === "retire"
                    ? lang === "zh"
                      ? "已内化 · 可退役"
                      : "RETIRE"
                    : modelBuckets.midKind === "review"
                      ? lang === "zh"
                        ? "待复核"
                        : "REVIEW"
                      : "RETIRE / REVIEW"}
                </span>
                <span>{modelBuckets.mid.length}</span>
              </div>
              <div className="space-y-1">
                {modelBuckets.mid.length === 0 ? (
                  <div className="py-5 text-center font-mono text-[11px] text-ink-subtle">—</div>
                ) : (
                  modelBuckets.mid.map((item) => {
                    const on = item.skill === activeSkill;
                    return (
                      <button
                        key={item.skill}
                        type="button"
                        onClick={() => onSelectSkill(item.skill)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left font-mono text-[11.5px] transition-colors ${
                          on
                            ? "bg-canvas font-semibold text-ink ring-1 ring-ink"
                            : "text-ink-muted hover:bg-canvas hover:text-ink"
                        }`}
                      >
                        <span className="truncate text-ink">{item.skill}</span>
                        <span
                          className={`shrink-0 font-semibold ${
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

            {/* Block Bucket */}
            <div
              ref={(el) => {
                targetRefs.current["bucket-block"] = el;
              }}
              className={`node-card relative flex flex-col overflow-hidden rounded-xl border border-border bg-surface p-4 ${
                phaseReached && modelBuckets.block.length > 0 ? "anim-hit" : ""
              }`}
            >
              <span
                className={`absolute inset-x-0 top-0 h-[2.5px] ${
                  modelBuckets.block.length > 0 ? "bg-bad" : "bg-border"
                }`}
              />
              <div
                className={`mb-3 flex items-center justify-between font-mono text-[10.5px] font-semibold tracking-wider uppercase ${
                  modelBuckets.block.length > 0 ? "text-bad" : "text-ink-subtle"
                }`}
              >
                <span>{lang === "zh" ? "退化拦截" : "BLOCKED"}</span>
                <span>{modelBuckets.block.length}</span>
              </div>
              <div className="space-y-1">
                {modelBuckets.block.length === 0 ? (
                  <div className="py-5 text-center font-mono text-[11px] text-ink-subtle">—</div>
                ) : (
                  modelBuckets.block.map((item) => {
                    const on = item.skill === activeSkill;
                    return (
                      <button
                        key={item.skill}
                        type="button"
                        onClick={() => onSelectSkill(item.skill)}
                        className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left font-mono text-[11.5px] transition-colors ${
                          on
                            ? "bg-canvas font-semibold text-ink ring-1 ring-ink"
                            : "text-ink-muted hover:bg-canvas hover:text-ink"
                        }`}
                      >
                        <span className="truncate text-ink">{item.skill}</span>
                        <span className="shrink-0 font-semibold text-bad">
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
      </div>

      {/* Minimal Horizontal Evidence Strip (Zero Form Boxes!) */}
      {selectedCell && (
        <div className="flex flex-col justify-between gap-4 border-t border-border/80 bg-surface px-6 py-4 lg:flex-row lg:items-center">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2.5 text-xs">
              <span className="font-mono font-semibold text-ink">
                {activeSkill} × {activeModel}
              </span>
              <ActionBadge action={selectedCell.action} lang={lang} compact />
              <span className="font-mono text-ink-muted">
                {fmtPct(selectedCell.baseline_rate)} → {fmtPct(selectedCell.enabled_rate)}
              </span>
              {selectedCell.tokens_delta != null && (
                <span className="font-mono text-ink-subtle">
                  · {fmtDeltaNum(selectedCell.tokens_delta, "tok")}
                </span>
              )}
            </div>
            <p className="truncate text-xs text-ink-muted">{selectedCell.reason}</p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            {selectedCell.tasks.map((tk) => {
              const d = tk.delta ?? 0;
              const dot = d > 0 ? "bg-good" : d < 0 ? "bg-bad" : "bg-border-strong";
              return (
                <button
                  key={tk.task_id}
                  type="button"
                  onClick={() => onInspectCase(selectedCell.run_id, activeModel, tk.task_id)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border bg-canvas px-2 py-1 font-mono text-[10.5px] text-ink-muted transition-colors hover:border-ink hover:text-ink"
                  title={`${tk.task_id}: ${tk.baseline_passes}→${tk.enabled_passes}/${tk.complete_pairs} (${fmtPp(tk.delta)})`}
                >
                  <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
                  <span>{shortTaskCode(tk.task_id, activeSkill)}</span>
                </button>
              );
            })}

            <button
              type="button"
              onClick={() =>
                selectedCell.tasks[0]
                  ? onInspectCase(selectedCell.run_id, activeModel, selectedCell.tasks[0].task_id)
                  : onInspectSuite(selectedCell.run_id)
              }
              className="ml-1 inline-flex items-center gap-1 rounded-md bg-ink px-2.5 py-1 font-mono text-[10.5px] font-medium text-surface hover:opacity-88"
            >
              <span>{lang === "zh" ? "案例对比" : "Diff"}</span>
              <ArrowUpRight className="h-3 w-3" />
            </button>

            {canOperate && selectedCell.has_manual_tasks && (
              <>
                <button
                  type="button"
                  onClick={() => onOpenReview(selectedCell.run_id)}
                  className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2.5 py-1 font-mono text-[10.5px] text-ink hover:border-border-strong"
                >
                  <Eye className="h-3 w-3" />
                  <span>{t(lang, "drawerOpenReview")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onOpenJudge(selectedCell.run_id)}
                  className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2.5 py-1 font-mono text-[10.5px] text-ink hover:border-border-strong"
                >
                  <Scale className="h-3 w-3" />
                  <span>Judge</span>
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
