import {
  BookOpen,
  GitBranch,
  Layers,
  Palette,
  PenLine,
  Wrench,
} from "lucide-react";
import type { DecisionAction, Language, TrackId } from "../types";
import { ACTION_LABEL, TRACK_META } from "../i18n";

const COMPACT_ACTION: Record<DecisionAction, { zh: string; en: string }> = {
  keep: { zh: "PASS", en: "PASS" },
  install: { zh: "PASS", en: "PASS" },
  retire: { zh: "RETIRE", en: "RETIRE" },
  remove: { zh: "BLOCK", en: "BLOCK" },
  review: { zh: "REVIEW", en: "REVIEW" },
  skip: { zh: "SKIP", en: "SKIP" },
  ship_v2: { zh: "SHIP V2", en: "SHIP V2" },
  keep_v1: { zh: "KEEP V1", en: "KEEP V1" },
  retire_both: { zh: "RETIRE", en: "RETIRE" },
};

export function actionTone(action: DecisionAction): {
  dot: string;
  text: string;
  pill: string;
  headerBg: string;
  wash: string;
  bar: string;
} {
  if (action === "keep" || action === "install" || action === "ship_v2") {
    return {
      dot: "bg-good",
      text: "text-good",
      pill: "bg-good-soft text-good border-good/25",
      headerBg: "bg-good-soft/80 text-good",
      wash: "bg-good-wash hover:bg-good-soft/65",
      bar: "bg-good",
    };
  }
  if (action === "retire" || action === "retire_both") {
    return {
      dot: "bg-retire",
      text: "text-retire",
      pill: "bg-retire-soft text-retire border-retire/25",
      headerBg: "bg-retire-soft/80 text-retire",
      wash: "bg-retire-wash hover:bg-retire-soft/65",
      bar: "bg-retire",
    };
  }
  if (action === "remove" || action === "keep_v1") {
    return {
      dot: "bg-bad",
      text: "text-bad",
      pill: "bg-bad-soft text-bad border-bad/25",
      headerBg: "bg-bad-soft/85 text-bad",
      wash: "bg-bad-wash hover:bg-bad-soft/65",
      bar: "bg-bad",
    };
  }
  return {
    dot: "bg-warn",
    text: "text-warn",
    pill: "bg-warn-soft text-warn border-warn/25",
    headerBg: "bg-warn-soft/90 text-warn",
    wash: "bg-warn-wash hover:bg-warn-soft/65",
    bar: "bg-warn",
  };
}

export function ActionDot({ action, lang }: { action: DecisionAction; lang: Language }) {
  const tone = actionTone(action);
  const label = COMPACT_ACTION[action]?.[lang] ?? action;
  return (
    <span className={`inline-flex items-center gap-1.5 font-mono text-[10.5px] font-semibold ${tone.text}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
      <span>{label}</span>
    </span>
  );
}

export function ActionBadge({
  action,
  lang,
  compact = false,
}: {
  action: DecisionAction;
  lang: Language;
  compact?: boolean;
}) {
  const tone = actionTone(action);
  const label = compact
    ? (COMPACT_ACTION[action]?.[lang] ?? action)
    : (ACTION_LABEL[action]?.[lang] ?? action);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border font-mono font-semibold tracking-tight ${
        compact ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-[11px]"
      } ${tone.pill}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
      <span>{label}</span>
    </span>
  );
}

export function TrackIcon({
  track,
  className = "h-3.5 w-3.5",
}: {
  track: TrackId;
  className?: string;
}) {
  switch (track) {
    case "knowledge":
      return <BookOpen className={className} />;
    case "workflow":
      return <GitBranch className={className} />;
    case "visual":
      return <Palette className={className} />;
    case "prose":
      return <PenLine className={className} />;
    case "tooling":
      return <Wrench className={className} />;
    case "meta":
      return <Layers className={className} />;
  }
}

export function TrackBadge({ track, lang }: { track: TrackId; lang: Language }) {
  const meta = TRACK_META[track] ?? TRACK_META.workflow;
  return (
    <span className="inline-flex items-center gap-1 font-mono text-[10.5px] font-medium text-ink-subtle">
      <TrackIcon track={track} className="h-3 w-3 shrink-0 opacity-80" />
      <span>{lang === "zh" ? meta.shortZh : meta.shortEn}</span>
    </span>
  );
}
