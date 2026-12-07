"use client";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, api } from "@/lib/api";
import type { BulkResult, CheckResult, Source } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const msg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong");

/* ------------------------------------------------------------------ add / edit */

export function SourceFormDialog({ open, onOpenChange, source, onSaved }: {
  open: boolean; onOpenChange: (o: boolean) => void; source: Source | null; onSaved: () => void;
}) {
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const [keywords, setKeywords] = useState("");
  const [active, setActive] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setUrl(source?.url ?? "");
    setLabel(source?.label ?? "");
    setKeywords(source?.keywords.join(", ") ?? "");
    setActive(source?.active ?? true);
    setError(null);
  }, [open, source]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const kw = keywords.split(",").map((k) => k.trim()).filter(Boolean);
    try {
      if (source) {
        await api(`/sources/${source.id}`, { method: "PATCH", body: { url, label, keywords: kw, active } });
        toast.success("Source updated");
      } else {
        await api("/sources", { method: "POST", body: { url, label: label || undefined, keywords: kw } });
        toast.success("Source added");
      }
      onSaved();
      onOpenChange(false);
    } catch (err) {
      setError(msg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>{source ? "Edit source" : "Add source"}</DialogTitle>
            <DialogDescription>
              Use the page that lists the notices (not the site homepage). Type is detected from the URL.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="src-url">URL</Label>
            <Input id="src-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.gov.in/recruitment" required />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="src-label">Label (optional)</Label>
            <Input id="src-label" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Defaults to the domain" />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="src-kw">Keywords (optional, comma separated)</Label>
            <Input id="src-kw" value={keywords} onChange={(e) => setKeywords(e.target.value)} placeholder="clerk, assistant" />
            <p className="text-xs text-muted-foreground">
              Only notices whose organisation, post, region or excerpt contains one of these are kept. Leave empty to keep all.
            </p>
          </div>
          {source && (
            <div className="flex items-center gap-2">
              <Switch id="src-active" checked={active} onCheckedChange={setActive} />
              <Label htmlFor="src-active">Active (checked every day)</Label>
            </div>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />} Save</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ bulk import */

export function BulkImportDialog({ open, onOpenChange, onDone }: {
  open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void;
}) {
  const [text, setText] = useState("");
  const [sendInitial, setSendInitial] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BulkResult | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) { setText(""); setSendInitial(true); setError(null); setResult(null); }
  }, [open]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const file = fileRef.current?.files?.[0];
      let r: BulkResult;
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("send_initial", String(sendInitial));
        r = await api<BulkResult>("/sources/bulk/upload", { method: "POST", formData: fd });
      } else {
        if (!text.trim()) { setError("Paste some URLs or choose a CSV file."); setBusy(false); return; }
        r = await api<BulkResult>("/sources/bulk", { method: "POST", body: { text, send_initial: sendInitial } });
      }
      setResult(r);
      onDone();
    } catch (err) {
      setError(msg(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Bulk import</DialogTitle>
            <DialogDescription>
              One URL per line, optionally <code>url, label, keyword1;keyword2</code>. Duplicates are skipped.
            </DialogDescription>
          </DialogHeader>

          {result ? (
            <div className="grid gap-3">
              <div className="flex gap-2">
                <Badge variant="success">{result.added} added</Badge>
                <Badge variant="secondary">{result.skipped} skipped (duplicates)</Badge>
                <Badge variant={result.invalid ? "destructive" : "secondary"}>{result.invalid} invalid</Badge>
              </div>
              {result.invalid_rows.length > 0 && (
                <ul className="max-h-40 overflow-auto rounded-md border p-2 text-xs">
                  {result.invalid_rows.map((r) => (
                    <li key={r.line}><span className="text-muted-foreground">line {r.line}:</span> {r.value} <span className="text-destructive">({r.reason})</span></li>
                  ))}
                </ul>
              )}
              <DialogFooter><Button type="button" onClick={() => onOpenChange(false)}>Done</Button></DialogFooter>
            </div>
          ) : (
            <>
              <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={8}
                placeholder={"https://example.gov.in/recruitment\nhttps://another.gov.in/jobs, Another Dept, clerk;assistant"} />
              <div className="grid gap-2">
                <Label htmlFor="bulk-file">…or upload a CSV (header row: url,label,keywords)</Label>
                <Input id="bulk-file" type="file" accept=".csv,text/csv,text/plain" ref={fileRef} />
              </div>
              <div className="flex items-start gap-3 rounded-md border p-3">
                <Switch id="bulk-initial" checked={sendInitial} onCheckedChange={setSendInitial} />
                <div className="grid gap-1">
                  <Label htmlFor="bulk-initial">Send a digest of currently open notices</Label>
                  <p className="text-xs text-muted-foreground">
                    On: after each source&apos;s first check you get one digest of its open notices.
                    Off: the first check is silent and only notices that appear later alert you.
                  </p>
                </div>
              </div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
                <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />} Import</Button>
              </DialogFooter>
            </>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ test now (dry run) */

export function TestNowDialog({ source, onClose }: { source: Source | null; onClose: () => void }) {
  const [result, setResult] = useState<CheckResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!source) return;
    let cancelled = false;
    setResult(null);
    setError(null);
    api<CheckResult>(`/sources/${source.id}/test-now`, { method: "POST" })
      .then((r) => { if (!cancelled) setResult(r); })
      .catch((e) => { if (!cancelled) setError(msg(e)); });
    return () => { cancelled = true; };
  }, [source]);

  return (
    <Dialog open={!!source} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Test now: {source?.label}</DialogTitle>
          <DialogDescription>Dry run: fetches the page and extracts notices. Nothing is saved and nothing is sent.</DialogDescription>
        </DialogHeader>

        {!result && !error && (
          <p className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Fetching and extracting… this can take up to a minute.
          </p>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}

        {result && (
          <div className="grid gap-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              {result.status === "failed" ? (
                <Badge variant="destructive"><AlertTriangle className="mr-1 h-3 w-3" />Failed</Badge>
              ) : result.status === null ? (
                <Badge variant="secondary">Skipped</Badge>
              ) : (
                <Badge variant="success"><CheckCircle2 className="mr-1 h-3 w-3" />{result.status}</Badge>
              )}
              <span className="text-muted-foreground">
                {result.method ?? "-"} · {result.text_chars.toLocaleString()} chars · {result.elapsed_seconds}s
                {result.filtered_out > 0 && ` · ${result.filtered_out} dropped by keywords`}
              </span>
            </div>
            {(result.error || result.skipped_reason) && (
              <p className="rounded-md border border-destructive/30 bg-destructive/10 p-2 text-destructive">
                {result.error ?? result.skipped_reason}
              </p>
            )}
            {result.warnings.map((w, i) => (
              <p key={i} className="text-xs text-warning">⚠ {w}</p>
            ))}
            {result.status === "ok" && result.notices.length === 0 && (
              <p className="text-muted-foreground">No notices found on this page.</p>
            )}
            <div className="grid max-h-[50vh] gap-2 overflow-auto">
              {result.notices.map((n, i) => (
                <div key={i} className="rounded-md border p-3">
                  <div className="font-medium">{n.designation ?? "Post not mentioned"}</div>
                  <div className="text-muted-foreground">{n.organization ?? "Organization not mentioned"} · {n.region ?? "Region not mentioned"}</div>
                  <div className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs sm:grid-cols-4">
                    <span>Type: {n.notice_type}</span>
                    <span>Vacancies: {n.vacancies ?? "—"}</span>
                    <span>Opens: {formatDate(n.application_open_date)}</span>
                    <span>Last date: {formatDate(n.last_date)}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
        <DialogFooter><Button variant="outline" onClick={onClose}>Close</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ delete confirm */

export function DeleteSourceDialog({ source, onClose, onDeleted }: {
  source: Source | null; onClose: () => void; onDeleted: () => void;
}) {
  const [busy, setBusy] = useState(false);
  async function confirm() {
    if (!source) return;
    setBusy(true);
    try {
      await api(`/sources/${source.id}`, { method: "DELETE" });
      toast.success("Source deleted");
      onDeleted();
      onClose();
    } catch (e) {
      toast.error(msg(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog open={!!source} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete this source?</DialogTitle>
          <DialogDescription>
            <strong>{source?.label}</strong> will stop being checked. Notices already found from it are kept.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant="destructive" onClick={confirm} disabled={busy}>
            {busy && <Loader2 className="animate-spin" />} Delete
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
