"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ArrowLeft, ExternalLink, FileText, Loader2, PlayCircle, RefreshCw, Search, Trash2, Globe, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Countdown, ProgressBar, StatusBadge, TaskRow } from "@/components/study";
import { ApiError, api, useApi } from "@/lib/api";
import type { ApplicationDetail, PlanItem, StudyResource } from "@/lib/types";
import { cn, formatDate, todayIST } from "@/lib/utils";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong");
type Tab = "plan" | "syllabus" | "resources";

function ResourceIcon({ r }: { r: StudyResource }) {
  if (r.type === "video") return <PlayCircle className="h-4 w-4 shrink-0 text-destructive" />;
  if (r.type === "pdf") return <FileText className="h-4 w-4 shrink-0 text-warning" />;
  return <Globe className="h-4 w-4 shrink-0 text-primary" />;
}

function ResourceLink({ r }: { r: StudyResource }) {
  return (
    <a href={r.url} target="_blank" rel="noopener noreferrer"
       className="inline-flex max-w-full items-center gap-1.5 text-sm text-primary hover:underline">
      <ResourceIcon r={r} /> <span className="truncate">{r.title}</span> <ExternalLink className="h-3 w-3 shrink-0" />
    </a>
  );
}

function weekLabel(iso: string, start: string): string {
  const days = Math.floor((Date.parse(iso) - Date.parse(start)) / 86_400_000);
  return `Week ${Math.floor(days / 7) + 1}`;
}

export default function ApplicationPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: a, error, mutate } = useApi<ApplicationDetail>(`/applications/${id}`, undefined, {
    refreshInterval: (d) => (d && (d.status === "queued" || d.status === "researching" || d.jobs_pending > 0) ? 3000 : 0),
  });
  const [tab, setTab] = useState<Tab>("plan");
  const [busy, setBusy] = useState<string | null>(null);
  const [showPast, setShowPast] = useState(false);
  const [edit, setEdit] = useState<{ hours: string; exam: string } | null>(null);
  const today = todayIST();

  const resById = useMemo(() => new Map((a?.resources ?? []).map((r) => [r.id, r])), [a?.resources]);
  const groups = useMemo(() => {
    if (!a) return [];
    const items = a.plan.filter((p) => showPast || p.plan_date >= today || !p.done);
    const out: { week: string; days: { date: string; items: PlanItem[] }[] }[] = [];
    const start = a.plan[0]?.plan_date ?? today;
    for (const p of items) {
      const w = weekLabel(p.plan_date, start);
      let g = out[out.length - 1];
      if (!g || g.week !== w) { g = { week: w, days: [] }; out.push(g); }
      let d = g.days[g.days.length - 1];
      if (!d || d.date !== p.plan_date) { d = { date: p.plan_date, items: [] }; g.days.push(d); }
      d.items.push(p);
    }
    return out;
  }, [a, showPast, today]);
  const resourceGroups = useMemo(() => {
    const m = new Map<string, StudyResource[]>();
    for (const r of a?.resources ?? []) m.set(r.topic, [...(m.get(r.topic) ?? []), r]);
    return [...m.entries()];
  }, [a?.resources]);
  const subjects = useMemo(() => {
    const m = new Map<string, NonNullable<ApplicationDetail["syllabus"]>["topics"]>();
    for (const t of a?.syllabus?.topics ?? []) m.set(t.subject, [...(m.get(t.subject) ?? []), t]);
    return [...m.entries()];
  }, [a?.syllabus]);

  if (error) return <p className="text-sm text-destructive">{error.message}</p>;
  if (!a) return <p className="text-sm text-muted-foreground">Loading…</p>;

  async function toggle(item: PlanItem) {
    setBusy(`item-${item.id}`);
    try {
      await api(`/applications/plan-items/${item.id}`, { method: "PATCH", body: { done: !item.done } });
      await mutate();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  }

  async function regenerate(research: boolean) {
    setBusy(research ? "research" : "replan");
    try {
      await api(`/applications/${id}/regenerate`, { method: "POST", query: { research } });
      toast.success(research ? "Researching again…" : "Re-planning from today…");
      await mutate();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  }

  async function saveEdit() {
    if (!edit) return;
    setBusy("edit");
    try {
      const body: Record<string, unknown> = {};
      if (edit.hours && Number(edit.hours) !== a!.daily_hours) body.daily_hours = Number(edit.hours);
      if (edit.exam !== (a!.exam_date_is_estimated ? "" : a!.exam_date ?? "")) body.exam_date = edit.exam || null;
      if (Object.keys(body).length) {
        await api(`/applications/${id}`, { method: "PATCH", body });
        toast.success("Saved. Your plan is being rebuilt from today.");
      }
      setEdit(null);
      await mutate();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  }

  async function remove() {
    if (!window.confirm("Delete this application and its study plan?")) return;
    setBusy("delete");
    try {
      await api(`/applications/${id}`, { method: "DELETE" });
      toast.success("Deleted");
      router.push("/applications");
    } catch (e) { toast.error(errMsg(e)); setBusy(null); }
  }

  const working = a.status === "queued" || a.status === "researching";
  const n = a.notice;

  return (
    <div className="grid gap-4">
      <Link href="/applications" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Study plans
      </Link>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <CardTitle className="text-xl leading-snug">{a.exam_name ?? n.designation ?? "Application"}</CardTitle>
              <CardDescription className="mt-1">
                {n.organization ?? "—"}{n.designation ? ` · ${n.designation}` : ""}{n.region ? ` · ${n.region}` : ""}
              </CardDescription>
              <div className="mt-2 flex flex-wrap gap-3 text-sm">
                {n.application_link && <a className="text-primary hover:underline" href={n.application_link} target="_blank" rel="noopener noreferrer">Apply page</a>}
                {n.notice_link && <a className="text-primary hover:underline" href={n.notice_link} target="_blank" rel="noopener noreferrer">Notice</a>}
                {n.notification_pdf_url && <a className="text-primary hover:underline" href={n.notification_pdf_url} target="_blank" rel="noopener noreferrer">Notification PDF</a>}
              </div>
            </div>
            <StatusBadge status={a.status} />
          </div>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <Countdown days={a.days_left} estimated={a.exam_date_is_estimated} />
              <div className="text-xs text-muted-foreground">Exam {formatDate(a.exam_date)}{a.exam_date_is_estimated ? " (estimate – updates when announced)" : ""}</div>
            </div>
            <div className="text-sm">
              <div>{a.daily_hours} h/day · {a.language}</div>
              <div className="text-xs text-muted-foreground">Applied {formatDate(a.applied_on)} · last date {formatDate(n.last_date)}</div>
            </div>
            {a.status === "ready" && <ProgressBar done={a.progress.done} total={a.progress.total} />}
          </div>

          {working && (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Reading the notification, searching the syllabus and free material,
              then building your plan. This usually takes under a minute.
            </p>
          )}
          {a.error && a.status !== "failed" && (
            <p className="text-sm text-warning">
              Last research attempt failed: {a.error}. {a.status === "ready" ? "Your current plan is kept. " : ""}
              It is retried automatically on the hourly run, or press Research again after fixing it.
            </p>
          )}
          {a.status === "failed" && (
            <p className="text-sm text-destructive">Research failed: {a.error}. Check the API keys in .env, then press Research again.</p>
          )}

          {edit ? (
            <div className="flex flex-wrap items-end gap-3 rounded-md border p-3">
              <div className="grid gap-1.5">
                <Label htmlFor="e-hours">Hours per day</Label>
                <Input id="e-hours" className="w-28" type="number" min={0.5} max={16} step={0.5}
                  value={edit.hours} onChange={(e) => setEdit({ ...edit, hours: e.target.value })} />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="e-exam">Exam date (empty = notice / estimate)</Label>
                <Input id="e-exam" type="date" min={today} value={edit.exam} onChange={(e) => setEdit({ ...edit, exam: e.target.value })} />
              </div>
              <Button onClick={saveEdit} disabled={busy === "edit"}>{busy === "edit" && <Loader2 className="animate-spin" />} Save & re-plan</Button>
              <Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
            </div>
          ) : (
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" size="sm"
                onClick={() => setEdit({ hours: String(a.daily_hours), exam: a.exam_date_is_estimated ? "" : a.exam_date ?? "" })}>
                Change hours / exam date
              </Button>
              <Button variant="outline" size="sm" onClick={() => regenerate(false)} disabled={working || !!busy || !a.syllabus}>
                {busy === "replan" ? <Loader2 className="animate-spin" /> : <RefreshCw />} Re-plan from today
              </Button>
              <Button variant="outline" size="sm" onClick={() => regenerate(true)} disabled={working || !!busy}>
                {busy === "research" ? <Loader2 className="animate-spin" /> : <Search />} Research again
              </Button>
              <Button variant="ghost" size="sm" className="text-destructive" onClick={remove} disabled={!!busy}>
                <Trash2 /> Delete
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      {a.status === "ready" || a.plan.length > 0 ? (
        <>
          <div className="flex gap-1 border-b">
            {(["plan", "syllabus", "resources"] as Tab[]).map((t) => (
              <button key={t} onClick={() => setTab(t)}
                className={cn("-mb-px border-b-2 px-4 py-2 text-sm font-medium capitalize",
                  tab === t ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
                {t === "plan" ? `Plan (${a.plan.length})` : t === "resources" ? `Resources (${a.resources.length})` : "Syllabus"}
              </button>
            ))}
          </div>

          {tab === "plan" && (
            <div className="grid gap-4">
              <label className="flex items-center gap-2 text-sm text-muted-foreground">
                <input type="checkbox" checked={showPast} onChange={(e) => setShowPast(e.target.checked)} /> Show finished past days
              </label>
              {groups.length === 0 && <p className="text-sm text-muted-foreground">Nothing left to show.</p>}
              {groups.map((g) => (
                <Card key={g.week}>
                  <CardHeader><CardTitle className="text-sm">{g.week}</CardTitle></CardHeader>
                  <CardContent className="grid gap-4">
                    {g.days.map((d) => (
                      <div key={d.date} className="grid gap-2">
                        <div className={cn("flex items-center gap-2 text-sm font-medium",
                          d.date === today ? "text-primary" : d.date < today ? "text-muted-foreground" : "")}>
                          {formatDate(d.date)}
                          {d.date === today && <Badge>Today</Badge>}
                          {d.date < today && d.items.some((i) => !i.done) && <Badge variant="warning">Overdue</Badge>}
                        </div>
                        {d.items.map((item) => (
                          <TaskRow key={item.id} item={item} onToggle={toggle} busy={busy === `item-${item.id}`}>
                            {item.resource_ids.length > 0 && (
                              <div className="mt-2 flex flex-col gap-1">
                                {item.resource_ids.map((rid) => resById.get(rid)).filter(Boolean).map((r) => (
                                  <ResourceLink key={r!.id} r={r!} />
                                ))}
                              </div>
                            )}
                          </TaskRow>
                        ))}
                      </div>
                    ))}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}

          {tab === "syllabus" && (
            <Card>
              <CardContent className="grid gap-5 p-5">
                {a.syllabus?.exam_pattern && (
                  <div><div className="text-sm font-medium">Exam pattern</div><p className="text-sm text-muted-foreground">{a.syllabus.exam_pattern}</p></div>
                )}
                {a.syllabus?.basis === "general" && (
                  <p className="rounded-md bg-warning/10 p-3 text-sm text-warning">
                    The official notification did not include a syllabus, so this is the standard syllabus for this kind of exam. Check the official notice when it is published.
                  </p>
                )}
                {subjects.map(([subj, topics]) => (
                  <div key={subj}>
                    <div className="mb-2 font-medium">{subj}</div>
                    <ul className="grid gap-2">
                      {topics.map((t) => (
                        <li key={t.name} className="text-sm">
                          <span className="font-medium">{t.name}</span>
                          {t.weight === 3 && <Badge variant="outline" className="ml-2">High weight</Badge>}
                          {t.subtopics.length > 0 && <div className="text-muted-foreground">{t.subtopics.join(" · ")}</div>}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
                {(a.syllabus?.sources.length ?? 0) > 0 && (
                  <div className="text-xs text-muted-foreground">
                    Researched from: {a.syllabus!.sources.map((u, i) => (
                      <a key={u} href={u} target="_blank" rel="noopener noreferrer" className="hover:underline">{i ? ", " : ""}{new URL(u).hostname}</a>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {tab === "resources" && (
            <div className="grid gap-4 md:grid-cols-2">
              {resourceGroups.length === 0 && (
                <p className="text-sm text-muted-foreground">No resources found. Set TAVILY_API_KEY in .env and press Research again.</p>
              )}
              {resourceGroups.map(([topic, rs]) => (
                <Card key={topic}>
                  <CardHeader><CardTitle className="text-sm">{topic}</CardTitle></CardHeader>
                  <CardContent className="grid gap-3">
                    {rs.map((r) => (
                      <div key={r.id} className="grid gap-0.5">
                        <ResourceLink r={r} />
                        <div className="flex items-center gap-2 text-xs text-muted-foreground">
                          {r.source_name}
                          {r.verified && <span className="inline-flex items-center gap-0.5 text-success"><ShieldCheck className="h-3 w-3" /> link checked</span>}
                        </div>
                        {r.snippet && <p className="line-clamp-2 text-xs text-muted-foreground">{r.snippet}</p>}
                      </div>
                    ))}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
