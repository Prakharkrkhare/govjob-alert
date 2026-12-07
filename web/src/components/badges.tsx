import { Badge } from "@/components/ui/badge";
import { daysUntil } from "@/lib/utils";
import type { NoticeType, Source, SourceType } from "@/lib/types";

const TYPE_LABEL: Record<NoticeType, string> = {
  recruitment: "Recruitment", result: "Result", admit_card: "Admit card",
  exam_date_change: "Exam date change", other: "Other",
};

export function NoticeTypeBadge({ type }: { type: NoticeType }) {
  if (type === "recruitment") return null;
  return <Badge variant="secondary">{TYPE_LABEL[type]}</Badge>;
}

export function SourceTypeBadge({ type }: { type: SourceType }) {
  return <Badge variant="outline">{type}</Badge>;
}

/** Days left until a deadline, coloured by urgency. */
export function DueBadge({ date }: { date: string | null }) {
  if (!date) return null;
  const d = daysUntil(date);
  if (d < 0) return <Badge variant="secondary">Closed</Badge>;
  if (d === 0) return <Badge variant="destructive">Last day</Badge>;
  if (d <= 3) return <Badge variant="destructive">{d}d left</Badge>;
  if (d <= 7) return <Badge variant="warning">{d}d left</Badge>;
  return <Badge variant="outline">{d}d left</Badge>;
}

export function SourceStatusBadge({ source }: { source: Pick<Source, "last_status" | "consecutive_failures" | "failing" | "active"> }) {
  if (!source.active) return <Badge variant="secondary">Paused</Badge>;
  if (source.failing) return <Badge variant="destructive">Failing ({source.consecutive_failures}x)</Badge>;
  if (source.last_status === "failed") return <Badge variant="warning">Last check failed</Badge>;
  if (source.last_status === "ok") return <Badge variant="success">OK</Badge>;
  if (source.last_status === "unchanged") return <Badge variant="success">OK (unchanged)</Badge>;
  return <Badge variant="secondary">Not checked yet</Badge>;
}
