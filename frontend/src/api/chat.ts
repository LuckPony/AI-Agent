import { adminApiFetch, apiFetch } from "./client";
import { apiUrl } from "./config";
import type {
  AdminResetPasswordResponse,
  AdminUserRecord,
  AgentTraceRecord,
  ApplyPlanAResponse,
  ApprovalDecision,
  BriefingCardPayload,
  CalendarSubscribeInfo,
  CapacityDeferCandidate,
  CaptchaResponse,
  CommunicationDraft,
  DeviceLaunchResponse,
  DeviceProbePayload,
  EventEvidenceLinkRecord,
  EventRecord,
  GithubOAuthStartResponse,
  KnowledgeRecallItem,
  LedgerHistoryResponse,
  MonthlyCalendarResponse,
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
  WeatherCityCandidate,
  WeatherPreviewResponse,
  WeatherTestPushResponse,
  WeeklyAnalyticsResponse,
  WeeklyPlanResponse,
  WeeklyReportResponse,
  WorkspaceEvidenceFeedResponse,
  WorkspaceEvidenceItem,
} from "../types";

export function formatFriendlyHttpError(
  status: number,
  rawText: string,
  fallback = "请求暂时没有成功，请稍后再试"
): string {
  const cleaned = rawText.trim();
  const isHtml = /<html|<!doctype|<head|<body|<title/i.test(cleaned);

  if (status === 502 || status === 503 || status === 504 || isHtml) {
    return "服务正在启动或暂时繁忙，请稍等几秒后重试一下。";
  }

  if (cleaned) {
    try {
      const parsed = JSON.parse(cleaned) as { detail?: unknown; message?: unknown };
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        return parsed.detail.trim();
      }
      if (Array.isArray(parsed.detail) && parsed.detail.length > 0) {
        const first = parsed.detail[0] as { msg?: unknown; loc?: unknown };
        if (typeof first?.msg === "string" && first.msg.trim()) {
          return first.msg.trim().replace(/^Value error,\s*/i, "");
        }
      }
      if (typeof parsed.message === "string" && parsed.message.trim()) {
        return parsed.message.trim();
      }
    } catch {
      if (status < 500 && cleaned.length <= 160) {
        return cleaned;
      }
    }
  }

  if (status === 401) {
    return "登录状态已失效，请重新登录。";
  }
  if (status === 403) {
    return "当前账号暂不支持该操作。";
  }
  if (status >= 500) {
    return "服务器处理时遇到了一点小问题，请稍后重试。";
  }
  return fallback;
}

async function readFriendlyError(res: Response, fallback: string): Promise<string> {
  const text = await res.text().catch(() => "");
  return formatFriendlyHttpError(res.status, text, fallback);
}

export async function login(
  username: string,
  password: string,
  portal: "user" | "admin" = "user"
): Promise<TokenResponse> {
  const res = await fetch(apiUrl("/api/auth/login"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, portal }),
  });

  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "登录失败，请检查账号或密码"));
  }
  return res.json();
}

export async function fetchCaptcha(): Promise<CaptchaResponse> {
  const res = await fetch(apiUrl("/api/auth/captcha"), {
    method: "GET",
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载验证码失败，请点击刷新"));
  }
  return res.json();
}

export async function register(
  email: string,
  password: string,
  displayName: string,
  captchaId: string,
  captchaCode: string
): Promise<TokenResponse> {
  const res = await fetch(apiUrl("/api/auth/register"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email,
      username: email,
      password,
      display_name: displayName,
      captcha_id: captchaId,
      captcha_code: captchaCode,
    }),
  });

  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "注册失败，请稍后重试"));
  }
  return res.json();
}

export async function exchangePairingCode(code: string): Promise<TokenResponse> {
  const res = await fetch(apiUrl("/api/auth/pair-exchange"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });

  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "配对链接无效或已过期"));
  }
  return res.json();
}

export async function fetchAdminUsers(): Promise<AdminUserRecord[]> {
  const res = await adminApiFetch("/api/admin/users");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载用户列表失败"));
  }
  const data = (await res.json()) as { users?: AdminUserRecord[] };
  return data.users ?? [];
}

export async function resetAdminUserPassword(
  userId: string
): Promise<AdminResetPasswordResponse> {
  const res = await adminApiFetch(`/api/admin/users/${encodeURIComponent(userId)}/reset-password`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "重置密码失败"));
  }
  return res.json();
}

export async function fetchUserProfile(): Promise<UserProfileSettings> {
  const res = await apiFetch("/api/settings/profile");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载个人配置失败"));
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
    throw new Error(await readFriendlyError(res, "保存偏好失败"));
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
    throw new Error(await readFriendlyError(res, "保存绑定配置失败"));
  }
  return res.json();
}

export async function deleteIntegration(provider: string): Promise<void> {
  const res = await apiFetch(`/api/settings/integrations/${provider}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "解除绑定失败"));
  }
}

export async function createDesktopPairingCode(): Promise<PairingCodeResponse> {
  const res = await apiFetch("/api/settings/pairing-code", {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "生成配对链接失败"));
  }
  return res.json();
}

export async function startGithubOAuth(): Promise<GithubOAuthStartResponse> {
  const res = await apiFetch("/api/settings/oauth/github/start");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "获取 GitHub 授权地址失败"));
  }
  return res.json();
}

export async function searchWeatherCity(query: string): Promise<WeatherCityCandidate[]> {
  const res = await apiFetch(`/api/settings/weather/search-city?q=${encodeURIComponent(query)}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "搜索城市失败，请稍后重试"));
  }
  const data = (await res.json()) as { cities?: WeatherCityCandidate[] };
  return data.cities ?? [];
}

export async function fetchWeatherPreview(params?: {
  lat?: number;
  lon?: number;
  city?: string;
}): Promise<WeatherPreviewResponse> {
  const sp = new URLSearchParams();
  if (params?.lat !== undefined && params?.lon !== undefined) {
    sp.set("lat", String(params.lat));
    sp.set("lon", String(params.lon));
  }
  if (params?.city) {
    sp.set("city", params.city);
  }
  const qs = sp.toString();
  const res = await apiFetch(`/api/settings/weather/preview${qs ? `?${qs}` : ""}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "拉取实时天气失败"));
  }
  return res.json();
}

export async function sendWeatherTestPush(): Promise<WeatherTestPushResponse> {
  const res = await apiFetch("/api/settings/weather/test-push", {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "发送天气测试通知失败"));
  }
  return res.json();
}

export async function fetchEvents(): Promise<EventRecord[]> {
  const res = await apiFetch("/api/events");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载日程失败"));
  }
  const data = await res.json();
  return data.events ?? [];
}

export async function fetchWeeklyPlan(weekOffset = 0): Promise<WeeklyPlanResponse> {
  const res = await apiFetch(`/api/schedule/weekly?week_offset=${weekOffset}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载周计划失败"));
  }
  return res.json();
}

export async function fetchMonthlyCalendar(
  year: number,
  month: number
): Promise<MonthlyCalendarResponse> {
  const res = await apiFetch(`/api/schedule/monthly?year=${year}&month=${month}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载月历数据失败"));
  }
  return res.json();
}

export async function fetchWeeklyAnalytics(
  weekOffset = 0
): Promise<WeeklyAnalyticsResponse> {
  const res = await apiFetch(`/api/analytics/weekly?week_offset=${weekOffset}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载负荷与工时分析失败"));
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
    throw new Error(await readFriendlyError(res, "生成周报草稿失败"));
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
    throw new Error(await readFriendlyError(res, "执行方案 A 失败"));
  }
  return res.json();
}

export async function fetchIcsSubscribeInfo(): Promise<CalendarSubscribeInfo> {
  const res = await apiFetch("/api/calendar/subscribe-info");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "获取日历订阅链接失败"));
  }
  return res.json();
}

export async function fetchTodayRollover(): Promise<RolloverPayload> {
  const res = await apiFetch("/api/rollover/today");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载今日未完成事项失败"));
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
    throw new Error(await readFriendlyError(res, "操作失败，请稍后再试"));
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
    throw new Error(await readFriendlyError(res, "生成沟通草稿失败"));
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
    throw new Error(await readFriendlyError(res, "保存复盘失败"));
  }
  return res.json();
}

export async function fetchEventReflections(eventId: string): Promise<ReflectionRecord[]> {
  const res = await apiFetch(`/api/events/${eventId}/reflections`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载复盘记录失败"));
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
    throw new Error(await readFriendlyError(res, "检索复盘记录失败"));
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
    throw new Error(await readFriendlyError(res, "语音上传失败，请稍后重试"));
  }
  return res.json();
}

export async function fetchVoiceJob(jobId: string): Promise<VoiceJobRecord> {
  const res = await apiFetch(`/api/voice/jobs/${jobId}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "查询语音转写状态失败"));
  }
  return res.json();
}

export async function fetchWorkspaceEvidence(
  sinceDays = 7
): Promise<WorkspaceEvidenceFeedResponse> {
  const res = await apiFetch(`/api/workspace/evidence?since_days=${sinceDays}`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "拉取工作区进展失败"));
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
    throw new Error(await readFriendlyError(res, "关联失败"));
  }
  return res.json();
}

export async function fetchEventEvidence(
  eventId: string
): Promise<EventEvidenceLinkRecord[]> {
  const res = await apiFetch(`/api/events/${eventId}/evidence`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载已关联进展失败"));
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
    throw new Error(await readFriendlyError(res, "生成会前提醒失败"));
  }
  return res.json();
}

export async function fetchDeviceProbe(logAlias?: string): Promise<DeviceProbePayload> {
  const qs = logAlias ? `?log_alias=${encodeURIComponent(logAlias)}` : "";
  const res = await apiFetch(`/api/device/probe${qs}`);
  if (!res.ok) {
    throw new Error(
      await readFriendlyError(res, "未能连上对端电脑，请先检查桌面端连接状态")
    );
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
    throw new Error(await readFriendlyError(res, "未能打开远程协助应用"));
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
    throw new Error(await readFriendlyError(res, "绑定日志别名失败"));
  }
  return res.json();
}

export async function fetchEventLedger(eventId: string): Promise<LedgerHistoryResponse> {
  const res = await apiFetch(`/api/events/${eventId}/ledger`);
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载历史记录失败"));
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
    throw new Error(await readFriendlyError(res, "回滚失败"));
  }
  return res.json();
}

export async function fetchTraces(): Promise<AgentTraceRecord[]> {
  const res = await apiFetch("/api/traces?limit=30");
  if (!res.ok) {
    throw new Error(await readFriendlyError(res, "加载调试记录失败"));
  }
  const data = await res.json();
  return data.traces ?? [];
}

async function consumeSseStream(
  response: Response,
  onEvent: (eventName: string, payload: Record<string, unknown>) => void
): Promise<void> {
  if (!response.body) {
    throw new Error("连接响应异常，请重试");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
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
      try {
        const payload = JSON.parse(dataStr) as Record<string, unknown>;
        onEvent(eventName, payload);
      } catch {
        // 忽略非 JSON 心跳或截断帧，防止打断整个流
      }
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
    case "error": {
      const rawMsg = String(payload.message ?? "").trim();
      const isCleanBackendMsg =
        rawMsg.length > 0 &&
        rawMsg.length <= 200 &&
        !/<html|<!doctype|traceback|exception:|line \d+/i.test(rawMsg);
      callbacks.onError?.(
        isCleanBackendMsg
          ? rawMsg
          : formatFriendlyHttpError(500, rawMsg, "处理遇到一点小问题，请稍后重试")
      );
      break;
    }
  }
}

export async function streamChat(
  text: string,
  imageFile: File | null,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const formData = new FormData();
  formData.append("text", text);
  if (imageFile) {
    formData.append("image", imageFile);
  }

  const response = await apiFetch("/api/chat/stream", {
    method: "POST",
    body: formData,
    signal,
  });

  if (!response.ok) {
    const raw = await response.text().catch(() => "");
    throw new Error(formatFriendlyHttpError(response.status, raw, "发送失败，请稍后重试"));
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
    const raw = await response.text().catch(() => "");
    throw new Error(formatFriendlyHttpError(response.status, raw, "确认操作失败，请重试"));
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
  let retryDelayMs = 2000;
  while (!signal.aborted) {
    try {
      const response = await apiFetch("/api/notifications/stream", {
        method: "GET",
        signal,
      });
      if (!response.ok) {
        onStatusChange(false);
        if (response.status === 401 || response.status === 403) {
          return;
        }
      } else {
        retryDelayMs = 2000;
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
            eventName === "weather" ||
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
        onStatusChange(false);
      }
    } catch (err) {
      if (signal.aborted) {
        return;
      }
      console.warn("Notifications SSE disconnected, retrying:", err);
      onStatusChange(false);
    }

    if (signal.aborted) return;
    await new Promise<void>((resolve) => {
      const timer = window.setTimeout(resolve, retryDelayMs);
      signal.addEventListener(
        "abort",
        () => {
          window.clearTimeout(timer);
          resolve();
        },
        { once: true }
      );
    });
    retryDelayMs = Math.min(retryDelayMs * 2, 15000);
  }
}