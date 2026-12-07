export type SourceType = "webpage" | "pdf" | "youtube";
export type SourceStatus = "ok" | "failed" | "unchanged";
export type NoticeType = "recruitment" | "result" | "admit_card" | "exam_date_change" | "other";

export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface Source {
  id: number; url: string; label: string; type: SourceType; keywords: string[]; active: boolean;
  last_checked_at: string | null; last_status: SourceStatus | null; last_error: string | null;
  consecutive_failures: number; baseline_done: boolean; created_at: string; failing: boolean;
}

export interface Notice {
  id: number; source_id: number | null; source_label: string | null; source_url: string | null;
  notice_type: NoticeType; organization: string | null; region: string | null; designation: string | null;
  vacancies: number | null; application_open_date: string | null; last_date: string | null;
  exam_date: string | null; application_link: string | null; notice_link: string | null;
  notification_pdf_url: string | null; created_at: string; notified_at: string | null; baseline_skipped: boolean;
}

export interface FacetValue { value: string; count: number }
export interface Facets { regions: FacetValue[]; organizations: FacetValue[] }

export interface RunDetails {
  ok?: number; unchanged?: number; skipped?: number;
  failed?: { source_id: number | null; url: string; error: string | null }[];
  new_notice_ids?: number[]; exam_date_updates?: number[];
  persist_errors?: { source_id: number | null; error: string }[]; fatal?: string | null;
}
export interface RunLog {
  id: number; started_at: string; finished_at: string | null; sources_checked: number;
  new_notices: number; failures: number; details: RunDetails | null;
}

export interface Stats {
  sources: { total: number; active: number; paused: number; failing: number };
  notices: { total: number; open: number; closing_7d: number; new_7d: number };
  last_run: RunLog | null; check_hour: number; timezone: string; today: string;
}

export interface Settings {
  notify_email: string | null; notify_telegram: string | null; digest_mode: boolean;
  notify_other_types: boolean; check_hour: number; daily_reminders: boolean;
  default_daily_hours: number; default_language: string;
}

export interface ExtractedNotice {
  notice_type: NoticeType; organization: string | null; region: string | null; designation: string | null;
  vacancies: number | null; application_open_date: string | null; last_date: string | null;
  exam_date: string | null; application_link: string | null; notice_link: string | null;
  notification_pdf_url: string | null;
}
export interface CheckResult {
  source_id: number | null; url: string; type: SourceType; status: SourceStatus | null;
  skipped_reason: string | null; error: string | null; method: string | null; text_chars: number;
  llm_called: boolean; filtered_out: number; warnings: string[]; notices: ExtractedNotice[]; elapsed_seconds: number;
}

export interface BulkResult {
  added: number; skipped: number; invalid: number; added_urls: string[]; skipped_urls: string[];
  invalid_rows: { line: number; value: string; reason: string }[];
}

// ---- Stage 7: applications & study plans
export type ApplicationStatus = "queued" | "researching" | "ready" | "failed";
export type TaskType = "learn" | "revise" | "mock_test";
export type ResourceType = "video" | "pdf" | "article";

export interface NoticeBrief {
  id: number; organization: string | null; designation: string | null; region: string | null;
  last_date: string | null; exam_date: string | null; application_link: string | null;
  notice_link: string | null; notification_pdf_url: string | null;
}

export interface PlanItem {
  id: number; application_id: number; plan_date: string; topic: string; task_type: TaskType;
  description: string; hours: number | null; resource_ids: number[]; done: boolean;
}

export interface Application {
  id: number; notice: NoticeBrief; applied_on: string; exam_date: string | null; exam_date_is_estimated: boolean;
  days_left: number | null; daily_hours: number; language: string; status: ApplicationStatus; error: string | null;
  exam_name: string | null; plan_generated_at: string | null; created_at: string;
  progress: { total: number; done: number; overdue: number }; today: PlanItem[];
}

export interface StudyResource {
  id: number; topic: string; type: ResourceType; title: string; url: string;
  source_name: string | null; snippet: string | null; verified: boolean;
}

export interface SyllabusTopic { subject: string; name: string; weight: number; subtopics: string[] }

export interface ApplicationDetail extends Application {
  syllabus: { exam_pattern: string | null; basis: string | null; topics: SyllabusTopic[]; sources: string[] } | null;
  resources: StudyResource[]; plan: PlanItem[]; jobs_pending: number;
}

export interface TodayItem extends PlanItem {
  exam_name: string | null; organization: string | null; designation: string | null;
}
