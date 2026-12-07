"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { GraduationCap, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api, useApi } from "@/lib/api";
import type { Application, Notice, Settings } from "@/lib/types";
import { todayIST } from "@/lib/utils";

/** "I applied" -> creates an application; research + study plan are generated in the background. */
export function ApplyDialog({ notice, open, onOpenChange, onApplied }: {
  notice: Notice | null; open: boolean; onOpenChange: (v: boolean) => void; onApplied?: (a: Application) => void;
}) {
  const router = useRouter();
  const settings = useApi<Settings>(open ? "/settings" : null);
  const [hours, setHours] = useState<string>("");
  const [language, setLanguage] = useState<string>("");
  const [examDate, setExamDate] = useState<string>("");
  const [busy, setBusy] = useState(false);

  if (!notice) return null;
  const knownExam = notice.exam_date && notice.exam_date > todayIST() ? notice.exam_date : null;

  async function submit() {
    setBusy(true);
    try {
      const a = await api<Application>("/applications", {
        method: "POST",
        body: {
          notice_id: notice!.id,
          daily_hours: hours ? Number(hours) : undefined,
          language: language.trim() || undefined,
          exam_date: examDate || undefined,
        },
      });
      toast.success("Saved. Researching the syllabus and building your plan…");
      onApplied?.(a);
      onOpenChange(false);
      router.push(`/applications/${a.id}`);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>I applied</DialogTitle>
          <DialogDescription>
            {notice.organization ?? "This notice"} – {notice.designation ?? "post"}. We will research the syllabus,
            find free study material and build a day-by-day plan up to the exam.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="ap-hours">Study hours per day</Label>
              <Input id="ap-hours" type="number" min={0.5} max={16} step={0.5}
                placeholder={settings.data ? String(settings.data.default_daily_hours) : "2"}
                value={hours} onChange={(e) => setHours(e.target.value)} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="ap-lang">Language</Label>
              <Input id="ap-lang" placeholder={settings.data?.default_language ?? "English"}
                value={language} onChange={(e) => setLanguage(e.target.value)} />
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="ap-exam">Exam date (optional)</Label>
            <Input id="ap-exam" type="date" min={todayIST()} value={examDate} onChange={(e) => setExamDate(e.target.value)} />
            <p className="text-xs text-muted-foreground">
              {knownExam ? `The notice says ${knownExam}. Leave empty to use it.`
                : "Leave empty and we estimate it (about 60 days after the last date). The plan re-adjusts automatically when the official date appears."}
            </p>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={submit} disabled={busy}>
            {busy ? <Loader2 className="animate-spin" /> : <GraduationCap />} Build my study plan
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
