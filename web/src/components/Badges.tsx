import {
  AlertTriangle,
  Archive,
  BookOpen,
  CheckCircle2,
  Clock,
  GitBranch,
  Layers,
  Palette,
  PenLine,
  Wrench,
} from "lucide-react";
import type { DecisionAction, Language, TrackId } from "../types";
import { ACTION_LABEL, TRACK_META } from "../i18n";

export function ActionBadge({
  action,
  lang,
  compact = false,
}: {
  action: DecisionAction;
  lang: Language;
  compact?: boolean;
}) {
  const label = ACTION_LABEL[action]?.[lang] ?? action;
  const styles: Record<string, string> = {
    keep: "bg-good-soft text-good border-good/20",
    install: "bg-good-soft text-good border-good/20",
    ship_v2: "bg-good-soft text-good border-good/20",
    retire: "bg-retire-soft text-retire border-retire/20",
    retire_both: "bg-retire-soft text-retire border-retire/20",
    remove: "bg-bad-soft text-bad border-bad/20",
    keep_v1: "bg-bad-soft text-bad border-bad/20",
    review: "bg-warn-soft text-warn border-warn/25",
    skip: "bg-warn-soft text-warn border-warn/25",
  };
  const cls = styles[action] ?? "bg-surface-2 text-ink-muted border-border";

  const Icon =
    action === "keep" || action === "install" || action === "ship_v2"
      ? CheckCircle2
      : action === "retire" || action === "retire_both"
        ? Archive
        : action === "remove" || action === "keep_v1"
          ? AlertTriangle
          : Clock;

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border font-mono font-semibold tracking-tight ${
        compact ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-[11px]"
      } ${cls}`}
    >
      <Icon className={compact ? "h-3 w-3 shrink-0" : "h-3.5 w-3.5 shrink-0"} />
      <span>{label}</span>
    </span>
  );
}

export function TrackIcon({ track, className = "h-3.5 w-3.5" }: { track: TrackId; className?: string }) {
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
    <span className="inline-flex items-center gap-1 rounded-md border border-border bg-surface-2/80 px-1.5 py-0.5 text-[11px] font-medium text-ink-muted">
      <TrackIcon track={track} className="h-3 w-3 text-ink-subtle" />
      <span>{lang === "zh" ? meta.shortZh : meta.shortEn}</span>
    </span>
  );
}
