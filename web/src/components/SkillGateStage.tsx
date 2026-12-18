import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Eye, RotateCw, Scale } from "lucide-react";
import type { DecisionAction, Language, MatrixCell, WorkbenchSnapshot } from "../types";
import { fmtDeltaNum, fmtPct, fmtPp, ppTooltip, t } from "../i18n";
import { describeModel, groupModelsByProvider } from "../modelMeta";
import { ActionBadge, ActionDot, actionTone } from "./Badges";

export type GatePerspective = "skill" | "model";

interface CurveGeom {
  d: string;
  pillX: number;
  pillY: number;
}

interface StageGeom {
  left: Record<string, CurveGeom>;
  right: Record<string, CurveGeom>;
}

interface Pkt {
  x: number;
  y: number;
  opacity: number;
  r: number;
  color: string;
}

type VerdictKind = "keep" | "retire" | "remove" | "review";

function verdictKind(action: DecisionAction): VerdictKind {
  if (action === "keep" || action === "install" || action === "ship_v2") return "keep";
  if (action === "retire" || action === "retire_both") return "retire";
  if (action === "remove" || action === "keep_v1") return "remove";
  return "review";
}

function wireColor(kind: VerdictKind): string {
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

function pillText(kind: VerdictKind): string {
  switch (kind) {
    case "keep":
      return "PASS";
    case "retire":
      return "RETIRE";
    case "remove":
      return "BLOCK";
    default:
      return "REVIEW";
  }
}

function cubicCurve(x1: number, y1: number, x2: number, y2: number, pillT = 0.54): CurveGeom {
  const dx = x2 - x1;
  const cx1 = x1 + dx * 0.52;
  const cy1 = y1;
  const cx2 = x2 - dx * 0.48;
  const cy2 = y2;
  const mt = 1 - pillT;
  const pillX =
    mt * mt * mt * x1 +
    3 * mt * mt * pillT * cx1 +
    3 * mt * pillT * pillT * cx2 +
    pillT * pillT * pillT * x2;
  const pillY =
    mt * mt * mt * y1 +
    3 * mt * mt * pillT * cy1 +
    3 * mt * pillT * pillT * cy2 +
    pillT * pillT * pillT * y2;
  return {
    d: `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${cx1.toFixed(1)} ${cy1.toFixed(1)}, ${cx2.toFixed(1)} ${cy2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`,
    pillX,
    pillY,
  };
}

export function SkillGateStage({
  snapshot,
  lang,
  perspective,
  activeSkill,
  activeModel,
  filterProvider,
  canOperate,
  onPerspectiveChange,
  onSelectSkill,
  onSelectModel,
  onFilterProvider,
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
  filterProvider: string;
  canOperate: boolean;
  onPerspectiveChange: (p: GatePerspective) => void;
  onSelectSkill: (skill: string) => void;
  onSelectModel: (model: string) => void;
  onFilterProvider: (providerId: string) => void;
  onOpenReview: (runId: string) => void;
  onOpenJudge: (runId: string) => void;
  onInspectCase: (runId: string, model: string, taskId: string) => void;
  onInspectSuite: (runId: string) => void;
}) {
  const skills = snapshot.skills;
  const providerGroups = useMemo(
    () => groupModelsByProvider(snapshot.models),
    [snapshot.models],
  );
  const visibleGroups = useMemo(
    () =>
      filterProvider === "all"
        ? providerGroups
        : providerGroups.filter((g) => g.providerId === filterProvider),
    [providerGroups, filterProvider],
  );
  const models = useMemo(
    () => visibleGroups.flatMap((g) => g.models),
    [visibleGroups],
  );
  const activeRow = snapshot.matrix[activeSkill] ?? {};
  const selectedCell: MatrixCell | undefined = activeRow[activeModel] ?? activeRow[models[0]];

  const [pulseSeq, setPulseSeq] = useState(1);
  const [gateTick, setGateTick] = useState(false);
  const [phaseReached, setPhaseReached] = useState(true);
  const [leftPkts, setLeftPkts] = useState<Record<string, Pkt | null>>({});
  const [rightPkts, setRightPkts] = useState<Record<string, Pkt | null>>({});

  const stageRef = useRef<HTMLDivElement | null>(null);
  const gateRef = useRef<HTMLDivElement | null>(null);
  const skillRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const modelRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const leftPathRefs = useRef<Record<string, SVGPathElement | null>>({});
  const rightPathRefs = useRef<Record<string, SVGPathElement | null>>({});

  const [geom, setGeom] = useState<StageGeom>({ left: {}, right: {} });

  // Summarize each skill's overall dot color for quiet resting state in Skill focus
  const skillSummaryDot = useMemo(() => {
    const out: Record<string, string> = {};
    for (const sk of skills) {
      const cells = Object.values(snapshot.matrix[sk] ?? {});
      const kinds = new Set(cells.map((c) => verdictKind(c.action)));
      if (kinds.has("remove")) out[sk] = "bg-bad";
      else if (kinds.has("retire")) out[sk] = "bg-retire";
      else if (kinds.has("review")) out[sk] = "bg-warn";
      else out[sk] = "bg-good";
    }
    return out;
  }, [skills, snapshot.matrix]);

  // Summarize each model's average lift + verdict breakdown for Model focus
  const modelStats = useMemo(() => {
    const out: Record<
      string,
      { avgDelta: number | null; pass: number; retire: number; block: number; review: number }
    > = {};
    for (const m of models) {
      let sum = 0;
      let count = 0;
      let pass = 0;
      let retire = 0;
      let block = 0;
      let review = 0;
      for (const sk of skills) {
        const c = snapshot.matrix[sk]?.[m];
        if (!c) continue;
        if (c.target_delta != null) {
          sum += c.target_delta;
          count += 1;
        }
        const k = verdictKind(c.action);
        if (k === "keep") pass += 1;
        else if (k === "retire") retire += 1;
        else if (k === "remove") block += 1;
        else review += 1;
      }
      out[m] = { avgDelta: count ? sum / count : null, pass, retire, block, review };
    }
    return out;
  }, [skills, models, snapshot.matrix]);

  const measure = useCallback(() => {
    const root = stageRef.current;
    const gate = gateRef.current;
    if (!root || !gate) return;

    const rr = root.getBoundingClientRect();
    const gR = gate.getBoundingClientRect();
    const gLeftX = gR.left - rr.left;
    const gRightX = gR.right - rr.left;
    const gCenterY = gR.top + gR.height / 2 - rr.top;

    const left: Record<string, CurveGeom> = {};
    for (const sk of skills) {
      const el = skillRefs.current[sk];
      if (!el) continue;
      const r = el.getBoundingClientRect();
      left[sk] = cubicCurve(
        r.right - rr.left,
        r.top + r.height / 2 - rr.top,
        gLeftX,
        gCenterY,
        0.48,
      );
    }

    const right: Record<string, CurveGeom> = {};
    for (const m of models) {
      const el = modelRefs.current[m];
      if (!el) continue;
      const r = el.getBoundingClientRect();
      right[m] = cubicCurve(
        gRightX,
        gCenterY,
        r.left - rr.left,
        r.top + r.height / 2 - rr.top,
        0.54,
      );
    }

    setGeom({ left, right });
  }, [skills, models]);

  useLayoutEffect(() => {
    measure();
    const el = stageRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [measure, activeSkill, activeModel, perspective, filterProvider]);

  // Smooth bidirectional 60fps packet animation
  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setPhaseReached(true);
      setLeftPkts({});
      setRightPkts({});
      return;
    }

    setPhaseReached(false);
    setGateTick(false);

    let raf = 0;
    let ticked = false;
    let reached = false;
    const t0 = performance.now();
    const T1 = 420;
    const T2 = 860;
    const TOTAL = T1 + T2;

    const frame = (now: number) => {
      const dt = now - t0;

      if (perspective === "skill") {
        // Phase 1: active Skill -> Gate. Phase 2: Gate -> all Models (pass/retire/block/review)
        if (dt <= T1) {
          const p = leftPathRefs.current[activeSkill];
          if (p) {
            const pt = p.getPointAtLength(p.getTotalLength() * (dt / T1));
            setLeftPkts({ [activeSkill]: { x: pt.x, y: pt.y, opacity: 1, r: 4, color: "var(--sb-ink)" } });
          }
          setRightPkts({});
        } else {
          setLeftPkts({});
          if (!ticked) {
            ticked = true;
            setGateTick(true);
            window.setTimeout(() => setGateTick(false), 380);
          }
          const f = Math.min(1, (dt - T1) / T2);
          const ease = 1 - Math.pow(1 - f, 2.2);
          const nextR: Record<string, Pkt | null> = {};

          for (const m of models) {
            const cell = activeRow[m];
            const pEl = rightPathRefs.current[m];
            if (!cell || !pEl) continue;
            const kind = verdictKind(cell.action);
            const len = pEl.getTotalLength();
            if (kind === "keep") {
              const pt = pEl.getPointAtLength(len * ease);
              nextR[m] = {
                x: pt.x,
                y: pt.y,
                opacity: f > 0.9 ? (1 - f) * 10 : 1,
                r: 4.2,
                color: wireColor("keep"),
              };
            } else if (kind === "retire") {
              const pt = pEl.getPointAtLength(len * Math.min(0.66, ease * 0.72));
              const fade = f < 0.58 ? 1 : Math.max(0, 1 - (f - 0.58) / 0.42);
              nextR[m] = {
                x: pt.x,
                y: pt.y,
                opacity: fade,
                r: 3.8 + (1 - fade) * 3,
                color: wireColor("retire"),
              };
            } else if (kind === "remove") {
              const frac =
                f < 0.58
                  ? (f / 0.58) * 0.56
                  : 0.56 - Math.sin(((f - 0.58) / 0.42) * Math.PI * 0.8) * 0.22;
              const pt = pEl.getPointAtLength(len * Math.max(0, frac));
              nextR[m] = {
                x: pt.x,
                y: pt.y,
                opacity: f < 0.8 ? 1 : Math.max(0, (1 - f) / 0.2),
                r: 4.2,
                color: wireColor("remove"),
              };
            } else {
              const pt = pEl.getPointAtLength(len * Math.min(0.55, ease * 0.6));
              nextR[m] = {
                x: pt.x,
                y: pt.y,
                opacity: f < 0.85 ? 0.9 : Math.max(0, (1 - f) * 6),
                r: 3.8,
                color: wireColor("review"),
              };
            }
          }
          setRightPkts(nextR);
          if (f >= 0.6 && !reached) {
            reached = true;
            setPhaseReached(true);
          }
        }
      } else {
        // Model Focus: Phase 1: all Skills -> Gate (pass reach gate, retire fade, block bounce back!). Phase 2: Gate -> active Model
        if (dt <= T2) {
          const f = Math.min(1, dt / T2);
          const ease = 1 - Math.pow(1 - f, 2.1);
          const nextL: Record<string, Pkt | null> = {};
          for (const sk of skills) {
            const cell = snapshot.matrix[sk]?.[activeModel];
            const pEl = leftPathRefs.current[sk];
            if (!cell || !pEl) continue;
            const kind = verdictKind(cell.action);
            const len = pEl.getTotalLength();
            if (kind === "keep") {
              const pt = pEl.getPointAtLength(len * ease);
              nextL[sk] = {
                x: pt.x,
                y: pt.y,
                opacity: f > 0.9 ? (1 - f) * 10 : 1,
                r: 3.8,
                color: wireColor("keep"),
              };
            } else if (kind === "retire") {
              const pt = pEl.getPointAtLength(len * Math.min(0.65, ease * 0.72));
              const fade = f < 0.55 ? 1 : Math.max(0, 1 - (f - 0.55) / 0.45);
              nextL[sk] = {
                x: pt.x,
                y: pt.y,
                opacity: fade,
                r: 3.6 + (1 - fade) * 2.8,
                color: wireColor("retire"),
              };
            } else if (kind === "remove") {
              const frac =
                f < 0.56
                  ? (f / 0.56) * 0.62
                  : 0.62 - Math.sin(((f - 0.56) / 0.44) * Math.PI * 0.8) * 0.24;
              const pt = pEl.getPointAtLength(len * Math.max(0, frac));
              nextL[sk] = {
                x: pt.x,
                y: pt.y,
                opacity: f < 0.8 ? 1 : Math.max(0, (1 - f) / 0.2),
                r: 4,
                color: wireColor("remove"),
              };
            } else {
              const pt = pEl.getPointAtLength(len * Math.min(0.54, ease * 0.6));
              nextL[sk] = {
                x: pt.x,
                y: pt.y,
                opacity: f < 0.85 ? 0.9 : Math.max(0, (1 - f) * 6),
                r: 3.6,
                color: wireColor("review"),
              };
            }
          }
          setLeftPkts(nextL);
          setRightPkts({});
          if (f >= 0.6 && !reached) {
            reached = true;
            setPhaseReached(true);
          }
        } else {
          setLeftPkts({});
          if (!ticked) {
            ticked = true;
            setGateTick(true);
            window.setTimeout(() => setGateTick(false), 380);
          }
          const f = Math.min(1, (dt - T2) / T1);
          const p = rightPathRefs.current[activeModel];
          if (p) {
            const pt = p.getPointAtLength(p.getTotalLength() * f);
            setRightPkts({
              [activeModel]: {
                x: pt.x,
                y: pt.y,
                opacity: f > 0.88 ? (1 - f) * 8 : 1,
                r: 4.2,
                color: "var(--sb-good)",
              },
            });
          }
        }
      }

      if (dt < TOTAL) {
        raf = requestAnimationFrame(frame);
      } else {
        setLeftPkts({});
        setRightPkts({});
        setPhaseReached(true);
      }
    };

    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [activeSkill, activeModel, perspective, pulseSeq, skills, models, activeRow, snapshot.matrix]);

  if (!skills.length || !models.length) return null;

  const firstCell = selectedCell ?? Object.values(activeRow)[0];
  const suiteTargets = firstCell?.suite_targets ?? firstCell?.tasks.length ?? 0;
  const suiteControls = firstCell?.suite_controls ?? 0;
  const suiteRuns = firstCell?.runs ?? 1;

  function clickSkill(sk: string) {
    onSelectSkill(sk);
    onPerspectiveChange("skill");
    setPulseSeq((n) => n + 1);
  }

  function clickModel(m: string) {
    onSelectModel(m);
    onPerspectiveChange("model");
    setPulseSeq((n) => n + 1);
  }

  return (
    <section className="overflow-hidden rounded-2xl border border-border bg-surface sheet-frame">
      {/* Bidirectional Magpie Showcase Stage — ZERO Top Control Bar, ZERO Switch! */}
      <div
        ref={stageRef}
        className="porcelain-dots relative px-5 py-7 sm:px-8 sm:py-9"
      >
        {/* Dynamic Bezier Connectors & 60fps Traveling Packets (Desktop lg+) */}
        <svg
          className="pointer-events-none absolute inset-0 hidden h-full w-full overflow-visible lg:block"
          aria-hidden="true"
        >
          {/* Left Curves: Skills -> Gate */}
          {skills.map((sk) => {
            const curve = geom.left[sk];
            if (!curve) return null;
            if (perspective === "skill") {
              const isActive = sk === activeSkill;
              return (
                <g key={`lw-${sk}`}>
                  <path
                    ref={(el) => {
                      leftPathRefs.current[sk] = el;
                    }}
                    d={curve.d}
                    fill="none"
                    stroke={isActive ? "var(--sb-ink)" : "var(--sb-border-strong)"}
                    strokeWidth={isActive ? 2 : 1.15}
                    opacity={isActive ? 0.85 : 0.45}
                  />
                  {isActive && (
                    <path
                      d={curve.d}
                      fill="none"
                      stroke="var(--sb-ink)"
                      strokeWidth={2}
                      className="wire-live"
                      opacity={0.45}
                    />
                  )}
                </g>
              );
            }

            // Model Focus: color every skill wire by its verdict on activeModel!
            const cell = snapshot.matrix[sk]?.[activeModel];
            if (!cell) return null;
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
              <g key={`lw-${sk}`}>
                <path
                  ref={(el) => {
                    leftPathRefs.current[sk] = el;
                  }}
                  d={curve.d}
                  fill="none"
                  stroke={col}
                  strokeWidth={kind === "keep" ? 1.85 : 1.5}
                  opacity={0.28}
                />
                <path
                  d={curve.d}
                  fill="none"
                  stroke={col}
                  strokeWidth={kind === "keep" ? 1.85 : 1.5}
                  className={cls}
                  opacity={kind === "keep" ? 0.9 : 0.78}
                />
                {kind === "remove" && (
                  <g transform={`translate(${curve.pillX}, ${curve.pillY})`}>
                    <circle r="8" fill="var(--sb-surface)" stroke="var(--sb-bad)" strokeWidth="1.5" />
                    <path
                      d="M -2.6 -2.6 L 2.6 2.6 M 2.6 -2.6 L -2.6 2.6"
                      stroke="var(--sb-bad)"
                      strokeWidth="1.5"
                      strokeLinecap="round"
                    />
                  </g>
                )}
              </g>
            );
          })}

          {/* Right Curves: Gate -> Models */}
          {models.map((m) => {
            const curve = geom.right[m];
            if (!curve) return null;
            if (perspective === "model") {
              const isActive = m === activeModel;
              return (
                <g key={`rw-${m}`}>
                  <path
                    ref={(el) => {
                      rightPathRefs.current[m] = el;
                    }}
                    d={curve.d}
                    fill="none"
                    stroke={isActive ? "var(--sb-ink)" : "var(--sb-border-strong)"}
                    strokeWidth={isActive ? 2.2 : 1.15}
                    opacity={isActive ? 0.85 : 0.4}
                  />
                  {isActive && (
                    <path
                      d={curve.d}
                      fill="none"
                      stroke="var(--sb-good)"
                      strokeWidth={2}
                      className="wire-live"
                      opacity={0.75}
                    />
                  )}
                </g>
              );
            }

            // Skill Focus: color every model wire by activeSkill's verdict on that model!
            const cell = activeRow[m];
            if (!cell) return null;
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
              <g key={`rw-${m}`}>
                <path
                  ref={(el) => {
                    rightPathRefs.current[m] = el;
                  }}
                  d={curve.d}
                  fill="none"
                  stroke={col}
                  strokeWidth={kind === "keep" ? 1.9 : 1.5}
                  opacity={0.28}
                />
                <path
                  d={curve.d}
                  fill="none"
                  stroke={col}
                  strokeWidth={kind === "keep" ? 1.9 : 1.5}
                  className={cls}
                  opacity={kind === "keep" ? 0.9 : 0.78}
                />
              </g>
            );
          })}

          {/* Traveling Packets */}
          {Object.entries(leftPkts).map(([key, p]) =>
            p && p.opacity > 0.02 ? (
              <g key={`lp-${key}`}>
                <circle cx={p.x} cy={p.y} r={p.r + 3.5} fill={p.color} opacity={p.opacity * 0.22} />
                <circle cx={p.x} cy={p.y} r={p.r} fill={p.color} opacity={p.opacity} />
              </g>
            ) : null,
          )}
          {Object.entries(rightPkts).map(([key, p]) =>
            p && p.opacity > 0.02 ? (
              <g key={`rp-${key}`}>
                <circle cx={p.x} cy={p.y} r={p.r + 3.5} fill={p.color} opacity={p.opacity * 0.22} />
                <circle cx={p.x} cy={p.y} r={p.r} fill={p.color} opacity={p.opacity} />
              </g>
            ) : null,
          )}
        </svg>

        {/* Floating Verdict Pills on Right Curves (Skill Focus Only — Clean, Zero Crowding) */}
        {perspective === "skill" &&
          models.map((m) => {
            const curve = geom.right[m];
            const cell = activeRow[m];
            if (!curve || !cell) return null;
            const kind = verdictKind(cell.action);
            const tone = actionTone(cell.action);
            return (
              <span
                key={`rpill-${m}`}
                style={{ left: curve.pillX, top: curve.pillY }}
                className={`pointer-events-none absolute z-20 hidden -translate-x-1/2 -translate-y-1/2 items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[9.5px] font-bold tracking-wider uppercase shadow-2xs lg:inline-flex ${tone.pill}`}
              >
                {kind === "remove" && <span>×</span>}
                <span>{pillText(kind)}</span>
              </span>
            );
          })}

        {/* 3-Column Bidirectional Magpie Layout */}
        <div className="relative z-10 grid grid-cols-1 items-center gap-6 lg:grid-cols-[268px_minmax(0,1fr)_280px] lg:gap-0">
          {/* LEFT COLUMN: Skills */}
          <div>
            <div className="mb-2.5 flex items-center justify-between px-1 font-mono text-[10px] tracking-widest text-ink-subtle uppercase">
              <span>{lang === "zh" ? "SKILLS · 点击聚焦" : "SKILLS · SELECT"}</span>
              <span>{skills.length}</span>
            </div>
            <div className="max-h-[340px] space-y-1.5 overflow-y-auto pr-0.5">
              {skills.map((sk) => {
                const cellForModel = snapshot.matrix[sk]?.[activeModel];
                const kindForModel = cellForModel ? verdictKind(cellForModel.action) : "keep";
                const isSelectedSkill = perspective === "skill" && sk === activeSkill;
                const isActivePair = sk === activeSkill;

                return (
                  <button
                    key={sk}
                    ref={(el) => {
                      skillRefs.current[sk] = el;
                    }}
                    type="button"
                    onClick={() => clickSkill(sk)}
                    className={`group flex w-full items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-left transition-all ${
                      isSelectedSkill
                        ? "border-ink bg-surface font-semibold text-ink shadow-xs ring-1 ring-ink/10"
                        : perspective === "model" && isActivePair
                          ? "border-border-strong bg-surface text-ink shadow-2xs"
                          : "border-transparent bg-surface/75 text-ink-muted hover:border-border hover:bg-surface hover:text-ink"
                    } ${perspective === "model" && phaseReached && kindForModel === "remove" ? "anim-hit" : ""}`}
                  >
                    <span className="truncate font-mono text-[12px] text-ink">{sk}</span>

                    {perspective === "model" && cellForModel ? (
                      <span
                        title={ppTooltip(lang)}
                        className={`shrink-0 font-mono text-[11px] font-semibold ${
                          kindForModel === "keep"
                            ? "text-good"
                            : kindForModel === "retire"
                              ? "text-retire"
                              : kindForModel === "remove"
                                ? "text-bad"
                                : "text-warn"
                        }`}
                      >
                        {kindForModel === "retire"
                          ? "RETIRE"
                          : fmtPp(cellForModel.target_delta)}
                      </span>
                    ) : (
                      <span
                        className={`h-2 w-2 shrink-0 rounded-full ${
                          isSelectedSkill ? "bg-ink" : skillSummaryDot[sk]
                        }`}
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>

          {/* CENTER STAGE: Iconic Obsidian Ablation Gate Hub */}
          <div className="flex flex-col items-center justify-center py-2 lg:py-0">
            <div
              ref={gateRef}
              className={`relative z-10 flex flex-col items-center rounded-2xl bg-ink px-6 py-4 text-center text-surface shadow-lg ${
                gateTick ? "anim-tick" : ""
              }`}
            >
              <div className="text-[13px] font-semibold tracking-tight">Ablation Gate</div>
              <div className="mt-0.5 font-mono text-[10px] opacity-70">
                Baseline vs Skill · {suiteRuns}×
              </div>
              {selectedCell && (
                <button
                  type="button"
                  onClick={() => onInspectSuite(selectedCell.run_id)}
                  className="mt-2.5 inline-flex items-center gap-1 rounded-full bg-surface/12 px-2.5 py-0.5 font-mono text-[10px] text-surface/90 transition-colors hover:bg-surface/22"
                >
                  <span>
                    {suiteTargets}+{suiteControls} {lang === "zh" ? "题集" : "suite"}
                  </span>
                  <ArrowUpRight className="h-2.5 w-2.5" />
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => setPulseSeq((n) => n + 1)}
              className="mt-3 inline-flex items-center gap-1 rounded-full px-2.5 py-1 font-mono text-[10px] text-ink-subtle transition-colors hover:bg-surface hover:text-ink"
              title={lang === "zh" ? "重放粒子路由" : "Replay flow"}
            >
              <RotateCw className="h-3 w-3" />
              <span>{lang === "zh" ? "重放" : "Replay"}</span>
            </button>
          </div>

          {/* RIGHT COLUMN: Models Grouped by Provider */}
          <div>
            <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 px-1 font-mono text-[10px] tracking-widest text-ink-subtle uppercase">
              <span>{lang === "zh" ? "MODELS · 点击反查" : "MODELS · REVERSE"}</span>
              {providerGroups.length > 1 ? (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      onFilterProvider("all");
                      setPulseSeq((n) => n + 1);
                    }}
                    className={`transition-colors ${
                      filterProvider === "all"
                        ? "font-bold text-ink underline underline-offset-4"
                        : "text-ink-subtle hover:text-ink"
                    }`}
                  >
                    All
                  </button>
                  {providerGroups.map((g) => (
                    <button
                      key={g.providerId}
                      type="button"
                      onClick={() => {
                        onFilterProvider(g.providerId);
                        setPulseSeq((n) => n + 1);
                      }}
                      className={`transition-colors ${
                        filterProvider === g.providerId
                          ? "font-bold text-ink underline underline-offset-4"
                          : "text-ink-subtle hover:text-ink"
                      }`}
                    >
                      {g.provider}
                    </button>
                  ))}
                </div>
              ) : (
                <span>{models.length}</span>
              )}
            </div>

            <div className="space-y-3">
              {visibleGroups.map((group) => (
                <div key={group.providerId} className="space-y-2">
                  {providerGroups.length > 1 && filterProvider === "all" && (
                    <div className="flex items-center gap-2 px-1 font-mono text-[9.5px] font-semibold tracking-widest text-ink-subtle uppercase">
                      <span>{group.provider}</span>
                      <span className="h-[1px] flex-1 bg-border/70" />
                    </div>
                  )}

                  {group.models.map((m) => {
                    const cell = activeRow[m];
                    const meta = describeModel(m);
                    const mStat = modelStats[m];
                    const kind = cell ? verdictKind(cell.action) : "keep";
                    const tone = cell ? actionTone(cell.action) : actionTone("keep");
                    const isFocusedModel = perspective === "model" && m === activeModel;
                    const isSelectedPair = perspective === "skill" && m === activeModel;
                    const basePct = Math.max(0, Math.min(100, (cell?.baseline_rate ?? 0) * 100));
                    const enPct = Math.max(0, Math.min(100, (cell?.enabled_rate ?? 0) * 100));

                    return (
                      <button
                        key={m}
                        ref={(el) => {
                          modelRefs.current[m] = el;
                        }}
                        type="button"
                        onClick={() => clickModel(m)}
                        className={`node-card group relative flex w-full flex-col overflow-hidden rounded-xl border bg-surface px-4 py-2.5 text-left transition-all ${
                          isFocusedModel
                            ? "border-ink ring-1 ring-ink"
                            : isSelectedPair
                              ? "border-border-strong ring-1 ring-ink/15"
                              : perspective === "model"
                                ? "border-border opacity-60 hover:opacity-100"
                                : "border-border hover:border-border-strong"
                        } ${perspective === "skill" && phaseReached && kind === "remove" ? "anim-hit" : ""}`}
                      >
                        <span
                          className={`absolute inset-y-0 left-0 w-[3px] ${
                            perspective === "model"
                              ? isFocusedModel
                                ? "bg-ink"
                                : "bg-border"
                              : tone.bar
                          }`}
                        />

                        <div className="flex items-baseline justify-between gap-2 pl-1">
                          <div className="min-w-0">
                            <div className="truncate font-mono text-[12.5px] font-semibold text-ink">
                              {m}
                            </div>
                            <div className="font-mono text-[9.5px] text-ink-subtle">
                              {meta.tier ?? meta.provider}
                            </div>
                          </div>

                          {perspective === "skill" && cell ? (
                            <span
                              title={ppTooltip(lang)}
                              className={`shrink-0 font-mono text-[15px] font-bold tracking-tight ${
                                (cell.target_delta ?? 0) > 0
                                  ? "text-good"
                                  : (cell.target_delta ?? 0) < 0
                                    ? "text-bad"
                                    : "text-ink"
                              }`}
                            >
                              {fmtPp(cell.target_delta)}
                            </span>
                          ) : (
                            <span
                              title={ppTooltip(lang)}
                              className={`shrink-0 font-mono text-[14px] font-bold tracking-tight ${
                                (mStat?.avgDelta ?? 0) > 0
                                  ? "text-good"
                                  : (mStat?.avgDelta ?? 0) < 0
                                    ? "text-bad"
                                    : "text-ink"
                              }`}
                            >
                              {fmtPp(mStat?.avgDelta)}
                            </span>
                          )}
                        </div>

                        {perspective === "skill" && cell ? (
                          <div className="mt-2 flex items-center justify-between gap-2 pl-1 font-mono text-[10px] text-ink-subtle">
                            <span>
                              {Math.round(basePct)}% → {Math.round(enPct)}%
                            </span>
                            <ActionDot action={cell.action} lang={lang} />
                          </div>
                        ) : (
                          <div className="mt-1.5 flex items-center gap-2.5 pl-1 font-mono text-[10px] text-ink-subtle">
                            <span className="text-good">{mStat?.pass ?? 0} pass</span>
                            {(mStat?.retire ?? 0) > 0 && (
                              <span className="text-retire">{mStat.retire} retire</span>
                            )}
                            {(mStat?.block ?? 0) > 0 && (
                              <span className="text-bad">{mStat.block} block</span>
                            )}
                            {(mStat?.review ?? 0) > 0 && (
                              <span className="text-warn">{mStat.review} review</span>
                            )}
                          </div>
                        )}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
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
              {selectedCell.total_reads > 0 && (
                <span className="font-mono text-ink-subtle">
                  · {selectedCell.verified_reads}/{selectedCell.total_reads} read
                </span>
              )}
            </div>
            <p className="truncate text-xs text-ink-muted">{selectedCell.reason}</p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-3">
            {/* Human-Readable Per-Task Outcome Summary + Clickable Micro-Segments */}
            {selectedCell.tasks.length > 0 && (
              <div className="flex items-center gap-2.5">
                <div className="flex items-center gap-1.5 font-mono text-[11px]">
                  {selectedCell.task_wins > 0 && (
                    <span className="font-semibold text-good">
                      {selectedCell.task_wins} {lang === "zh" ? "提升" : "improved"}
                    </span>
                  )}
                  {selectedCell.task_losses > 0 && (
                    <span className="font-semibold text-bad">
                      {selectedCell.task_wins > 0 ? "· " : ""}
                      {selectedCell.task_losses} {lang === "zh" ? "退化" : "regressed"}
                    </span>
                  )}
                  {selectedCell.ties > 0 && (
                    <span className="text-ink-subtle">
                      {selectedCell.task_wins > 0 || selectedCell.task_losses > 0 ? "· " : ""}
                      {selectedCell.ties} {lang === "zh" ? "持平" : "tied"}
                    </span>
                  )}
                </div>

                <div
                  className="flex items-center gap-1"
                  aria-label={lang === "zh" ? "逐题结果色块" : "Per-task outcomes"}
                >
                  {selectedCell.tasks.map((tk, idx) => {
                    const d = tk.delta ?? 0;
                    const segCls =
                      d > 0
                        ? "bg-good hover:opacity-80"
                        : d < 0
                          ? "bg-bad hover:opacity-80"
                          : "bg-border-strong/75 hover:bg-ink-subtle";
                    const outcomeLabel =
                      d > 0
                        ? lang === "zh"
                          ? "提升"
                          : "Improved"
                        : d < 0
                          ? lang === "zh"
                            ? "退化"
                            : "Regressed"
                          : lang === "zh"
                            ? "持平"
                            : "Tied";
                    return (
                      <button
                        key={tk.task_id}
                        type="button"
                        onClick={() => onInspectCase(selectedCell.run_id, activeModel, tk.task_id)}
                        className={`h-2.5 w-4 rounded-[3px] transition-transform hover:scale-y-125 ${segCls}`}
                        title={`#${idx + 1} ${tk.task_id} · ${outcomeLabel} (${tk.baseline_passes}→${tk.enabled_passes}/${tk.complete_pairs})`}
                      />
                    );
                  })}
                </div>
              </div>
            )}

            <button
              type="button"
              onClick={() => onInspectSuite(selectedCell.run_id)}
              className="inline-flex items-center gap-1 rounded-lg bg-ink px-3 py-1.5 font-mono text-[11px] font-medium text-surface hover:opacity-88"
            >
              <span>{lang === "zh" ? "查看测试集" : "Eval Suite"}</span>
              <ArrowUpRight className="h-3.5 w-3.5" />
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
