import { apiFetch } from "./client";
import type {
  AgentTraceRecord,
  ApplyPlanAResponse,
  ApprovalDecision,
  BriefingCardPayload,
  CalendarSubscribeInfo,
  CapacityDeferCandidate,
  CommunicationDraft,
  DeviceLaunchResponse,
  DeviceProbePayload,
  EventEvidenceLinkRecord,
  EventRecord,
  KnowledgeRecallItem,
  LedgerHistoryResponse,
  PairingCodeResponse,
  PendingApproval,
  ReflectionRecord,
  RolloverAction,
  RolloverPayload,
  ServerPushNotification,
  StreamMetrics,
  TokenResponse,
  UserIntegrationItem,
  UserProfileSettings,
  VoiceJobRecord,
  WeeklyAnalyticsResponse,
  WeeklyPlanResponse,
  WeeklyReportResponse,
  WorkspaceEvidenceFeedResponse,
  WorkspaceEvidenceItem,
} from "../types";

export async function login(username: string, password: string): Promise<TokenResponse> {
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "登录失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function register(
  username: string,
  password: string,
  displayName: string
): Promise<TokenResponse> {
  const res = await fetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, display_name: displayName }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "注册失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function exchangePairingCode(code: string): Promise<TokenResponse> {
  const res = await fetch("/api/auth/pair-exchange", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "配对链接无效或已过期" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchUserProfile(): Promise<UserProfileSettings> {
  const res = await apiFetch("/api/settings/profile");
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "加载个人配置失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function updateUserProfile(payload: {
  display_name?: string;
  daily_capacity_minutes?: number;
  nightly_rollover_hour?: number;
  nightly_rollover_minute?: number;
}): Promise<UserProfileSettings> {
  const res = await apiFetch("/api/settings/profile", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "保存偏好失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function upsertIntegration(
  provider: string,
  payload: {
    config: Record<string, unknown>;
    secret?: string | null;
    clear_secret?: boolean;
    is_enabled?: boolean;
  }
): Promise<UserIntegrationItem> {
  const res = await apiFetch(`/api/settings/integrations/${provider}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "保存绑定配置失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function deleteIntegration(provider: string): Promise<void> {
  const res = await apiFetch(`/api/settings/integrations/${provider}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "解除绑定失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
}

export async function createDesktopPairingCode(): Promise<PairingCodeResponse> {
  const res = await apiFetch("/api/settings/pairing-code", {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "生成配对链接失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchEvents(): Promise<EventRecord[]> {
  const res = await apiFetch("/api/events");
  if (!res.ok) {
    throw new Error(`加载日程失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.events ?? [];
}

export async function fetchWeeklyPlan(weekOffset = 0): Promise<WeeklyPlanResponse> {
  const res = await apiFetch(`/api/schedule/weekly?week_offset=${weekOffset}`);
  if (!res.ok) {
    throw new Error(`加载周计划失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchWeeklyAnalytics(
  weekOffset = 0
): Promise<WeeklyAnalyticsResponse> {
  const res = await apiFetch(`/api/analytics/weekly?week_offset=${weekOffset}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "加载周度容量与工时分析失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function generateWeeklyReport(
  weekOffset = 0
): Promise<WeeklyReportResponse> {
  const res = await apiFetch(`/api/analytics/weekly-report?week_offset=${weekOffset}`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "生成周报草稿失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function applyCapacityPlanA(
  targetDate: string,
  items: CapacityDeferCandidate[]
): Promise<ApplyPlanAResponse> {
  const res = await apiFetch("/api/analytics/capacity/apply-plan-a", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      target_date: targetDate,
      items: items.map((item) => ({
        event_id: item.event_id,
        suggested_start_time: item.suggested_start_time,
        suggested_end_time: item.suggested_end_time,
      })),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "执行方案 A 失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchIcsSubscribeInfo(): Promise<CalendarSubscribeInfo> {
  const res = await apiFetch("/api/calendar/subscribe-info");
  if (!res.ok) {
    throw new Error(`获取日历订阅链接失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchTodayRollover(): Promise<RolloverPayload> {
  const res = await apiFetch("/api/rollover/today");
  if (!res.ok) {
    throw new Error(`加载今日未完成事项失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function applyRolloverAction(
  eventId: string,
  action: RolloverAction
): Promise<EventRecord> {
  const res = await apiFetch("/api/rollover/action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ event_id: eventId, action }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "结转操作失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function requestCommunicationDraft(payload: {
  event_id?: string;
  audience?: string;
  scenario: string;
  proposed_time?: string | null;
}): Promise<CommunicationDraft> {
  const res = await apiFetch("/api/communications/draft", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "生成沟通草稿失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function createEventReflection(
  eventId: string,
  payload: {
    summary: string;
    open_issues: string[];
    actual_minutes?: number | null;
    category?: string;
  }
): Promise<ReflectionRecord> {
  const res = await apiFetch(`/api/events/${eventId}/reflections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "保存复盘失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchEventReflections(eventId: string): Promise<ReflectionRecord[]> {
  const res = await apiFetch(`/api/events/${eventId}/reflections`);
  if (!res.ok) {
    throw new Error(`加载复盘记录失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.reflections ?? [];
}

export async function searchKnowledge(
  query: string,
  topK = 3
): Promise<KnowledgeRecallItem[]> {
  const res = await apiFetch("/api/knowledge/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, top_k: topK }),
  });
  if (!res.ok) {
    throw new Error(`检索复盘知识库失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.items ?? [];
}

export async function uploadVoiceNote(
  audioBlob: Blob,
  filename = "voice.webm",
  mode = "chat"
): Promise<VoiceJobRecord> {
  const formData = new FormData();
  formData.append("audio", audioBlob, filename);
  formData.append("mode", mode);

  const res = await apiFetch("/api/voice/upload", {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "语音上传失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchVoiceJob(jobId: string): Promise<VoiceJobRecord> {
  const res = await apiFetch(`/api/voice/jobs/${jobId}`);
  if (!res.ok) {
    throw new Error(`查询语音任务状态失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchWorkspaceEvidence(
  sinceDays = 7
): Promise<WorkspaceEvidenceFeedResponse> {
  const res = await apiFetch(`/api/workspace/evidence?since_days=${sinceDays}`);
  if (!res.ok) {
    throw new Error(`拉取工作区 Commit/文档失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function linkWorkspaceEvidence(
  eventId: string,
  item: WorkspaceEvidenceItem
): Promise<EventEvidenceLinkRecord> {
  const res = await apiFetch(`/api/events/${eventId}/evidence/link`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source: item.source,
      ref_id: item.ref_id,
      title: item.title,
      summary: item.summary,
      url: item.url,
      updated_at: item.updated_at,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "关联失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchEventEvidence(
  eventId: string
): Promise<EventEvidenceLinkRecord[]> {
  const res = await apiFetch(`/api/events/${eventId}/evidence`);
  if (!res.ok) {
    throw new Error(`加载已关联证据失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.links ?? [];
}

export async function triggerEventBriefing(
  eventId: string,
  push = false
): Promise<BriefingCardPayload> {
  const res = await apiFetch(`/api/events/${eventId}/briefing?push=${push}`, {
    method: "POST",
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "生成会前简报失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchDeviceProbe(logAlias?: string): Promise<DeviceProbePayload> {
  const qs = logAlias ? `?log_alias=${encodeURIComponent(logAlias)}` : "";
  const res = await apiFetch(`/api/device/probe${qs}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "跨设备巡检失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function launchWhitelistedApp(
  app: "sunlogin",
  reason: string
): Promise<DeviceLaunchResponse> {
  const res = await apiFetch("/api/device/launch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ app, reason }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "应用启动被拦截" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function bindEventProbeAlias(
  eventId: string,
  probeLogAlias: string | null
): Promise<EventRecord> {
  const res = await apiFetch(`/api/events/${eventId}/probe-binding`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ probe_log_alias: probeLogAlias }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "绑定日志别名失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchEventLedger(eventId: string): Promise<LedgerHistoryResponse> {
  const res = await apiFetch(`/api/events/${eventId}/ledger`);
  if (!res.ok) {
    throw new Error(`加载账本历史失败: HTTP ${res.status}`);
  }
  return res.json();
}

export async function undoEventVersion(
  eventId: string,
  targetVersion?: number
): Promise<{ event: EventRecord; restored_from_version: number; new_version: number }> {
  const res = await apiFetch(`/api/events/${eventId}/undo`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(targetVersion ? { target_version: targetVersion } : {}),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "回滚失败" }));
    throw new Error(err.detail ?? `HTTP ${res.status}`);
  }
  return res.json();
}

export async function fetchTraces(): Promise<AgentTraceRecord[]> {
  const res = await apiFetch("/api/traces?limit=30");
  if (!res.ok) {
    throw new Error(`加载调试 Trace 失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.traces ?? [];
}

async function consumeSseStream(
  response: Response,
  onEvent: (eventName: string, payload: Record<string, unknown>) => void
): Promise<void> {
  if (!response.body) {
    throw new Error("SSE 响应体为空");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";

    for (const frame of frames) {
      if (!frame.trim()) continue;
      let eventName = "message";
      let dataStr = "";

      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataStr += line.slice(5).trim();
        }
      }

      if (!dataStr) continue;
      const payload = JSON.parse(dataStr) as Record<string, unknown>;
      onEvent(eventName, payload);
    }
  }
}

export interface StreamCallbacks {
  onNode?: (node: string) => void;
  onDelta?: (chunk: string) => void;
  onEventCreated?: (event: EventRecord) => void;
  onWeeklyPlan?: (plan: WeeklyPlanResponse) => void;
  onKnowledgeRecalled?: (items: KnowledgeRecallItem[]) => void;
  onDeviceProbe?: (probe: DeviceProbePayload) => void;
  onAnalyticsCard?: (analytics: WeeklyAnalyticsResponse) => void;
  onWeeklyReportCard?: (report: WeeklyReportResponse) => void;
  onCommunicationDraft?: (draft: CommunicationDraft) => void;
  onApprovalRequired?: (approval: PendingApproval) => void;
  onDone?: (payload: { parse_error: string | null; metrics: StreamMetrics }) => void;
  onError?: (message: string) => void;
}

function dispatchStreamEvent(
  eventName: string,
  payload: Record<string, unknown>,
  callbacks: StreamCallbacks
): void {
  switch (eventName) {
    case "node":
      callbacks.onNode?.(String(payload.node ?? ""));
      break;
    case "delta":
      callbacks.onDelta?.(String(payload.content ?? ""));
      break;
    case "event_created":
      callbacks.onEventCreated?.(payload.event as EventRecord);
      break;
    case "weekly_plan":
      callbacks.onWeeklyPlan?.(payload.plan as WeeklyPlanResponse);
      break;
    case "knowledge_recalled":
      callbacks.onKnowledgeRecalled?.(
        (payload.items as KnowledgeRecallItem[]) ?? []
      );
      break;
    case "device_probe":
      callbacks.onDeviceProbe?.(payload.probe as DeviceProbePayload);
      break;
    case "analytics_card":
      callbacks.onAnalyticsCard?.(payload.analytics as WeeklyAnalyticsResponse);
      break;
    case "weekly_report_card":
      callbacks.onWeeklyReportCard?.(payload.report as WeeklyReportResponse);
      break;
    case "communication_draft":
      callbacks.onCommunicationDraft?.(payload as unknown as CommunicationDraft);
      break;
    case "approval_required":
      callbacks.onApprovalRequired?.(payload as unknown as PendingApproval);
      break;
    case "done":
      callbacks.onDone?.(
        payload as { parse_error: string | null; metrics: StreamMetrics }
      );
      break;
    case "error":
      callbacks.onError?.(String(payload.message ?? "后端处理异常"));
      break;
  }
}

export async function streamChat(
  text: string,
  imageFile: File | null,
  callbacks: StreamCallbacks
): Promise<void> {
  const formData = new FormData();
  formData.append("text", text);
  if (imageFile) {
    formData.append("image", imageFile);
  }

  const response = await apiFetch("/api/chat/stream", {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const errText = await response.text().catch(() => "请求失败");
    throw new Error(errText || `HTTP ${response.status}`);
  }

  await consumeSseStream(response, (eventName, payload) =>
    dispatchStreamEvent(eventName, payload, callbacks)
  );
}

export async function resumeApprovalStream(
  threadId: string,
  checkpointId: string,
  decision: ApprovalDecision,
  callbacks: StreamCallbacks
): Promise<void> {
  const response = await apiFetch("/api/chat/approvals/resume", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      thread_id: threadId,
      checkpoint_id: checkpointId,
      decision,
    }),
  });

  if (!response.ok) {
    const err = await response.json().catch(() => ({ detail: `HTTP ${response.status}` }));
    throw new Error(err.detail ?? `HTTP ${response.status}`);
  }

  await consumeSseStream(response, (eventName, payload) =>
    dispatchStreamEvent(eventName, payload, callbacks)
  );
}

export async function subscribeNotifications(
  signal: AbortSignal,
  onStatusChange: (connected: boolean) => void,
  onServerPush?: (notification: ServerPushNotification) => void
): Promise<void> {
  try {
    const response = await apiFetch("/api/notifications/stream", {
      method: "GET",
      signal,
    });
    if (!response.ok) {
      onStatusChange(false);
      return;
    }
    onStatusChange(true);
    await consumeSseStream(response, (eventName, payload) => {
      if (eventName === "connected" || eventName === "heartbeat") {
        onStatusChange(true);
        return;
      }
      if (
        eventName === "reminder" ||
        eventName === "rollover" ||
        eventName === "voice_transcribed" ||
        eventName === "briefing" ||
        eventName === "notification"
      ) {
        onServerPush?.({
          event_type: String(payload.event_type ?? eventName),
          title: String(payload.title ?? "系统提醒"),
          body: String(payload.body ?? ""),
          payload: (payload.payload as Record<string, unknown>) ?? undefined,
        });
      }
    });
  } catch (err) {
    if (!signal.aborted) {
      console.warn("Notifications SSE disconnected:", err);
      onStatusChange(false);
    }
  }
}