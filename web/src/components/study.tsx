"use client";
import { BookOpen, ClipboardCheck, Loader2, Repeat } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { ApplicationStatus, PlanItem, TaskType } from "@/lib/types";
import { cn } from "@/lib/utils";

export const TASK_LABEL: Record<TaskType, string> = { learn: "Learn", revise: "Revise", mock_test: "Mock test" };

export function TaskIcon({ type, className }: { type: TaskType; className?: string }) {
  const C = type === "learn" ? BookOpen : type === "revise" ? Repeat : ClipboardCheck;
  return <C className={cn("h-4 w-4 shrink-0", type === "mock_test" ? "text-warning" : type === "revise" ? "text-success" : "text-primary", className)} />;
}

export function StatusBadge({ status }: { status: ApplicationStatus }) {
  if (status === "ready") return <Badge variant="success">Plan ready</Badge>;
  if (status === "failed") return <Badge variant="destructive">Research failed</Badge>;
  return (
    <Badge variant="secondary" className="gap-1">
      <Loader2 className="h-3 w-3 animate-spin" /> {status === "queued" ? "Queued" : "Researching"}
    </Badge>
  );
}

export function ProgressBar({ done, total }: { done: number; total: number }) {
  const pct = total ? Math.round((done / total) * 100) : 0;
  return (
    <div className="grid gap-1">
      <div className="h-2 overflow-hidden rounded-full bg-secondary">
        <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${pct}%` }} />
      </div>
      <div className="text-xs text-muted-foreground">{done} of {total} tasks done ({pct}%)</div>
    </div>
  );
}

export function Countdown({ days, estimated }: { days: number | null; estimated: boolean }) {
  if (days === null) return <span className="text-muted-foreground">Exam date unknown</span>;
  if (days < 0) return <span className="text-muted-foreground">Exam passed</span>;
  return (
    <span>
      <span className="text-2xl font-semibold tabular-nums">{days}</span>
      <span className="ml-1 text-sm text-muted-foreground">day{days === 1 ? "" : "s"} to exam{estimated ? " (estimated)" : ""}</span>
    </span>
  );
}

export function TaskRow({ item, onToggle, busy, children }: {
  item: PlanItem; onToggle: (item: PlanItem) => void; busy?: boolean; children?: React.ReactNode;
}) {
  return (
    <div className={cn("flex gap-3 rounded-md border p-3", item.done && "bg-muted/50")}>
      <input
        type="checkbox"
        aria-label={`Mark ${item.topic} done`}
        className="mt-0.5 h-4 w-4 shrink-0 accent-[hsl(var(--primary))]"
        checked={item.done}
        disabled={busy}
        onChange={() => onToggle(item)}
      />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <TaskIcon type={item.task_type} />
          <span className={cn("font-medium", item.done && "text-muted-foreground line-through")}>{item.topic}</span>
          <span className="text-xs text-muted-foreground">{TASK_LABEL[item.task_type]}{item.hours ? ` · ${item.hours} h` : ""}</span>
        </div>
        <p className={cn("mt-1 text-sm text-muted-foreground", item.done && "line-through")}>{item.description}</p>
        {children}
      </div>
    </div>
  );
}
