export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  username: string;
}

export interface EventRecord {
  id: string;
  title: string;
  start_time: string | null;
  end_time: string | null;
  location: string | null;
  source_type: string;
  source_text: string | null;
  image_object_key: string | null;
  image_url: string | null;
  notes: string | null;
  status: string;
  authority_level: "low" | "medium" | "high" | string;
  is_hard_ddl: boolean;
  estimated_minutes: number;
  actual_minutes: number | null;
  probe_log_alias: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface WeeklyDayBucket {
  date: string;
  weekday_label: string;
  is_today: boolean;
  total_estimated_minutes: number;
  events: EventRecord[];
}

export interface WeeklyPlanResponse {
  week_offset: number;
  week_start: string;
  week_end: string;
  total_events: number;
  total_estimated_minutes: number;
  days: WeeklyDayBucket[];
  unscheduled: EventRecord[];
}

export interface CalendarSubscribeInfo {
  ics_path: string;
  reminder_minutes_before: number;
  note: string;
}

export type RolloverAction = "postpone_tomorrow" | "complete" | "cancel";

export interface RolloverPayload {
  date: string;
  unfinished_count: number;
  events: EventRecord[];
}

export interface CommunicationDraft {
  audience: string;
  draft_text: string;
  safety_notice?: string;
}

export interface McpCallRecord {
  server: string;
  tool: string;
  transport: string;
  status: string;
  duration_ms: number;
  args?: Record<string, unknown>;
  result_count?: number;
}

export interface ReflectionRecord {
  id: string;
  event_id: string;
  summary: string;
  open_issues: string[];
  actual_minutes: number | null;
  category: string;
  audio_object_key: string | null;
  created_at: string;
}

export interface KnowledgeRecallItem {
  reflection_id: string;
  event_id: string;
  event_title: string;
  summary: string;
  open_issues: string[];
  actual_minutes: number | null;
  estimated_minutes: number | null;
  category: string;
  score: number;
  created_at: string;
}

export interface VoiceJobRecord {
  id: string;
  object_key: string;
  filename: string | null;
  content_type: string;
  mode: string;
  event_id: string | null;
  status: "queued" | "processing" | "completed" | "failed" | string;
  transcript: string | null;
  error_message: string | null;
  dispatch_mode?: string | null;
  created_at: string;
  updated_at: string;
}

export interface VoiceNoteMeta {
  jobId?: string;
  durationSeconds: number;
  audioUrl?: string;
  status: "processing" | "done" | "failed";
  transcript?: string;
  error?: string;
}

export interface WorkspaceEvidenceItem {
  source: "github" | "local_git" | "notion" | "local_file" | string;
  ref_id: string;
  title: string;
  summary: string;
  url: string | null;
  updated_at: string;
  linked?: boolean;
}

export interface WorkspaceEvidenceFeedResponse {
  items: WorkspaceEvidenceItem[];
  mcp_calls: McpCallRecord[];
  notes: string[];
}

export interface EventEvidenceLinkRecord {
  id: string;
  event_id: string;
  source: string;
  ref_id: string;
  title: string;
  summary: string;
  url: string | null;
  updated_at: string;
  created_at: string;
}

export interface BriefingCardPayload {
  event_id: string;
  event_title: string;
  start_time: string | null;
  location: string | null;
  authority_level: string;
  briefing_markdown: string;
  previous_reflections: KnowledgeRecallItem[];
  workspace_evidence: WorkspaceEvidenceItem[];
  ledger_changes: Array<{
    version: number;
    change_type: string;
    actor: string;
    source_text?: string | null;
    created_at?: string;
  }>;
  mcp_calls: McpCallRecord[];
  generated_at: string;
}

export interface DeviceProbePayload {
  gpu_summary: string;
  active_processes: string[];
  log_alias?: string | null;
  log_tail?: string;
  has_error?: boolean;
  error_summary?: string;
  registered_log_aliases?: string[];
  checked_at: string;
  mcp_calls?: McpCallRecord[];
}

export interface DeviceLaunchResponse {
  app: string;
  launched: boolean;
  message: string;
  mcp_call?: McpCallRecord | null;
}

export interface ServerPushNotification {
  event_type: "reminder" | "rollover" | "voice_transcribed" | "briefing" | string;
  title: string;
  body: string;
  payload?: Record<string, unknown>;
}

export type ApprovalDecision =
  | "replace"
  | "reschedule"
  | "parallel"
  | "approve_change"
  | "cascade_shift"
  | "mark_blocked"
  | "reject";

export interface ApprovalConflictItem {
  id: string;
  title: string;
  start_time: string | null;
  end_time: string | null;
  authority_level: string;
}

export interface ApprovalDownstreamItem {
  id: string;
  title: string;
  start_time: string | null;
  suggested_start_time?: string;
}

export interface ApprovalPayload {
  approval_type: "time_conflict" | "high_authority_guard" | "dag_cascade" | string;
  summary: string;
  conflicts?: ApprovalConflictItem[];
  blocked_downstream?: ApprovalDownstreamItem[];
  suggested_slot?: string;
}

export interface PendingApproval {
  thread_id: string;
  checkpoint_id: string;
  payload: ApprovalPayload;
  resolvedDecision?: ApprovalDecision;
}

export interface ValidationErrorRound {
  attempt: number;
  errors: string[];
  raw_preview?: string;
}

export interface StreamMetrics {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  context_watermark_ratio?: number;
  retry_count?: number;
  dedup_hit?: boolean;
  validation_errors?: string[];
  validation_error_history?: ValidationErrorRound[];
  executed_nodes: string[];
  node_timings_ms?: Record<string, number>;
  mcp_calls?: McpCallRecord[];
  trace_id?: string | null;
}

export interface LedgerVersionRecord {
  id: string;
  event_id: string;
  version: number;
  change_type: string;
  snapshot: Record<string, unknown>;
  diff: Record<string, { old: unknown; new: unknown }>;
  source_text: string | null;
  source_object_key: string | null;
  source_image_url: string | null;
  actor: string;
  created_at: string;
}

export interface LedgerHistoryResponse {
  event_id: string;
  current_version: number;
  versions: LedgerVersionRecord[];
}

export interface AgentTraceRecord {
  id: string;
  request_id: string;
  user_input_preview: string;
  content_hash: string | null;
  dedup_hit: boolean;
  executed_nodes: string[];
  node_timings_ms: Record<string, number>;
  mcp_calls: McpCallRecord[];
  retry_count: number;
  validation_error_history: ValidationErrorRound[];
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  context_watermark_ratio: number;
  final_action: string;
  event_id: string | null;
  duration_ms: number;
  created_at: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  imagePreviewUrl?: string;
  voiceNote?: VoiceNoteMeta | null;
  activeNode?: string | null;
  eventCreated?: EventRecord | null;
  weeklyPlan?: WeeklyPlanResponse | null;
  recalledKnowledge?: KnowledgeRecallItem[] | null;
  briefingCard?: BriefingCardPayload | null;
  deviceProbe?: DeviceProbePayload | null;
  rolloverCard?: RolloverPayload | null;
  communicationDraft?: CommunicationDraft | null;
  pendingApproval?: PendingApproval | null;
  metrics?: StreamMetrics | null;
  error?: string | null;
  isStreaming?: boolean;
}