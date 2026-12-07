"use client";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { NoticeTable } from "@/components/notice-table";
import { Pagination } from "@/components/pagination";
import { useApi } from "@/lib/api";
import type { Facets, Notice, Page, Source } from "@/lib/types";
import { useDebounced } from "@/lib/use-debounced";

const PAGE_SIZE = 25;

function NoticesView() {
  const sp = useSearchParams();
  const [q, setQ] = useState("");
  const [region, setRegion] = useState("");
  const [organization, setOrganization] = useState("");
  const [type, setType] = useState("recruitment");
  const [sourceId, setSourceId] = useState(sp.get("source_id") ?? "");
  const [closing, setClosing] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [sort, setSort] = useState("created_at");
  const [order, setOrder] = useState("desc");
  const [page, setPage] = useState(1);
  const dq = useDebounced(q);

  const facets = useApi<Facets>("/notices/facets");
  const sources = useApi<Page<Source>>("/sources", { page_size: 200, sort: "label", order: "asc" });
  const { data, error, isLoading } = useApi<Page<Notice>>("/notices", {
    q: dq, region, organization, type, source_id: sourceId, closing_within_days: closing,
    open_only: openOnly || undefined, sort, order, page, page_size: PAGE_SIZE,
  });

  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1); };

  return (
    <div className="grid gap-4">
      <div>
        <h1 className="text-xl font-semibold">Notices</h1>
        <p className="text-sm text-muted-foreground">Everything found so far. Only recruitment notices trigger alerts by default.</p>
      </div>

      <Card>
        <CardContent className="p-4">
          <div className="flex flex-wrap items-end gap-3">
            <Input className="w-64" placeholder="Search organisation, post, region…" value={q} onChange={(e) => reset(setQ)(e.target.value)} />
            <Select value={region} onChange={(e) => reset(setRegion)(e.target.value)} className="w-52">
              <option value="">All regions</option>
              {facets.data?.regions.map((r) => <option key={r.value} value={r.value}>{r.value} ({r.count})</option>)}
            </Select>
            <Select value={organization} onChange={(e) => reset(setOrganization)(e.target.value)} className="w-52">
              <option value="">All organizations</option>
              {facets.data?.organizations.map((o) => <option key={o.value} value={o.value}>{o.value} ({o.count})</option>)}
            </Select>
            <Select value={sourceId} onChange={(e) => reset(setSourceId)(e.target.value)} className="w-48">
              <option value="">All sources</option>
              {sources.data?.items.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </Select>
            <Select value={type} onChange={(e) => reset(setType)(e.target.value)}>
              <option value="">All types</option><option value="recruitment">Recruitment</option>
              <option value="result">Result</option><option value="admit_card">Admit card</option>
              <option value="exam_date_change">Exam date change</option><option value="other">Other</option>
            </Select>
            <Select value={closing} onChange={(e) => reset(setClosing)(e.target.value)}>
              <option value="">Any deadline</option><option value="3">Closing in 3 days</option>
              <option value="7">Closing in 7 days</option><option value="14">Closing in 14 days</option>
              <option value="30">Closing in 30 days</option>
            </Select>
            <Select value={sort} onChange={(e) => reset(setSort)(e.target.value)}>
              <option value="created_at">Sort: first seen</option><option value="last_date">Sort: last date</option>
              <option value="application_open_date">Sort: opens</option><option value="organization">Sort: organization</option>
            </Select>
            <Select value={order} onChange={(e) => reset(setOrder)(e.target.value)}>
              <option value="desc">Descending</option><option value="asc">Ascending</option>
            </Select>
            <div className="flex items-center gap-2 pb-1.5">
              <Switch id="open-only" checked={openOnly} onCheckedChange={(v) => reset(setOpenOnly)(v)} />
              <Label htmlFor="open-only">Not closed yet</Label>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-2 sm:p-4">
          {error && <p className="p-3 text-sm text-destructive">{error.message}</p>}
          {isLoading && !data && <p className="p-6 text-center text-sm text-muted-foreground">Loading…</p>}
          {data && <NoticeTable items={data.items} detailed />}
          {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
        </CardContent>
      </Card>
    </div>
  );
}

export default function NoticesPage() {
  return <Suspense fallback={null}><NoticesView /></Suspense>;
}
