"use client";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Countdown, ProgressBar, StatusBadge, TaskRow } from "@/components/study";
import { ApiError, api, useApi } from "@/lib/api";
import type { Application, PlanItem } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export default function ApplicationsPage() {
  const { data, error, isLoading, mutate } = useApi<Application[]>("/applications", undefined, {
    // keep polling while something is still being researched
    refreshInterval: (d) => (d?.some((a) => a.status === "queued" || a.status === "researching") ? 4000 : 0),
  });
  const [busy, setBusy] = useState<number | null>(null);

  async function toggle(item: PlanItem) {
    setBusy(item.id);
    try {
      await api(`/applications/plan-items/${item.id}`, { method: "PATCH", body: { done: !item.done } });
      await mutate();
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not update the task");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid gap-4">
      <div>
        <h1 className="text-xl font-semibold">Study plans</h1>
        <p className="text-sm text-muted-foreground">
          One plan per exam you applied for. Mark a notice with <b>I applied</b> on the Notices page to add one.
        </p>
      </div>
      {error && <p className="text-sm text-destructive">{error.message}</p>}
      {isLoading && !data && <p className="text-sm text-muted-foreground">Loading…</p>}
      {data && data.length === 0 && (
        <Card>
          <CardContent className="p-8 text-center text-sm text-muted-foreground">
            No applications yet. Open <Link href="/notices" className="text-primary hover:underline">Notices</Link> and
            press <b>I applied</b> on a recruitment notice.
          </CardContent>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {data?.map((a) => (
          <Card key={a.id}>
            <CardHeader>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <CardTitle className="leading-snug">
                    <Link href={`/applications/${a.id}`} className="hover:underline">
                      {a.exam_name ?? a.notice.designation ?? "Application"}
                    </Link>
                  </CardTitle>
                  <CardDescription className="mt-1">
                    {a.notice.organization ?? "—"}{a.notice.designation && a.exam_name ? ` · ${a.notice.designation}` : ""}
                  </CardDescription>
                </div>
                <StatusBadge status={a.status} />
              </div>
            </CardHeader>
            <CardContent className="grid gap-4">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <Countdown days={a.days_left} estimated={a.exam_date_is_estimated} />
                <div className="text-right text-xs text-muted-foreground">
                  Exam {formatDate(a.exam_date)} · {a.daily_hours} h/day · {a.language}
                </div>
              </div>
              {a.status === "ready" && <ProgressBar done={a.progress.done} total={a.progress.total} />}
              {a.progress.overdue > 0 && (
                <p className="text-xs text-warning">{a.progress.overdue} earlier task(s) not done yet</p>
              )}
              {a.status === "failed" && <p className="text-sm text-destructive">{a.error}</p>}
              {a.today.length > 0 && (
                <div className="grid gap-2">
                  <div className="text-sm font-medium">Today</div>
                  {a.today.map((t) => <TaskRow key={t.id} item={t} onToggle={toggle} busy={busy === t.id} />)}
                </div>
              )}
              <Link href={`/applications/${a.id}`} className="text-sm text-primary hover:underline">Open full plan →</Link>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
