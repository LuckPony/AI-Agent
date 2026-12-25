import { apiFetch } from "./client";
import type {
  AgentTraceRecord,
  ApprovalDecision,
  EventRecord,
  LedgerHistoryResponse,
  PendingApproval,
  StreamMetrics,
  TokenResponse,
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

export async function fetchEvents(): Promise<EventRecord[]> {
  const res = await apiFetch("/api/events");
  if (!res.ok) {
    throw new Error(`加载日程失败: HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.events ?? [];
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
  onStatusChange: (connected: boolean) => void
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
    await consumeSseStream(response, (eventName) => {
      if (eventName === "connected" || eventName === "heartbeat") {
        onStatusChange(true);
      }
    });
  } catch (err) {
    if (!signal.aborted) {
      console.warn("Notifications SSE disconnected:", err);
      onStatusChange(false);
    }
  }
}