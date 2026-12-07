"use client";
import { useEffect, useState } from "react";
import { Loader2, Send } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { ApiError, api, useApi } from "@/lib/api";
import type { Settings } from "@/lib/types";

const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong");

export default function SettingsPage() {
  const { data, mutate } = useApi<Settings>("/settings");
  const [form, setForm] = useState<Settings | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<"email" | "telegram" | null>(null);

  useEffect(() => { if (data && !form) setForm(data); }, [data, form]);
  if (!form) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setForm({ ...form, [k]: v });
  const dirty = JSON.stringify(form) !== JSON.stringify(data);

  async function save(): Promise<boolean> {
    setSaving(true);
    try {
      const body = {
        ...form,
        notify_email: form!.notify_email?.trim() || "",
        notify_telegram: form!.notify_telegram?.trim() || "",
      };
      const saved = await api<Settings>("/settings", { method: "PATCH", body });
      setForm(saved);
      await mutate(saved, { revalidate: false });
      toast.success("Settings saved");
      return true;
    } catch (e) {
      toast.error(errMsg(e));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function sendTest(channel: "email" | "telegram") {
    if (dirty && !(await save())) return;     // test what is saved, so save first
    setTesting(channel);
    try {
      await api("/notifications/test", { method: "POST", body: { channel } });
      toast.success(channel === "email" ? "Test email sent. Check your inbox." : "Test message sent. Check Telegram.");
    } catch (e) {
      toast.error(errMsg(e));
    } finally {
      setTesting(null);
    }
  }

  return (
    <div className="mx-auto grid max-w-3xl gap-6">
      <div>
        <h1 className="text-xl font-semibold">Settings</h1>
        <p className="text-sm text-muted-foreground">Where alerts go and how often things run. Time zone: Asia/Kolkata (IST).</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Notification channels</CardTitle>
          <CardDescription>An alert counts as delivered only when every channel you set up has received it.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6">
          <div className="grid gap-2">
            <Label htmlFor="email">Email address</Label>
            <div className="flex gap-2">
              <Input id="email" type="email" value={form.notify_email ?? ""} onChange={(e) => set("notify_email", e.target.value)} placeholder="you@example.com" />
              <Button variant="outline" disabled={!form.notify_email || testing !== null || saving} onClick={() => sendTest("email")}>
                {testing === "email" ? <Loader2 className="animate-spin" /> : <Send />} Send test
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">Sent through Resend. With the free sandbox sender this must be your Resend account email.</p>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="telegram">Telegram chat id</Label>
            <div className="flex gap-2">
              <Input id="telegram" inputMode="numeric" value={form.notify_telegram ?? ""} onChange={(e) => set("notify_telegram", e.target.value)} placeholder="e.g. 123456789" />
              <Button variant="outline" disabled={!form.notify_telegram || testing !== null || saving} onClick={() => sendTest("telegram")}>
                {testing === "telegram" ? <Loader2 className="animate-spin" /> : <Send />} Send test
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              Press Start in your bot, then run <code>docker compose run --rm api python -m app.cli telegram-chat --save</code> to
              find and save it. Needs <code>TELEGRAM_BOT_TOKEN</code> in the server&apos;s .env.
            </p>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Alerts &amp; schedule</CardTitle></CardHeader>
        <CardContent className="grid gap-5">
          <div className="flex items-start justify-between gap-4">
            <div className="grid gap-1">
              <Label htmlFor="digest">Digest mode</Label>
              <p className="text-xs text-muted-foreground">On: new notices from one run are grouped into one message. Off: one message per notice.</p>
            </div>
            <Switch id="digest" checked={form.digest_mode} onCheckedChange={(v) => set("digest_mode", v)} />
          </div>
          <div className="flex items-start justify-between gap-4">
            <div className="grid gap-1">
              <Label htmlFor="other">Also alert on results, admit cards and other updates</Label>
              <p className="text-xs text-muted-foreground">They arrive as a separate digest. Off by default: only recruitment notices alert.</p>
            </div>
            <Switch id="other" checked={form.notify_other_types} onCheckedChange={(v) => set("notify_other_types", v)} />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="hour">Daily check hour (IST)</Label>
            <Select id="hour" className="w-40" value={form.check_hour} onChange={(e) => set("check_hour", Number(e.target.value))}>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}
            </Select>
            <p className="text-xs text-muted-foreground">The hourly job runs the check at the first run at or after this hour, once per day.</p>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Study plan defaults</CardTitle>
          <CardDescription>Used when you press “I applied” on a notice. Each plan can be changed later.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-5 sm:grid-cols-2">
          <div className="grid gap-2">
            <Label htmlFor="hours">Study hours per day</Label>
            <Input id="hours" type="number" min={0.5} max={16} step={0.5} value={form.default_daily_hours}
              onChange={(e) => set("default_daily_hours", Number(e.target.value))} />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="lang">Study language (videos, notes)</Label>
            <Input id="lang" value={form.default_language} onChange={(e) => set("default_language", e.target.value)} />
          </div>
          <div className="flex items-start justify-between gap-4 sm:col-span-2">
            <div className="grid gap-1">
              <Label htmlFor="reminders">Daily reminder of today&apos;s study tasks</Label>
              <p className="text-xs text-muted-foreground">Sent once a day (at the check hour) to your email / Telegram with the tasks planned for today.</p>
            </div>
            <Switch id="reminders" checked={form.daily_reminders} onCheckedChange={(v) => set("daily_reminders", v)} />
          </div>
        </CardContent>
      </Card>

      <div className="flex justify-end gap-2">
        <Button variant="outline" disabled={!dirty || saving} onClick={() => data && setForm(data)}>Reset</Button>
        <Button disabled={!dirty || saving} onClick={() => save()}>{saving && <Loader2 className="animate-spin" />} Save changes</Button>
      </div>
    </div>
  );
}
