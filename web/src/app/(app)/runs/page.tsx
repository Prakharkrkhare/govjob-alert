"use client";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Pagination } from "@/components/pagination";
import { useApi } from "@/lib/api";
import type { Page, RunLog } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";

const PAGE_SIZE = 20;

function duration(r: RunLog): string {
  if (!r.finished_at) return "—";
  const s = Math.round((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

export default function RunsPage() {
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<RunLog | null>(null);
  const { data, error, isLoading } = useApi<Page<RunLog>>("/runs", { page, page_size: PAGE_SIZE });
  const d = open?.details;

  return (
    <div className="grid gap-4">
      <div>
        <h1 className="text-xl font-semibold">Run logs</h1>
        <p className="text-sm text-muted-foreground">One row per daily check.</p>
      </div>
      <Card>
        <CardContent className="p-2 sm:p-4">
          {error && <p className="p-3 text-sm text-destructive">{error.message}</p>}
          {isLoading && !data && <p className="p-6 text-center text-sm text-muted-foreground">Loading…</p>}
          {data && data.items.length === 0 && <p className="p-8 text-center text-sm text-muted-foreground">No runs yet.</p>}
          {data && data.items.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run</TableHead><TableHead>Started</TableHead><TableHead>Duration</TableHead>
                  <TableHead>Checked</TableHead><TableHead>New notices</TableHead><TableHead>Failures</TableHead><TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="font-medium">#{r.id}</TableCell>
                    <TableCell className="whitespace-nowrap">{formatDateTime(r.started_at)}</TableCell>
                    <TableCell>{duration(r)} {!r.finished_at && <Badge variant="warning">incomplete</Badge>}</TableCell>
                    <TableCell>{r.sources_checked}</TableCell>
                    <TableCell>{r.new_notices}</TableCell>
                    <TableCell><Badge variant={r.failures ? "destructive" : "secondary"}>{r.failures}</Badge></TableCell>
                    <TableCell><Button variant="ghost" size="sm" onClick={() => setOpen(r)}>Details</Button></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
        </CardContent>
      </Card>

      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Run #{open?.id}</DialogTitle>
            <DialogDescription>{open ? formatDateTime(open.started_at) : ""}</DialogDescription>
          </DialogHeader>
          {d && (
            <div className="grid gap-3 text-sm">
              <div className="flex flex-wrap gap-2">
                <Badge variant="success">{d.ok ?? 0} ok</Badge>
                <Badge variant="secondary">{d.unchanged ?? 0} unchanged</Badge>
                <Badge variant="secondary">{d.skipped ?? 0} skipped</Badge>
                <Badge variant={d.failed?.length ? "destructive" : "secondary"}>{d.failed?.length ?? 0} failed</Badge>
                <Badge variant="secondary">{d.new_notice_ids?.length ?? 0} new notices</Badge>
                {!!d.exam_date_updates?.length && <Badge variant="secondary">{d.exam_date_updates.length} exam-date updates</Badge>}
              </div>
              {d.fatal && <p className="rounded-md border border-destructive/30 bg-destructive/10 p-2 text-destructive">Run stopped: {d.fatal}</p>}
              {!!d.failed?.length && (
                <div>
                  <div className="mb-1 font-medium">Failed sources</div>
                  <ul className="grid max-h-64 gap-2 overflow-auto">
                    {d.failed.map((f, i) => (
                      <li key={i} className="rounded-md border p-2">
                        <div className="break-all text-xs text-muted-foreground">{f.url}</div>
                        <div className="text-destructive">{f.error ?? "Unknown error"}</div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {!!d.persist_errors?.length && (
                <div>
                  <div className="mb-1 font-medium">Save errors</div>
                  <ul className="text-xs text-destructive">{d.persist_errors.map((p, i) => <li key={i}>source {p.source_id}: {p.error}</li>)}</ul>
                </div>
              )}
            </div>
          )}
          {!d && open && <p className="text-sm text-muted-foreground">No details were recorded for this run.</p>}
          <DialogFooter><Button variant="outline" onClick={() => setOpen(null)}>Close</Button></DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
