"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { NoticeTable } from "@/components/notice-table";
import { StatCard } from "@/components/stat-card";
import { useApi } from "@/lib/api";
import type { Facets, Notice, Page, RunLog, Source, Stats, TodayItem } from "@/lib/types";
import { TaskIcon } from "@/components/study";
import { formatDateTime, timeAgo } from "@/lib/utils";

export default function DashboardPage() {
  const [region, setRegion] = useState("");
  const [organization, setOrganization] = useState("");
  const [closing, setClosing] = useState(false);

  const stats = useApi<Stats>("/stats");
  const facets = useApi<Facets>("/notices/facets");
  const notices = useApi<Page<Notice>>("/notices", {
    type: "recruitment", region, organization, closing_within_days: closing ? 7 : undefined,
    sort: "created_at", order: "desc", page_size: 10,
  });
  const failing = useApi<Page<Source>>("/sources", { failing: true, page_size: 5 });
  const runs = useApi<Page<RunLog>>("/runs", { page_size: 5 });
  const study = useApi<TodayItem[]>("/applications/today");

  const s = stats.data;
  const last = s?.last_run;

  return (
    <div className="grid gap-6">
      {stats.error && <p className="text-sm text-destructive">{stats.error.message}</p>}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Active sources" value={s ? s.sources.active : "–"}
          hint={s ? `${s.sources.total} saved · ${s.sources.paused} paused` : undefined} />
        <StatCard label="Failing sources" value={s ? s.sources.failing : "–"} tone={s && s.sources.failing > 0 ? "danger" : undefined}
          hint="3+ failed checks in a row" />
        <StatCard label="Open notices" value={s ? s.notices.open : "–"} hint="last date not passed" />
        <StatCard label="Closing in 7 days" value={s ? s.notices.closing_7d : "–"} tone={s && s.notices.closing_7d > 0 ? "warn" : undefined} />
        <StatCard label="New this week" value={s ? s.notices.new_7d : "–"} hint="first seen in last 7 days" />
        <StatCard label="Last run" value={last ? timeAgo(last.finished_at ?? last.started_at) : "never"}
          hint={s ? (last
            ? `${last.sources_checked} checked · ${last.new_notices} new · ${last.failures} failed`
            : `Daily at ${String(s.check_hour).padStart(2, "0")}:00 IST`) : undefined} />
      </div>

      {study.data && study.data.length > 0 && (
        <Card>
          <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
            <div className="space-y-1">
              <CardTitle>Today&apos;s study</CardTitle>
              <CardDescription>
                {study.data.filter((t) => t.done).length} of {study.data.length} done
              </CardDescription>
            </div>
            <Button asChild variant="outline" size="sm"><Link href="/applications">Study plans</Link></Button>
          </CardHeader>
          <CardContent className="grid gap-2">
            {study.data.map((t) => (
              <Link key={t.id} href={`/applications/${t.application_id}`}
                    className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-accent">
                <TaskIcon type={t.task_type} />
                <span className={t.done ? "text-muted-foreground line-through" : "font-medium"}>{t.topic}</span>
                <span className="truncate text-muted-foreground">· {t.exam_name ?? t.designation ?? t.organization}</span>
                {t.hours ? <span className="ml-auto shrink-0 text-xs text-muted-foreground">{t.hours} h</span> : null}
              </Link>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
          <div className="space-y-1">
            <CardTitle>Latest notices</CardTitle>
            <CardDescription>Recruitment notices, newest first.</CardDescription>
          </div>
          <Button asChild variant="outline" size="sm"><Link href="/notices">View all</Link></Button>
        </CardHeader>
        <CardContent>
          <div className="mb-4 flex flex-wrap items-end gap-4">
            <div className="grid gap-1.5">
              <Label htmlFor="f-region">Region</Label>
              <Select id="f-region" value={region} onChange={(e) => setRegion(e.target.value)} className="w-56">
                <option value="">All regions</option>
                {facets.data?.regions.map((r) => <option key={r.value} value={r.value}>{r.value} ({r.count})</option>)}
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="f-org">Organization</Label>
              <Select id="f-org" value={organization} onChange={(e) => setOrganization(e.target.value)} className="w-56">
                <option value="">All organizations</option>
                {facets.data?.organizations.map((o) => <option key={o.value} value={o.value}>{o.value} ({o.count})</option>)}
              </Select>
            </div>
            <div className="flex items-center gap-2 pb-1.5">
              <Switch id="f-closing" checked={closing} onCheckedChange={setClosing} />
              <Label htmlFor="f-closing">Closing within 7 days</Label>
            </div>
          </div>
          {notices.error ? <p className="text-sm text-destructive">{notices.error.message}</p>
            : <NoticeTable items={notices.data?.items ?? []} />}
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex-row items-start justify-between space-y-0">
            <div className="space-y-1">
              <CardTitle>Failing sources</CardTitle>
              <CardDescription>Failed 3 or more checks in a row.</CardDescription>
            </div>
            <Button asChild variant="outline" size="sm"><Link href="/sources?failing=true">Manage</Link></Button>
          </CardHeader>
          <CardContent>
            {failing.data && failing.data.items.length === 0 && (
              <p className="text-sm text-muted-foreground">All sources are healthy.</p>
            )}
            <ul className="grid gap-3">
              {failing.data?.items.map((src) => (
                <li key={src.id} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{src.label}</span>
                    <Badge variant="destructive">{src.consecutive_failures}x failed</Badge>
                  </div>
                  <p className="mt-1 break-words text-xs text-muted-foreground">{src.last_error ?? "No error recorded"}</p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex-row items-start justify-between space-y-0">
            <div className="space-y-1">
              <CardTitle>Recent runs</CardTitle>
              <CardDescription>
                {s ? `Daily check at ${String(s.check_hour).padStart(2, "0")}:00 IST` : "Daily checks"}
              </CardDescription>
            </div>
            <Button asChild variant="outline" size="sm"><Link href="/runs">All runs</Link></Button>
          </CardHeader>
          <CardContent>
            {runs.data && runs.data.items.length === 0 && (
              <p className="text-sm text-muted-foreground">No runs yet.</p>
            )}
            <ul className="grid gap-2">
              {runs.data?.items.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-2 rounded-md border p-3 text-sm">
                  <div>
                    <div className="font-medium">Run #{r.id}</div>
                    <div className="text-xs text-muted-foreground">{formatDateTime(r.started_at)}</div>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <span>{r.sources_checked} checked</span>
                    <span>{r.new_notices} new</span>
                    <Badge variant={r.failures ? "destructive" : "secondary"}>{r.failures} failed</Badge>
                    {!r.finished_at && <Badge variant="warning">incomplete</Badge>}
                  </div>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
