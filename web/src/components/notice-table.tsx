"use client";
import Link from "next/link";
import { useState } from "react";
import { CheckCircle2, ExternalLink, GraduationCap } from "lucide-react";
import { ApplyDialog } from "@/components/apply-dialog";
import { DueBadge, NoticeTypeBadge } from "@/components/badges";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Notice } from "@/lib/types";
import { formatDate, hostOf } from "@/lib/utils";

function LinkItem({ href, label }: { href: string | null; label: string }) {
  if (!href) return null;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer"
       className="inline-flex items-center gap-1 text-primary hover:underline">
      {label} <ExternalLink className="h-3 w-3" />
    </a>
  );
}

export function NoticeTable({ items, detailed = false }: { items: Notice[]; detailed?: boolean }) {
  const ids = items.map((n) => n.id).join(",");
  const applied = useApi<Record<string, number>>(items.length ? "/applications/by-notice" : null, { ids });
  const [applying, setApplying] = useState<Notice | null>(null);
  if (items.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">No notices match these filters.</p>;
  }
  return (
    <>
    <ApplyDialog notice={applying} open={!!applying} onOpenChange={(v) => { if (!v) setApplying(null); }}
      onApplied={() => applied.mutate()} />
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Notice</TableHead>
          <TableHead>Region</TableHead>
          <TableHead>Vacancies</TableHead>
          <TableHead>Opens</TableHead>
          <TableHead>Last date</TableHead>
          {detailed && <TableHead>Exam</TableHead>}
          <TableHead>Links</TableHead>
          {detailed && <TableHead>Source</TableHead>}
          <TableHead className="text-right">Study</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((n) => (
          <TableRow key={n.id}>
            <TableCell className="min-w-[14rem] max-w-xs">
              <div className="font-medium">{n.organization ?? "Not mentioned"}</div>
              <div className="text-muted-foreground">{n.designation ?? "Post not mentioned"}</div>
              <div className="mt-1"><NoticeTypeBadge type={n.notice_type} /></div>
            </TableCell>
            <TableCell className="min-w-[8rem]">{n.region ?? <span className="text-muted-foreground">Not mentioned</span>}</TableCell>
            <TableCell>{n.vacancies ?? <span className="text-muted-foreground">—</span>}</TableCell>
            <TableCell className="whitespace-nowrap">{formatDate(n.application_open_date)}</TableCell>
            <TableCell className="whitespace-nowrap">
              <div>{formatDate(n.last_date)}</div>
              <div className="mt-1"><DueBadge date={n.last_date} /></div>
            </TableCell>
            {detailed && <TableCell className="whitespace-nowrap">{formatDate(n.exam_date)}</TableCell>}
            <TableCell>
              <div className="flex flex-col gap-1">
                <LinkItem href={n.application_link} label="Apply" />
                <LinkItem href={n.notice_link} label="Notice" />
                <LinkItem href={n.notification_pdf_url} label="PDF" />
              </div>
            </TableCell>
            {detailed && (
              <TableCell className="text-xs text-muted-foreground">
                {n.source_label ?? (n.source_url ? hostOf(n.source_url) : "deleted source")}
              </TableCell>
            )}
            <TableCell className="text-right">
              {applied.data?.[String(n.id)] ? (
                <Link href={`/applications/${applied.data[String(n.id)]}`}
                      className="inline-flex items-center gap-1 text-sm text-success hover:underline">
                  <CheckCircle2 className="h-4 w-4" /> Plan
                </Link>
              ) : n.notice_type === "recruitment" ? (
                <Button size="sm" variant="outline" onClick={() => setApplying(n)}>
                  <GraduationCap /> I applied
                </Button>
              ) : null}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
    </>
  );
}
