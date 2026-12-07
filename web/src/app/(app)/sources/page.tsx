"use client";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Download, MoreHorizontal, Pause, Pencil, Play, Plus, Send, Trash2, Upload, Zap } from "lucide-react";
import { toast } from "sonner";
import { SourceStatusBadge, SourceTypeBadge } from "@/components/badges";
import { Pagination } from "@/components/pagination";
import { BulkImportDialog, DeleteSourceDialog, SourceFormDialog, TestNowDialog } from "@/components/source-dialogs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError, api, downloadFile, useApi } from "@/lib/api";
import type { Page, Source } from "@/lib/types";
import { useDebounced } from "@/lib/use-debounced";
import { formatDateTime, hostOf, timeAgo } from "@/lib/utils";

const PAGE_SIZE = 25;
const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong");

function SourcesView() {
  const sp = useSearchParams();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [active, setActive] = useState("");
  const [failing, setFailing] = useState(sp.get("failing") === "true");
  const [sort, setSort] = useState("created_at");
  const [order, setOrder] = useState("desc");
  const [page, setPage] = useState(1);
  const dq = useDebounced(q);

  const [editing, setEditing] = useState<Source | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [testing, setTesting] = useState<Source | null>(null);
  const [deleting, setDeleting] = useState<Source | null>(null);

  const { data, error, isLoading, mutate } = useApi<Page<Source>>("/sources", {
    q: dq, type, last_status: status, active, failing: failing || undefined, sort, order, page, page_size: PAGE_SIZE,
  });

  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1); };

  async function togglePause(s: Source) {
    try {
      await api(`/sources/${s.id}/${s.active ? "pause" : "resume"}`, { method: "POST" });
      toast.success(s.active ? "Source paused" : "Source resumed");
      mutate();
    } catch (e) { toast.error(errMsg(e)); }
  }

  async function resend(s: Source) {
    const t = toast.loading("Sending current openings…");
    try {
      const r = await api<{ sent: boolean; shown: number; more: number }>(`/sources/${s.id}/resend-current`, { method: "POST" });
      if (r.sent) toast.success(`Sent ${r.shown} current opening${r.shown === 1 ? "" : "s"}${r.more ? ` (+${r.more} more)` : ""}`, { id: t });
      else toast.info("No current openings are saved for this source yet.", { id: t });
    } catch (e) { toast.error(errMsg(e), { id: t }); }
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Sources</h1>
          <p className="text-sm text-muted-foreground">Pages and PDFs checked every day for new notices.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={() => downloadFile("/sources/export.csv", "sources.csv").catch((e) => toast.error(errMsg(e)))}>
            <Download /> Export CSV
          </Button>
          <Button variant="outline" onClick={() => setBulkOpen(true)}><Upload /> Bulk import</Button>
          <Button onClick={() => { setEditing(null); setFormOpen(true); }}><Plus /> Add source</Button>
        </div>
      </div>

      <Card>
        <CardContent className="p-4">
          <div className="flex flex-wrap items-end gap-3">
            <Input className="w-64" placeholder="Search label or URL…" value={q} onChange={(e) => reset(setQ)(e.target.value)} />
            <Select value={type} onChange={(e) => reset(setType)(e.target.value)}>
              <option value="">All types</option><option value="webpage">Webpage</option>
              <option value="pdf">PDF</option><option value="youtube">YouTube</option>
            </Select>
            <Select value={status} onChange={(e) => reset(setStatus)(e.target.value)}>
              <option value="">Any status</option><option value="ok">OK</option>
              <option value="unchanged">Unchanged</option><option value="failed">Failed</option>
            </Select>
            <Select value={active} onChange={(e) => reset(setActive)(e.target.value)}>
              <option value="">Active + paused</option><option value="true">Active only</option><option value="false">Paused only</option>
            </Select>
            <Select value={sort} onChange={(e) => reset(setSort)(e.target.value)}>
              <option value="created_at">Sort: added</option><option value="label">Sort: label</option>
              <option value="last_checked_at">Sort: last checked</option><option value="consecutive_failures">Sort: failures</option>
              <option value="type">Sort: type</option>
            </Select>
            <Select value={order} onChange={(e) => reset(setOrder)(e.target.value)}>
              <option value="desc">Descending</option><option value="asc">Ascending</option>
            </Select>
            <div className="flex items-center gap-2 pb-1.5">
              <Switch id="failing" checked={failing} onCheckedChange={(v) => reset(setFailing)(v)} />
              <Label htmlFor="failing">Failing only</Label>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-2 sm:p-4">
          {error && <p className="p-3 text-sm text-destructive">{error.message}</p>}
          {isLoading && !data && <p className="p-6 text-center text-sm text-muted-foreground">Loading…</p>}
          {data && data.items.length === 0 && (
            <p className="p-8 text-center text-sm text-muted-foreground">
              No sources found. Use <strong>Add source</strong> or <strong>Bulk import</strong>.
            </p>
          )}
          {data && data.items.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Source</TableHead><TableHead>Type</TableHead><TableHead>Keywords</TableHead>
                  <TableHead>Status</TableHead><TableHead>Last checked</TableHead><TableHead className="w-10" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((s) => (
                  <TableRow key={s.id}>
                    <TableCell className="min-w-[16rem] max-w-md">
                      <div className="font-medium">{s.label}</div>
                      <a href={s.url} target="_blank" rel="noopener noreferrer"
                         className="break-all text-xs text-muted-foreground hover:underline" title={s.url}>{hostOf(s.url)}{new URL(s.url).pathname !== "/" ? new URL(s.url).pathname : ""}</a>
                      {!s.baseline_done && <div className="mt-1"><Badge variant="outline">waiting for first check</Badge></div>}
                    </TableCell>
                    <TableCell><SourceTypeBadge type={s.type} /></TableCell>
                    <TableCell className="max-w-[12rem]">
                      <div className="flex flex-wrap gap-1">
                        {s.keywords.length === 0 ? <span className="text-xs text-muted-foreground">all notices</span>
                          : s.keywords.map((k) => <Badge key={k} variant="secondary">{k}</Badge>)}
                      </div>
                    </TableCell>
                    <TableCell className="max-w-xs">
                      <SourceStatusBadge source={s} />
                      {s.last_error && s.last_status === "failed" && (
                        <p className="mt-1 line-clamp-2 break-words text-xs text-muted-foreground" title={s.last_error}>{s.last_error}</p>
                      )}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-xs text-muted-foreground" title={formatDateTime(s.last_checked_at)}>
                      {timeAgo(s.last_checked_at)}
                    </TableCell>
                    <TableCell>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="icon" aria-label="Actions"><MoreHorizontal /></Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onSelect={() => setTesting(s)}><Zap /> Test now (dry run)</DropdownMenuItem>
                          <DropdownMenuItem onSelect={() => resend(s)}><Send /> Re-send current openings</DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem onSelect={() => { setEditing(s); setFormOpen(true); }}><Pencil /> Edit</DropdownMenuItem>
                          <DropdownMenuItem onSelect={() => togglePause(s)}>
                            {s.active ? <><Pause /> Pause</> : <><Play /> Resume</>}
                          </DropdownMenuItem>
                          <DropdownMenuItem className="text-destructive focus:text-destructive" onSelect={() => setDeleting(s)}>
                            <Trash2 /> Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
        </CardContent>
      </Card>

      <SourceFormDialog open={formOpen} onOpenChange={setFormOpen} source={editing} onSaved={() => mutate()} />
      <BulkImportDialog open={bulkOpen} onOpenChange={setBulkOpen} onDone={() => mutate()} />
      <TestNowDialog source={testing} onClose={() => setTesting(null)} />
      <DeleteSourceDialog source={deleting} onClose={() => setDeleting(null)} onDeleted={() => mutate()} />
    </div>
  );
}

export default function SourcesPage() {
  return <Suspense fallback={null}><SourcesView /></Suspense>;
}
