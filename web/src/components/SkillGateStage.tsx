import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  CheckCircle2,
  Clock,
  Pause,
  Play,
  RotateCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import type { DecisionAction, Language, MatrixCell, TrackId, WorkbenchSnapshot } from "../types";
import { TRACK_META, fmtPp } from "../i18n";
import { TrackIcon } from "./Badges";

interface WireGeom {
  leftPath: string;
  rightPaths: Record<string, { d: string; midX: number; midY: number }>;
}

interface PacketPos {
  x: number;
  y: number;
  opacity: number;
  radius: number;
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

function shortTag(cell: MatrixCell, lang: Language): string {
  const kind = verdictKind(cell.action);
  if (kind === "keep") return `${fmtPp(cell.target_delta)} · ${lang === "zh" ? "放行" : "PASS"}`;
  if (kind === "retire") return lang === "zh" ? "已内化 · 退役" : "INTERNALIZED";
  if (kind === "remove") return `${fmtPp(cell.target_delta)} · ${lang === "zh" ? "拦截" : "BLOCKED"}`;
  return lang === "zh" ? "待复核" : "REVIEW";
}

function buildNarrative(
  skill: string,
  models: string[],
  row: Record<string, MatrixCell> | undefined,
  lang: Language,
): string {
  if (!row) return "";
  const kept: string[] = [];
  const retired: string[] = [];
  const removed: string[] = [];
  const reviewed: string[] = [];
  for (const m of models) {
    const c = row[m];
    if (!c) continue;
    const k = verdictKind(c.action);
    if (k === "keep") kept.push(`${m} (${fmtPp(c.target_delta)})`);
    else if (k === "retire") retired.push(m);
    else if (k === "remove") removed.push(`${m} (${fmtPp(c.target_delta)})`);
    else reviewed.push(m);
  }
  if (lang === "zh") {
    const parts: string[] = [];
    if (kept.length) parts.push(`通过消融检验，放行至 ${kept.join("、")}`);
    if (retired.length) parts.push(`${retired.join("、")} 基线已内化该能力，无需加载`);
    if (removed.length) parts.push(`在 ${removed.join("、")} 上触发退化，已被闸门拦截`);
    if (reviewed.length) parts.push(`${reviewed.join("、")} 差异不显著，暂留待复核`);
    return `「${skill}」${parts.join("；")}。`;
  }
  const parts: string[] = [];
  if (kept.length) parts.push(`clears the gate to ${kept.join(", ")}`);
  if (retired.length) parts.push(`already internalized by ${retired.join(", ")} (safe to retire)`);
  if (removed.length) parts.push(`blocked on ${removed.join(", ")} due to regression`);
  if (reviewed.length) parts.push(`held for review on ${reviewed.join(", ")}`);
  return `"${skill}" ${parts.join("; ")}.`;
}

export function SkillGateStage({
  snapshot,
  lang,
  onSelectCell,
}: {
  snapshot: WorkbenchSnapshot;
  lang: Language;
  onSelectCell: (skill: string, model: string, cell: MatrixCell) => void;
}) {
  const skills = snapshot.skills;
  const models = snapshot.models;

  // Prefer starting on a skill that showcases interesting mixed routing (e.g. retire or remove!)
  const defaultSkill = useMemo(() => {
    const interesting = skills.find((sk) => {
      const row = snapshot.matrix[sk];
      if (!row) return false;
      const kinds = new Set(Object.values(row).map((c) => verdictKind(c.action)));
      return kinds.has("retire") || kinds.has("remove");
    });
    return interesting ?? skills[0] ?? "";
  }, [skills, snapshot.matrix]);

  const [activeSkill, setActiveSkill] = useState(defaultSkill);
  const [autoPlay, setAutoPlay] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [pulseSeq, setPulseSeq] = useState(1);

  // Animation states triggered per pulse
  const [hubTick, setHubTick] = useState(false);
  const [phaseReached, setPhaseReached] = useState(false);
  const [leftPkt, setLeftPkt] = useState<PacketPos | null>(null);
  const [rightPkts, setRightPkts] = useState<Record<string, PacketPos | null>>({});

  const stageRef = useRef<HTMLDivElement | null>(null);
  const skillNodeRef = useRef<HTMLDivElement | null>(null);
  const hubNodeRef = useRef<HTMLDivElement | null>(null);
  const modelRefs = useRef<Record<string, HTMLLIElement | null>>({});
  const leftPathRef = useRef<SVGPathElement | null>(null);
  const rightPathRefs = useRef<Record<string, SVGPathElement | null>>({});

  const [geom, setGeom] = useState<WireGeom>({ leftPath: "", rightPaths: {} });

  // Sync activeSkill if snapshot changes
  useEffect(() => {
    if (skills.length && !skills.includes(activeSkill)) {
      setActiveSkill(defaultSkill);
    }
  }, [skills, activeSkill, defaultSkill]);

  const activeRow = snapshot.matrix[activeSkill] ?? {};
  const activeTrack: TrackId = snapshot.skill_tracks[activeSkill] ?? "workflow";
  const trackMeta = TRACK_META[activeTrack] ?? TRACK_META.workflow;

  const stats = useMemo(() => {
    let passed = 0;
    let retired = 0;
    let blocked = 0;
    let held = 0;
    for (const m of models) {
      const c = activeRow[m];
      if (!c) continue;
      const k = verdictKind(c.action);
      if (k === "keep") passed += 1;
      else if (k === "retire") retired += 1;
      else if (k === "remove") blocked += 1;
      else held += 1;
    }
    return { passed, retired, blocked, held };
  }, [models, activeRow]);

  // Measure live DOM centers and compute crisp cubic Bezier wires
  const measureWires = useCallback(() => {
    const stage = stageRef.current;
    const skEl = skillNodeRef.current;
    const hubEl = hubNodeRef.current;
    if (!stage || !skEl || !hubEl) return;

    const sRect = stage.getBoundingClientRect();
    const skRect = skEl.getBoundingClientRect();
    const hubRect = hubEl.getBoundingClientRect();

    const x1 = skRect.right - sRect.left;
    const y1 = skRect.top + skRect.height / 2 - sRect.top;
    const x2 = hubRect.left - sRect.left;
    const y2 = hubRect.top + hubRect.height / 2 - sRect.top;
    const lmx = (x1 + x2) / 2;
    const leftPath = `M ${x1.toFixed(1)} ${y1.toFixed(1)} C ${lmx.toFixed(1)} ${y1.toFixed(1)}, ${lmx.toFixed(1)} ${y2.toFixed(1)}, ${x2.toFixed(1)} ${y2.toFixed(1)}`;

    const hx = hubRect.right - sRect.left;
    const hy = hubRect.top + hubRect.height / 2 - sRect.top;
    const rightPaths: WireGeom["rightPaths"] = {};

    for (const model of models) {
      const mEl = modelRefs.current[model];
      if (!mEl) continue;
      const mRect = mEl.getBoundingClientRect();
      const mx = mRect.left - sRect.left;
      const my = mRect.top + mRect.height / 2 - sRect.top;
      const cx1 = hx + (mx - hx) * 0.48;
      const cx2 = hx + (mx - hx) * 0.52;
      const d = `M ${hx.toFixed(1)} ${hy.toFixed(1)} C ${cx1.toFixed(1)} ${hy.toFixed(1)}, ${cx2.toFixed(1)} ${my.toFixed(1)}, ${mx.toFixed(1)} ${my.toFixed(1)}`;
      rightPaths[model] = { d, midX: hx + (mx - hx) * 0.5, midY: (hy + my) * 0.5 };
    }

    setGeom({ leftPath, rightPaths });
  }, [models]);

  useLayoutEffect(() => {
    measureWires();
    const stage = stageRef.current;
    if (!stage || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measureWires());
    ro.observe(stage);
    window.addEventListener("resize", measureWires);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measureWires);
    };
  }, [measureWires, activeSkill, models]);

  // Animate real traveling packets along the SVG paths
  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setPhaseReached(true);
      setLeftPkt(null);
      setRightPkts({});
      return;
    }

    setPhaseReached(false);
    setHubTick(false);

    let raf = 0;
    let ticked = false;
    let arrived = false;
    const start = performance.now();
    const LEG1_MS = 560;
    const LEG2_MS = 980;
    const TOTAL_MS = LEG1_MS + LEG2_MS;

    const step = (now: number) => {
      const elapsed = now - start;
      if (elapsed <= LEG1_MS) {
        const p = elapsed / LEG1_MS;
        const ease = 1 - (1 - p) * (1 - p);
        const lPath = leftPathRef.current;
        if (lPath) {
          const len = lPath.getTotalLength();
          const pt = lPath.getPointAtLength(len * ease);
          setLeftPkt({ x: pt.x, y: pt.y, opacity: 1, radius: 4.5, color: "var(--sb-ink)" });
        }
        setRightPkts({});
      } else {
        setLeftPkt(null);
        if (!ticked) {
          ticked = true;
          setHubTick(true);
          window.setTimeout(() => setHubTick(false), 450);
        }
        const p2 = Math.min(1, (elapsed - LEG1_MS) / LEG2_MS);
        const ease2 = 1 - Math.pow(1 - p2, 2.2);
        const next: Record<string, PacketPos | null> = {};

        for (const model of models) {
          const cell = activeRow[model];
          const pathEl = rightPathRefs.current[model];
          if (!cell || !pathEl) {
            next[model] = null;
            continue;
          }
          const kind = verdictKind(cell.action);
          const len = pathEl.getTotalLength();

          if (kind === "keep") {
            const pt = pathEl.getPointAtLength(len * ease2);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: p2 > 0.92 ? (1 - p2) * 12 : 1,
              radius: 4.5,
              color: wireColor("keep"),
            };
          } else if (kind === "retire") {
            // Smoothly slows and dissolves mid-route (already internalized!)
            const tPos = Math.min(0.52, ease2 * 0.56);
            const pt = pathEl.getPointAtLength(len * tPos);
            const fade = p2 < 0.55 ? 1 : Math.max(0, 1 - (p2 - 0.55) / 0.45);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: fade,
              radius: 4 + (1 - fade) * 4,
              color: wireColor("retire"),
            };
          } else if (kind === "remove") {
            // Hits the rejection shield at 55% and bounces slightly back!
            let frac = 0;
            if (p2 < 0.55) {
              frac = (p2 / 0.55) * 0.55;
            } else {
              const b = (p2 - 0.55) / 0.45;
              frac = 0.55 - Math.sin(b * Math.PI * 0.7) * 0.14;
            }
            const pt = pathEl.getPointAtLength(len * Math.max(0, frac));
            const fade = p2 < 0.75 ? 1 : Math.max(0, 1 - (p2 - 0.75) / 0.25);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: fade,
              radius: 4.5,
              color: wireColor("remove"),
            };
          } else {
            // Amber review: hovers softly near 36%
            const frac = Math.min(0.36, ease2 * 0.45);
            const pt = pathEl.getPointAtLength(len * frac);
            next[model] = {
              x: pt.x,
              y: pt.y,
              opacity: p2 < 0.85 ? 0.95 : Math.max(0, (1 - p2) * 6),
              radius: 4,
              color: wireColor("review"),
            };
          }
        }
        setRightPkts(next);

        if (p2 >= 0.62 && !arrived) {
          arrived = true;
          setPhaseReached(true);
        }
      }

      if (elapsed < TOTAL_MS) {
        raf = requestAnimationFrame(step);
      } else {
        setLeftPkt(null);
        setRightPkts({});
        setPhaseReached(true);
      }
    };

    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [activeSkill, pulseSeq, models, activeRow]);

  // Gentle auto-cycle across skills when autoPlay is on and user isn't hovering
  useEffect(() => {
    if (!autoPlay || hovered || skills.length <= 1) return;
    const id = window.setInterval(() => {
      setActiveSkill((curr) => {
        const idx = skills.indexOf(curr);
        return skills[(idx + 1) % skills.length];
      });
      setPulseSeq((n) => n + 1);
    }, 4600);
    return () => window.clearInterval(id);
  }, [autoPlay, hovered, skills]);

  if (!skills.length || !models.length) return null;

  function pickSkill(sk: string) {
    setActiveSkill(sk);
    setPulseSeq((n) => n + 1);
  }

  return (
    <section
      className="stage-card overflow-hidden rounded-2xl border border-border bg-surface"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      aria-label="Skill evaluation routing stage"
    >
      {/* Top Skill Selector Bar (Magpie .rt-top style) */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3.5">
        <div className="flex flex-wrap items-center gap-1 rounded-xl border border-border bg-elevated p-1">
          {skills.map((sk) => {
            const active = sk === activeSkill;
            return (
              <button
                key={sk}
                type="button"
                onClick={() => pickSkill(sk)}
                aria-selected={active}
                className={`rounded-lg px-2.5 py-1.5 font-mono text-xs transition-all ${
                  active
                    ? "bg-surface font-semibold text-ink shadow-[0_0_0_1px_var(--sb-border),0_1px_2px_rgba(0,0,0,0.08)]"
                    : "text-ink-muted hover:text-ink"
                }`}
              >
                {sk}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setPulseSeq((n) => n + 1)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-canvas px-2.5 py-1.5 text-[11.5px] font-medium text-ink-muted hover:border-border-strong hover:text-ink"
            title={lang === "zh" ? "重放链路动画" : "Replay routing trace"}
          >
            <RotateCw className="h-3.5 w-3.5" />
            <span>{lang === "zh" ? "重放" : "Replay"}</span>
          </button>
          <button
            type="button"
            onClick={() => setAutoPlay((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11.5px] font-medium ${
              autoPlay
                ? "border-good/35 bg-good-soft text-good"
                : "border-border bg-canvas text-ink-muted hover:text-ink"
            }`}
          >
            {autoPlay ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
            <span>{autoPlay ? (lang === "zh" ? "自动轮播" : "Auto") : lang === "zh" ? "已暂停" : "Paused"}</span>
          </button>
        </div>
      </div>

      {/* Main 3-Tier Interactive Animated Routing Stage */}
      <div
        ref={stageRef}
        className="stage-grid relative grid grid-cols-1 items-center gap-6 px-6 py-9 md:grid-cols-[212px_196px_minmax(0,1fr)] md:gap-x-16"
      >
        {/* Dynamic SVG Bezier Wires & Traveling Packets (Desktop) */}
        <svg
          className="pointer-events-none absolute inset-0 hidden h-full w-full overflow-visible md:block"
          aria-hidden="true"
        >
          {/* Left Wire: Skill -> Gate */}
          {geom.leftPath && (
            <>
              <path
                ref={leftPathRef}
                d={geom.leftPath}
                fill="none"
                stroke="var(--sb-border-strong)"
                strokeWidth="1.75"
              />
              <path
                d={geom.leftPath}
                fill="none"
                stroke="var(--sb-ink-muted)"
                strokeWidth="1.75"
                className="wire-live"
                opacity={0.55}
              />
            </>
          )}

          {/* Right Wires: Gate -> Each Model */}
          {models.map((model) => {
            const wire = geom.rightPaths[model];
            const cell = activeRow[model];
            if (!wire || !cell) return null;
            const kind = verdictKind(cell.action);
            const color = wireColor(kind);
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
                    rightPathRefs.current[model] = el;
                  }}
                  d={wire.d}
                  fill="none"
                  stroke={color}
                  strokeWidth={kind === "keep" ? 2 : 1.5}
                  opacity={kind === "keep" ? 0.25 : 0.18}
                />
                <path
                  d={wire.d}
                  fill="none"
                  stroke={color}
                  strokeWidth={kind === "keep" ? 2 : 1.5}
                  className={cls}
                  opacity={kind === "keep" ? 0.92 : kind === "remove" ? 0.65 : 0.6}
                />
                {/* Rejection barrier X marker on blocked regression wires */}
                {kind === "remove" && (
                  <g transform={`translate(${wire.midX}, ${wire.midY})`}>
                    <circle
                      r="9"
                      fill="var(--sb-surface)"
                      stroke="var(--sb-bad)"
                      strokeWidth="1.6"
                    />
                    <path
                      d="M -3 -3 L 3 3 M 3 -3 L -3 3"
                      stroke="var(--sb-bad)"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                    />
                  </g>
                )}
                {/* Internalized sparkle absorb marker on retire wires */}
                {kind === "retire" && (
                  <g transform={`translate(${wire.midX}, ${wire.midY})`}>
                    <circle
                      r="8"
                      fill="var(--sb-surface)"
                      stroke="var(--sb-retire)"
                      strokeWidth="1.5"
                      strokeDasharray="2 2"
                    />
                    <circle r="2.5" fill="var(--sb-retire)" />
                  </g>
                )}
              </g>
            );
          })}

          {/* Traveling Left Packet */}
          {leftPkt && (
            <circle
              cx={leftPkt.x}
              cy={leftPkt.y}
              r={leftPkt.radius}
              fill={leftPkt.color}
              opacity={leftPkt.opacity}
            />
          )}

          {/* Traveling Right Packets */}
          {models.map((model) => {
            const p = rightPkts[model];
            if (!p || p.opacity <= 0.02) return null;
            return (
              <g key={`pkt-${model}`}>
                <circle cx={p.x} cy={p.y} r={p.radius + 3.5} fill={p.color} opacity={p.opacity * 0.22} />
                <circle cx={p.x} cy={p.y} r={p.radius} fill={p.color} opacity={p.opacity} />
              </g>
            );
          })}
        </svg>

        {/* Tier 1: Candidate Skill Node */}
        <div
          ref={skillNodeRef}
          className={`relative z-10 flex flex-col items-center rounded-2xl border border-border-strong bg-surface px-4 py-5 text-center shadow-sm ${
            !phaseReached ? "anim-tick" : ""
          }`}
        >
          <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-border bg-elevated text-ink">
            <TrackIcon track={activeTrack} className="h-5 w-5" />
          </span>
          <div className="mt-3 max-w-full break-words font-mono text-[12.5px] leading-snug font-semibold text-ink">
            {activeSkill}
          </div>
          <div className="mt-1 text-[11px] text-ink-muted">
            {lang === "zh" ? trackMeta.shortZh : trackMeta.shortEn}
          </div>
          <span className="mt-2.5 rounded-full border border-border bg-canvas px-2.5 py-0.5 font-mono text-[10px] text-ink-subtle">
            SKILL.md
          </span>
        </div>

        {/* Tier 2: SkillAbl8 Ablation Gate Hub */}
        <div
          ref={hubNodeRef}
          className={`relative z-10 flex flex-col items-center rounded-2xl border-2 border-ink bg-surface px-4 py-5 text-center shadow-[0_0_0_5px_var(--sb-elevated)] ${
            hubTick ? "anim-tick" : ""
          }`}
        >
          <span className="flex h-10 w-10 items-end justify-center gap-[2.5px] rounded-xl bg-ink p-2">
            <i className="block h-[42%] w-[4px] rounded-[1px] bg-good/75" />
            <i className="block h-[72%] w-[4px] rounded-[1px] bg-good/90" />
            <i className="block h-full w-[4px] rounded-[1px] bg-good" />
          </span>
          <div className="mt-3 text-[13.5px] font-bold tracking-tight text-ink">
            SkillAbl8 Gate
          </div>
          <div className="mt-0.5 font-mono text-[10.5px] text-ink-subtle">
            Baseline vs Enabled
          </div>
          <div className="mt-3 flex flex-wrap justify-center gap-1">
            <span className="rounded-full bg-ink px-2.5 py-0.5 font-mono text-[10px] font-semibold text-surface">
              {lang === "zh" ? "配对消融 · 读取校验" : "Paired · Read Check"}
            </span>
          </div>
        </div>

        {/* Tier 3: Target Model Nodes */}
        <ol className="relative z-10 m-0 grid list-none gap-2.5 p-0">
          {models.map((model) => {
            const cell = activeRow[model];
            if (!cell) return null;
            const kind = verdictKind(cell.action);
            const basePct = Math.max(0, Math.min(100, (cell.baseline_rate ?? 0) * 100));
            const enPct = Math.max(0, Math.min(100, (cell.enabled_rate ?? 0) * 100));
            const readPct =
              cell.total_reads > 0
                ? Math.round((100 * cell.verified_reads) / cell.total_reads)
                : null;

            const cardBorder =
              kind === "keep"
                ? "border-good/55 hover:border-good"
                : kind === "retire"
                  ? "border-dashed border-retire/55 hover:border-retire"
                  : kind === "remove"
                    ? "border-dashed border-bad/55 hover:border-bad"
                    : "border-dashed border-warn/45 hover:border-warn";

            const tagBg =
              kind === "keep"
                ? "bg-good text-black"
                : kind === "retire"
                  ? "bg-retire text-black"
                  : kind === "remove"
                    ? "bg-bad text-white"
                    : "bg-warn text-black";

            const barFill =
              kind === "keep"
                ? "bg-good"
                : kind === "retire"
                  ? "bg-retire"
                  : kind === "remove"
                    ? "bg-bad"
                    : "bg-warn";

            const Icon =
              kind === "keep"
                ? CheckCircle2
                : kind === "retire"
                  ? Sparkles
                  : kind === "remove"
                    ? ShieldAlert
                    : Clock;

            return (
              <li
                key={model}
                ref={(el) => {
                  modelRefs.current[model] = el;
                }}
                className={`relative transition-all ${
                  phaseReached && kind === "remove" ? "anim-hit" : ""
                }`}
              >
                <button
                  type="button"
                  onClick={() => onSelectCell(activeSkill, model, cell)}
                  className={`group relative flex w-full flex-col gap-2 rounded-xl border bg-surface px-4 py-3 text-left transition-all ${cardBorder} ${
                    kind === "remove" && phaseReached ? "opacity-80 hover:opacity-100" : ""
                  }`}
                >
                  {/* Floating Magpie-style verdict pop tag */}
                  <span
                    className={`pointer-events-none absolute -top-2.5 right-3 rounded-md px-2 py-0.5 font-mono text-[10px] font-bold tracking-tight shadow-xs transition-all duration-300 ${tagBg} ${
                      phaseReached ? "translate-y-0 scale-100 opacity-100" : "translate-y-0.5 scale-95 opacity-80"
                    }`}
                  >
                    {shortTag(cell, lang)}
                  </span>

                  <div className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span
                        className={`h-2.5 w-2.5 shrink-0 rounded-full ${barFill} ${
                          kind === "keep" && phaseReached ? "dot-pulse" : ""
                        }`}
                      />
                      <span className="truncate font-mono text-[13px] font-semibold text-ink">
                        {model}
                      </span>
                      <span className="hidden items-center gap-1 text-[11px] text-ink-subtle sm:inline-flex">
                        <Icon className="h-3 w-3" />
                        <span>
                          {kind === "keep"
                            ? lang === "zh"
                              ? "可路由加载"
                              : "routed & active"
                            : kind === "retire"
                              ? lang === "zh"
                                ? "模型已内化"
                                : "already internalized"
                              : kind === "remove"
                                ? lang === "zh"
                                  ? "已拦截退化"
                                  : "blocked regression"
                                : lang === "zh"
                                  ? "等待评分"
                                  : "awaiting review"}
                        </span>
                      </span>
                    </div>

                    <div className="shrink-0 font-mono text-xs text-ink-muted">
                      <span>{Math.round(basePct)}%</span>
                      <span className="mx-1 text-ink-subtle">→</span>
                      <strong className="text-ink">{Math.round(enPct)}%</strong>
                      {readPct != null && (
                        <span className="ml-2 hidden text-[10px] text-ink-subtle sm:inline">
                          read {readPct}%
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Before -> After micro progress track */}
                  <div className="relative h-1.5 overflow-hidden rounded-full bg-surface-2">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${barFill}`}
                      style={{ width: `${enPct}%` }}
                    />
                    <span
                      className="absolute top-0 bottom-0 w-[2px] bg-ink/85"
                      style={{ left: `calc(${basePct}% - 1px)` }}
                    />
                  </div>
                </button>
              </li>
            );
          })}
        </ol>
      </div>

      {/* Live Narrative Caption & Telemetry Footer (Magpie .rt-foot style) */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border bg-elevated/45 px-5 py-3.5">
        <p className="m-0 flex items-center gap-2 text-xs leading-relaxed text-ink-muted">
          <ShieldCheck className="h-4 w-4 shrink-0 text-good" />
          <span>{buildNarrative(activeSkill, models, activeRow, lang)}</span>
        </p>

        <div className="flex items-center gap-4 font-mono text-[11px]">
          <span className="inline-flex items-center gap-1.5 text-good">
            <strong className="text-sm">{stats.passed}</strong>
            <span>{lang === "zh" ? "放行" : "routed"}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-retire">
            <Archive className="h-3 w-3" />
            <strong className="text-sm">{stats.retired}</strong>
            <span>{lang === "zh" ? "内化退役" : "retired"}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-bad">
            <strong className="text-sm">{stats.blocked}</strong>
            <span>{lang === "zh" ? "拦截" : "blocked"}</span>
          </span>
          {stats.held > 0 && (
            <span className="inline-flex items-center gap-1.5 text-warn">
              <strong className="text-sm">{stats.held}</strong>
              <span>{lang === "zh" ? "待评" : "review"}</span>
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
