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
  keep: { zh: "保留", en: "Keep" },
  install: { zh: "安装", en: "Install" },
  retire: { zh: "可退役", en: "Retire" },
  remove: { zh: "移除", en: "Remove" },
  review: { zh: "待评", en: "Review" },
  skip: { zh: "跳过", en: "Skip" },
  ship_v2: { zh: "发布 v2", en: "Ship v2" },
  keep_v1: { zh: "保留 v1", en: "Keep v1" },
  retire_both: { zh: "均可退役", en: "Retire both" },
};

export function actionTone(action: DecisionAction): {
  dot: string;
  text: string;
  pill: string;
  wash: string;
  bar: string;
} {
  if (action === "keep" || action === "install" || action === "ship_v2") {
    return {
      dot: "bg-good",
      text: "text-good",
      pill: "bg-good-soft text-good border-good/20",
      wash: "bg-good-wash hover:bg-good-soft/80",
      bar: "bg-good",
    };
  }
  if (action === "retire" || action === "retire_both") {
    return {
      dot: "bg-retire",
      text: "text-retire",
      pill: "bg-retire-soft text-retire border-retire/20",
      wash: "bg-retire-wash hover:bg-retire-soft/80",
      bar: "bg-retire",
    };
  }
  if (action === "remove" || action === "keep_v1") {
    return {
      dot: "bg-bad",
      text: "text-bad",
      pill: "bg-bad-soft text-bad border-bad/20",
      wash: "bg-bad-wash hover:bg-bad-soft/80",
      bar: "bg-bad",
    };
  }
  return {
    dot: "bg-warn",
    text: "text-warn",
    pill: "bg-warn-soft text-warn border-warn/20",
    wash: "bg-warn-wash hover:bg-warn-soft/75",
    bar: "bg-warn",
  };
}

/** Whisper-quiet dot + label for dense heatmap cells (no clunky bordered pill). */
export function ActionDot({ action, lang }: { action: DecisionAction; lang: Language }) {
  const tone = actionTone(action);
  const label = COMPACT_ACTION[action]?.[lang] ?? action;
  return (
    <span className={`inline-flex items-center gap-1.5 text-[11px] font-medium ${tone.text}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} />
      <span>{label}</span>
    </span>
  );
}

/** Refined hairline badge for headers, drawers, and run tables. */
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
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium tracking-tight ${
        compact ? "px-2 py-0.5 text-[10px]" : "px-2.5 py-0.5 text-[11px]"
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
    <span className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-subtle">
      <TrackIcon track={track} className="h-3 w-3 shrink-0 opacity-80" />
      <span>{lang === "zh" ? meta.shortZh : meta.shortEn}</span>
    </span>
  );
}
