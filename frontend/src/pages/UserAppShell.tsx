import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, CalendarDays, Loader2, MessageCircle, User } from "lucide-react";
import {
  applyCapacityPlanA,
  applyRolloverAction,
  createEventReflection,
  fetchEvents,
  fetchMonthlyCalendar,
  fetchTodayRollover,
  fetchUserProfile,
  fetchVoiceJob,
  fetchWeeklyAnalytics,
  fetchWeeklyPlan,
  generateWeeklyReport,
  launchWhitelistedApp,
  requestCommunicationDraft,
  resumeApprovalStream,
  streamChat,
  subscribeNotifications,
  triggerEventBriefing,
  updateUserProfile,
  uploadVoiceNote,
} from "../api/chat";
import { LoginView } from "../components/LoginView";
import { ReflectionModal } from "../components/ReflectionModal";
import { ToastViewport, useToast } from "../components/Toast";
import { extractIcsToken } from "../api/config";
import { ensureWebPushSubscribed } from "../lib/webPush";
import { useAppStore } from "../store/useAppStore";
import type {
  ApprovalDecision,
  BriefingCardPayload,
  CapacityTradeoffProposal,
  DeviceProbePayload,
  EventRecord,
  PendingApproval,
  RolloverAction,
  RolloverPayload,
  WeeklyReportResponse,
} from "../types";
import { UserChatTab } from "./user/UserChatTab";

const UserWeeklyTab = lazy(() =>
  import("./user/UserWeeklyTab").then((m) => ({ default: m.UserWeeklyTab }))
);
const UserAnalyticsTab = lazy(() =>
  import("./user/UserAnalyticsTab").then((m) => ({ default: m.UserAnalyticsTab }))
);
const UserProfileTab = lazy(() =>
  import("./user/UserProfileTab").then((m) => ({ default: m.UserProfileTab }))
);

type UserTabKey = "chat" | "weekly" | "analytics" | "profile";

function inferVoiceUploadMeta(rawMimeType: string): { filename: string; contentType: string } {
  const cleanMime = (rawMimeType || "").split(";")[0].trim().toLowerCase();
  if (cleanMime === "audio/mp4" || cleanMime === "audio/x-m4a" || cleanMime === "audio/m4a") {
    return { filename: "voice.m4a", contentType: "audio/mp4" };
  }
  if (cleanMime === "audio/aac") {
    return { filename: "voice.m4a", contentType: "audio/aac" };
  }
  if (cleanMime === "audio/ogg" || cleanMime === "audio/opus") {
    return { filename: "voice.ogg", contentType: cleanMime };
  }
  if (cleanMime === "audio/wav" || cleanMime === "audio/x-wav") {
    return { filename: "voice.wav", contentType: "audio/wav" };
  }
  if (cleanMime === "audio/mpeg" || cleanMime === "audio/mp3") {
    return { filename: "voice.mp3", contentType: "audio/mpeg" };
  }
  return { filename: "voice.webm", contentType: "audio/webm" };
}

async function dispatchBrowserNotification(
  title: string,
  body: string,
  tag = "dongshi-push"
): Promise<void> {
  if (typeof window === "undefined" || !("Notification" in window)) return;
  if (Notification.permission !== "granted") return;
  // 页面正在前台展示时消息卡片已实时渲染，避免与 Web Push 重复弹出两条系统横幅
  if (document.visibilityState === "visible") return;
  try {
    const reg = await navigator.serviceWorker?.getRegistration();
    if (reg) {
      await reg.showNotification(title, {
        body: body.slice(0, 140),
        icon: "/icon-192.png",
        badge: "/icon-192.png",
        tag,
      });
      return;
    }
    new Notification(title, { body: body.slice(0, 140), tag });
  } catch {
    // ignore browser notification failures
  }
}

export function UserAppShell() {
  const queryClient = useQueryClient();

  const token = useAppStore((s) => s.token);
  const username = useAppStore((s) => s.username);
  const role = useAppStore((s) => s.role);
  const messages = useAppStore((s) => s.messages);
  const notifConnected = useAppStore((s) => s.notifConnected);
  const addMessage = useAppStore((s) => s.addMessage);
  const updateMessage = useAppStore((s) => s.updateMessage);
  const setNotifConnected = useAppStore((s) => s.setNotifConnected);
  const clearAuth = useAppStore((s) => s.clearAuth);

  const [activeTab, setActiveTab] = useState<UserTabKey>("chat");
  const [oauthNotice, setOauthNotice] = useState<{
    type: "success" | "warning" | "error";
    text: string;
  } | null>(null);
  const [weekOffset, setWeekOffset] = useState(0);
  const [monthCursor, setMonthCursor] = useState(() => {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() + 1 };
  });
  const [analyticsWeekOffset, setAnalyticsWeekOffset] = useState(0);
  const [weeklyReport, setWeeklyReport] = useState<WeeklyReportResponse | null>(null);
  const [loadingReport, setLoadingReport] = useState(false);
  const [applyingPlanA, setApplyingPlanA] = useState(false);

  const [isSending, setIsSending] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [playingVoiceId, setPlayingVoiceId] = useState<string | null>(null);
  const [approvalBusyId, setApprovalBusyId] = useState<string | null>(null);
  const [rolloverBusyId, setRolloverBusyId] = useState<string | null>(null);
  const [reportBusyMsgId, setReportBusyMsgId] = useState<string | null>(null);
  const [planABusyDate, setPlanABusyDate] = useState<string | null>(null);
  const [launchingSunlogin, setLaunchingSunlogin] = useState(false);
  const [reflectTarget, setReflectTarget] = useState<EventRecord | null>(null);
  const [reflectBusy, setReflectBusy] = useState(false);
  const { toast, showToast, dismissToast } = useToast();

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const micIdleTimerRef = useRef<number | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const recordStartRef = useRef<number>(0);
  const cancelVoiceRef = useRef<boolean>(false);
  const wantRecordRef = useRef<boolean>(false);
  const recordTimerRef = useRef<number | null>(null);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);
  const voiceJobToMsgRef = useRef<Map<string, string>>(new Map());
  const voiceJobStartedAtRef = useRef<Map<string, number>>(new Map());
  const handledVoiceJobsRef = useRef<Set<string>>(new Set());
  const voicePollInFlightRef = useRef<Set<string>>(new Set());
  const voicePollTimerRef = useRef<number | null>(null);
  const failedVoiceBlobsRef = useRef<Map<string, { blob: Blob; filename: string }>>(new Map());
  const pendingVoiceResultsRef = useRef<
    Map<string, { status: string; transcript: string; errorMessage: string }>
  >(new Map());
  const chatAbortRef = useRef<AbortController | null>(null);

  const stopVoicePolling = () => {
    if (voicePollTimerRef.current !== null) {
      window.clearInterval(voicePollTimerRef.current);
      voicePollTimerRef.current = null;
    }
  };

  const releaseMicStream = () => {
    if (micIdleTimerRef.current !== null) {
      window.clearTimeout(micIdleTimerRef.current);
      micIdleTimerRef.current = null;
    }
    const existing = micStreamRef.current;
    micStreamRef.current = null;
    if (existing) {
      existing.getTracks().forEach((t) => t.stop());
    }
  };

  const scheduleMicIdleRelease = () => {
    if (micIdleTimerRef.current !== null) {
      window.clearTimeout(micIdleTimerRef.current);
    }
    // 语音模式下保留已授权音轨避免每句话都重新弹窗；闲置 3 分钟后自动释放省电护隐私
    micIdleTimerRef.current = window.setTimeout(() => {
      micIdleTimerRef.current = null;
      releaseMicStream();
    }, 180_000);
  };

  const acquireMicStream = async (): Promise<MediaStream> => {
    const existing = micStreamRef.current;
    if (existing && existing.getAudioTracks().some((t) => t.readyState === "live")) {
      scheduleMicIdleRelease();
      return existing;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    micStreamRef.current = stream;
    scheduleMicIdleRelease();
    return stream;
  };

  const MIC_GUIDE_TEXT =
    "要永久免授权：iPhone 在 Safari 打开本站点地址栏左侧「AA/设置 → 网站设置 → 麦克风」设为允许；安卓点地址栏图标 → 权限 → 麦克风设为允许。";

  // 切换账号或退出登录时彻底清空所有租户本地状态与进行中的流式请求，防止跨用户串数据
  useEffect(() => {
    chatAbortRef.current?.abort();
    chatAbortRef.current = null;
    stopVoicePolling();
    releaseMicStream();
    setWeeklyReport(null);
    setOauthNotice(null);
    setReflectTarget(null);
    setActiveTab("chat");
    setWeekOffset(0);
    setAnalyticsWeekOffset(0);
    setIsSending(false);
    voiceJobToMsgRef.current.clear();
    voiceJobStartedAtRef.current.clear();
    handledVoiceJobsRef.current.clear();
    voicePollInFlightRef.current.clear();
    failedVoiceBlobsRef.current.clear();
    pendingVoiceResultsRef.current.clear();

    // 页面刷新或 iOS 后台重启后，自动恢复未完成语音转写任务的轮询
    const savedMsgs = useAppStore.getState().messages;
    let hasRestoredPending = false;
    for (const msg of savedMsgs) {
      if (msg.voiceNote?.status !== "processing") continue;
      const jobId = msg.voiceNote.jobId;
      if (jobId) {
        if (!handledVoiceJobsRef.current.has(jobId)) {
          voiceJobToMsgRef.current.set(jobId, msg.id);
          voiceJobStartedAtRef.current.set(jobId, Date.now());
          hasRestoredPending = true;
        }
      } else {
        updateMessage(msg.id, (m) => ({
          ...m,
          voiceNote: m.voiceNote
            ? { ...m.voiceNote, status: "failed", error: "页面刷新前语音未上传完成，请重试或改用文字" }
            : null,
        }));
      }
    }
    if (hasRestoredPending) {
      ensureVoicePolling();
      void syncPendingVoiceJobsRef.current();
    }
  }, [token, username, updateMessage]);

  useEffect(() => {
    return () => {
      stopVoicePolling();
      releaseMicStream();
    };
  }, []);

  useEffect(() => {
    if (token && role === "admin") {
      queryClient.clear();
      clearAuth();
    }
  }, [token, role, queryClient, clearAuth]);

  const { data: profile = null, refetch: refetchProfile } = useQuery({
    queryKey: ["user-profile", username],
    queryFn: fetchUserProfile,
    enabled: Boolean(token && role !== "admin"),
  });

  const { data: events = [] } = useQuery({
    queryKey: ["events", username],
    queryFn: fetchEvents,
    enabled: Boolean(token && role !== "admin"),
  });

  const { data: weeklyPlan = null } = useQuery({
    queryKey: ["weekly-plan", username, weekOffset],
    queryFn: () => fetchWeeklyPlan(weekOffset),
    enabled: Boolean(token && role !== "admin"),
  });

  const { data: monthlyCalendar = null, isFetching: monthlyLoading } = useQuery({
    queryKey: ["monthly-calendar", username, monthCursor.year, monthCursor.month],
    queryFn: () => fetchMonthlyCalendar(monthCursor.year, monthCursor.month),
    enabled: Boolean(token && role !== "admin") && activeTab === "weekly",
  });

  const { data: analytics = null } = useQuery({
    queryKey: ["weekly-analytics", username, analyticsWeekOffset],
    queryFn: () => fetchWeeklyAnalytics(analyticsWeekOffset),
    enabled: Boolean(token && role !== "admin") && activeTab === "analytics",
  });

  // 处理 GitHub OAuth 授权回跳参数
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const tabParam = params.get("tab");
    const githubParam = params.get("github");
    const loginParam = params.get("login");
    const reasonParam = params.get("reason");

    if (tabParam === "profile") {
      setActiveTab("profile");
    }
    if (githubParam) {
      setActiveTab("profile");
      if (githubParam === "connected") {
        setOauthNotice({
          type: "success",
          text: loginParam
            ? `GitHub 绑定成功，当前已关联 @${loginParam}`
            : "GitHub 绑定成功，状态已更新！",
        });
        void queryClient.invalidateQueries({ queryKey: ["user-profile"] });
        void refetchProfile();
      } else if (githubParam === "cancelled") {
        setOauthNotice({
          type: "warning",
          text: "你已取消本次 GitHub 授权。",
        });
      } else {
        const reasonMap: Record<string, string> = {
          invalid_state: "授权链接已过期或校验失败，请重新点击授权。",
          not_configured: "服务端尚未配置 GitHub OAuth 应用，可改用个人访问令牌绑定。",
          user_not_found: "未找到对应的用户账号，请重新登录后再试。",
          token_exchange_failed: "GitHub 授权码换取令牌失败，请重新发起授权。",
          network_error: "服务器连接 GitHub 失败或超时，请稍后再试或使用个人访问令牌。",
        };
        setOauthNotice({
          type: "error",
          text:
            (reasonParam && reasonMap[reasonParam]) ||
            "GitHub 授权未完成，请稍后重试。",
        });
      }
      window.history.replaceState({}, "", "/");
    }
  }, [queryClient, refetchProfile]);

  const invalidateScheduleQueries = () => {
    queryClient.invalidateQueries({ queryKey: ["events"] });
    queryClient.invalidateQueries({ queryKey: ["weekly-plan"] });
    queryClient.invalidateQueries({ queryKey: ["monthly-calendar"] });
    queryClient.invalidateQueries({ queryKey: ["weekly-analytics"] });
  };

  const dispatchAssistantTurn = async (textToSend: string, imageFile: File | null) => {
    const assistantMsgId = crypto.randomUUID();
    addMessage({
      id: assistantMsgId,
      role: "assistant",
      content: "",
      activeNode: "dedup_node",
      isStreaming: true,
    });
    chatAbortRef.current?.abort();
    const abortCtrl = new AbortController();
    chatAbortRef.current = abortCtrl;
    setIsSending(true);

    try {
      await streamChat(textToSend, imageFile, {
        onNode: (node) => updateMessage(assistantMsgId, (m) => ({ ...m, activeNode: node })),
        onDelta: (chunk) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, content: m.content + chunk })),
        onEventCreated: (event) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, eventCreated: event }));
          invalidateScheduleQueries();
        },
        onWeeklyPlan: (plan) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, weeklyPlan: plan })),
        onKnowledgeRecalled: (items) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, recalledKnowledge: items })),
        onDeviceProbe: (probe) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, deviceProbe: probe })),
        onAnalyticsCard: (card) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, analyticsCard: card })),
        onWeeklyReportCard: (rep) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, weeklyReportCard: rep }));
          setWeeklyReport(rep);
        },
        onCommunicationDraft: (draft) =>
          updateMessage(assistantMsgId, (m) => ({ ...m, communicationDraft: draft })),
        onApprovalRequired: (approval) =>
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            content: m.content || "为你整理了以下处理方案，请确认：",
            pendingApproval: approval,
          })),
        onDone: ({ metrics }) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            metrics,
          }));
        },
        onError: (errMsg) =>
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            error: errMsg,
            content: m.content || errMsg,
          })),
      }, abortCtrl.signal);
    } catch (err) {
      if (abortCtrl.signal.aborted) {
        return;
      }
      const msg = err instanceof Error ? err.message : "网络连接暂时异常，请稍后重试。";
      updateMessage(assistantMsgId, (m) => ({
        ...m,
        activeNode: null,
        isStreaming: false,
        error: msg,
        content: msg,
      }));
    } finally {
      if (chatAbortRef.current === abortCtrl) {
        chatAbortRef.current = null;
      }
      setIsSending(false);
    }
  };

  const applyVoiceTranscriptRef = useRef<
    (jobId: string, status: string, transcript: string, errorMessage: string) => void
  >(() => {});

  applyVoiceTranscriptRef.current = (jobId, status, transcript, errorMessage) => {
    if (handledVoiceJobsRef.current.has(jobId)) {
      return;
    }
    const msgId = voiceJobToMsgRef.current.get(jobId);
    if (!msgId) {
      pendingVoiceResultsRef.current.set(jobId, { status, transcript, errorMessage });
      return;
    }
    handledVoiceJobsRef.current.add(jobId);
    voiceJobToMsgRef.current.delete(jobId);
    voiceJobStartedAtRef.current.delete(jobId);
    pendingVoiceResultsRef.current.delete(jobId);
    if (voiceJobToMsgRef.current.size === 0) {
      stopVoicePolling();
    }

    if (status === "completed" && transcript) {
      failedVoiceBlobsRef.current.delete(msgId);
      updateMessage(msgId, (m) => ({
        ...m,
        content: transcript,
        voiceNote: m.voiceNote ? { ...m.voiceNote, jobId, status: "done", transcript } : null,
      }));
      void dispatchAssistantTurn(transcript, null);
    } else {
      updateMessage(msgId, (m) => ({
        ...m,
        voiceNote: m.voiceNote
          ? { ...m.voiceNote, jobId, status: "failed", error: errorMessage || "语音识别失败" }
          : null,
      }));
    }
  };

  const syncPendingVoiceJobsRef = useRef<() => Promise<void>>(async () => {});

  syncPendingVoiceJobsRef.current = async () => {
    const entries = Array.from(voiceJobToMsgRef.current.entries());
    if (entries.length === 0) {
      stopVoicePolling();
      return;
    }
    const now = Date.now();
    await Promise.all(
      entries.map(async ([jobId]) => {
        if (handledVoiceJobsRef.current.has(jobId) || voicePollInFlightRef.current.has(jobId)) {
          return;
        }
        const startedAt = voiceJobStartedAtRef.current.get(jobId) ?? now;
        if (now - startedAt > 65_000) {
          applyVoiceTranscriptRef.current(
            jobId,
            "failed",
            "",
            "语音转写等待超时，请重试或改用文字输入。"
          );
          return;
        }
        voicePollInFlightRef.current.add(jobId);
        try {
          const job = await fetchVoiceJob(jobId);
          if (job.status === "completed" && (job.transcript ?? "").trim()) {
            applyVoiceTranscriptRef.current(jobId, "completed", (job.transcript ?? "").trim(), "");
          } else if (job.status === "failed") {
            applyVoiceTranscriptRef.current(
              jobId,
              "failed",
              "",
              job.error_message || "语音识别失败"
            );
          }
        } catch {
          // 临时网络抖动忽略，等待下一次轮询或回到前台继续补偿
        } finally {
          voicePollInFlightRef.current.delete(jobId);
        }
      })
    );
  };

  const ensureVoicePolling = () => {
    if (voicePollTimerRef.current !== null) return;
    voicePollTimerRef.current = window.setInterval(() => {
      if (voiceJobToMsgRef.current.size === 0) {
        stopVoicePolling();
        return;
      }
      if (document.visibilityState === "visible") {
        void syncPendingVoiceJobsRef.current();
      }
    }, 1500);
  };

  useEffect(() => {
    if (!token) return;
    let controller = new AbortController();
    let streamConnected = false;
    let hiddenAt = 0;
    let lastPushSyncAt = 0;

    const handleStatus = (connected: boolean) => {
      const reconnected = connected && !streamConnected;
      streamConnected = connected;
      setNotifConnected(connected);
      if (reconnected && voiceJobToMsgRef.current.size > 0) {
        void syncPendingVoiceJobsRef.current();
      }
    };

    const syncWebPush = (force = false) => {
      const now = Date.now();
      if (!force && now - lastPushSyncAt < 60_000) return;
      lastPushSyncAt = now;
      void ensureWebPushSubscribed();
    };

    const startStream = () => {
      controller.abort();
      controller = new AbortController();
      void subscribeNotifications(controller.signal, handleStatus, (notif) => {
        const evObj = notif.payload?.event as { id?: string } | undefined;
        const pushTag = `dongshi-${notif.event_type}-${evObj?.id || "push"}`;
        if (notif.event_type === "rollover" && notif.payload) {
          addMessage({
            id: crypto.randomUUID(),
            role: "assistant",
            content: `今日尚有未完成事项：\n${notif.body}`,
            rolloverCard: notif.payload as unknown as RolloverPayload,
          });
          void dispatchBrowserNotification(notif.title || "晚间待办结转提醒", notif.body, pushTag);
        } else if (notif.event_type === "briefing" && notif.payload) {
          addMessage({
            id: crypto.randomUUID(),
            role: "assistant",
            content: notif.title,
            briefingCard: notif.payload as unknown as BriefingCardPayload,
          });
          void dispatchBrowserNotification(notif.title, notif.body, pushTag);
        } else if (notif.event_type === "voice_transcribed" && notif.payload) {
          const jobId = String(notif.payload.job_id ?? "");
          const status = String(notif.payload.status ?? "");
          const transcript = String(notif.payload.transcript ?? "").trim();
          const errorMessage = String(notif.payload.error_message ?? notif.body ?? "");
          if (jobId) applyVoiceTranscriptRef.current(jobId, status, transcript, errorMessage);
        } else {
          const attachedProbe = notif.payload?.device_probe as DeviceProbePayload | undefined;
          addMessage({
            id: crypto.randomUUID(),
            role: "assistant",
            content: `${notif.title}\n${notif.body}`,
            deviceProbe: attachedProbe ?? null,
          });
          void dispatchBrowserNotification(notif.title, notif.body, pushTag);
        }
        queryClient.invalidateQueries({ queryKey: ["events"] });
        queryClient.invalidateQueries({ queryKey: ["weekly-plan"] });
        queryClient.invalidateQueries({ queryKey: ["monthly-calendar"] });
      });
    };

    startStream();
    syncWebPush(true);

    const onVisible = () => {
      if (document.visibilityState === "hidden") {
        hiddenAt = Date.now();
        // 切后台立刻释放麦克风流，避免系统顶栏长期亮麦灯与耗电
        releaseMicStream();
        return;
      }
      if (document.visibilityState === "visible") {
        const awayMs = hiddenAt > 0 ? Date.now() - hiddenAt : 0;
        if (!streamConnected || awayMs > 30_000) {
          startStream();
        }
        // 切回前台时立即补偿查询未完成的语音转写任务，防止后台 SSE 断开导致永远转圈
        if (voiceJobToMsgRef.current.size > 0) {
          void syncPendingVoiceJobsRef.current();
        }
        syncWebPush(false);
      }
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      controller.abort();
    };
  }, [token, setNotifConnected, addMessage, queryClient]);

  if (!token) {
    return <LoginView />;
  }

  const handleSendText = (text: string, image: File | null, previewUrl: string | null) => {
    addMessage({
      id: crypto.randomUUID(),
      role: "user",
      content: text || "（发送了一张图片）",
      imagePreviewUrl: previewUrl ?? undefined,
    });
    void dispatchAssistantTurn(text, image);
  };

  const handlePlayVoice = (msgId: string, audioUrl?: string) => {
    if (!audioUrl) return;
    if (playingVoiceId === msgId && audioPlayerRef.current) {
      audioPlayerRef.current.pause();
      audioPlayerRef.current.currentTime = 0;
      setPlayingVoiceId(null);
      return;
    }
    audioPlayerRef.current?.pause();
    const audio = new Audio(audioUrl);
    audioPlayerRef.current = audio;
    setPlayingVoiceId(msgId);
    audio.onended = () => setPlayingVoiceId(null);
    audio.onerror = () => setPlayingVoiceId(null);
    void audio.play().catch(() => setPlayingVoiceId(null));
  };

  const clearRecordTimer = () => {
    if (recordTimerRef.current !== null) {
      window.clearInterval(recordTimerRef.current);
      recordTimerRef.current = null;
    }
  };

  const handlePrepareVoiceMode = async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      showToast("当前浏览器不支持录音，请使用新版 Chrome / Edge / Safari。", "warning");
      return;
    }
    try {
      if (navigator.permissions?.query) {
        const st = await navigator.permissions
          .query({ name: "microphone" as PermissionName })
          .catch(() => null);
        if (st?.state === "denied") {
          showToast(`麦克风权限已被关闭。${MIC_GUIDE_TEXT}`, "error", 7000);
          return;
        }
      }
      const stream = await acquireMicStream();
      stream.getAudioTracks().forEach((t) => {
        t.enabled = false;
      });
    } catch {
      showToast(`未能提前授权麦克风。${MIC_GUIDE_TEXT}`, "warning", 7000);
    }
  };

  const handleStartVoiceRecord = async () => {
    if (isRecording) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      showToast("当前浏览器不支持录音，请使用新版 Chrome / Edge / Safari。", "warning");
      return;
    }
    wantRecordRef.current = true;
    cancelVoiceRef.current = false;
    setRecordingSeconds(0);

    try {
      const stream = await acquireMicStream();
      if (!wantRecordRef.current) {
        stream.getAudioTracks().forEach((t) => {
          t.enabled = false;
        });
        return;
      }
      stream.getAudioTracks().forEach((t) => {
        t.enabled = true;
      });

      let recorder: MediaRecorder;
      try {
        recorder = new MediaRecorder(stream, { audioBitsPerSecond: 32000 });
      } catch {
        recorder = new MediaRecorder(stream);
      }
      audioChunksRef.current = [];
      recordStartRef.current = Date.now();

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) audioChunksRef.current.push(ev.data);
      };

      recorder.onstop = async () => {
        // 仅静音并保留流，避免同一语音会话每句话都重新弹出授权确认
        stream.getAudioTracks().forEach((t) => {
          t.enabled = false;
        });
        scheduleMicIdleRelease();
        clearRecordTimer();
        setIsRecording(false);
        setRecordingSeconds(0);

        const elapsedMs = Date.now() - recordStartRef.current;
        if (cancelVoiceRef.current || elapsedMs < 500) {
          audioChunksRef.current = [];
          return;
        }

        const { filename, contentType } = inferVoiceUploadMeta(recorder.mimeType || "audio/webm");
        const audioBlob = new Blob(audioChunksRef.current, { type: contentType });
        if (audioBlob.size === 0) return;

        const durationSeconds = Math.max(1, Math.round(elapsedMs / 1000));
        const audioUrl = URL.createObjectURL(audioBlob);
        const voiceMsgId = crypto.randomUUID();
        failedVoiceBlobsRef.current.set(voiceMsgId, { blob: audioBlob, filename });
        addMessage({
          id: voiceMsgId,
          role: "user",
          content: "",
          voiceNote: { durationSeconds, audioUrl, status: "processing" },
        });
        try {
          const job = await uploadVoiceNote(audioBlob, filename, "chat");
          voiceJobToMsgRef.current.set(job.id, voiceMsgId);
          voiceJobStartedAtRef.current.set(job.id, Date.now());
          updateMessage(voiceMsgId, (m) => ({
            ...m,
            voiceNote: m.voiceNote ? { ...m.voiceNote, jobId: job.id } : null,
          }));
          const early = pendingVoiceResultsRef.current.get(job.id);
          if (early) {
            pendingVoiceResultsRef.current.delete(job.id);
            applyVoiceTranscriptRef.current(
              job.id,
              early.status,
              early.transcript,
              early.errorMessage
            );
          } else {
            ensureVoicePolling();
          }
        } catch (err) {
          updateMessage(voiceMsgId, (m) => ({
            ...m,
            voiceNote: m.voiceNote
              ? {
                  ...m.voiceNote,
                  status: "failed",
                  error: err instanceof Error ? err.message : "语音发送失败",
                }
              : null,
          }));
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setIsRecording(true);
      clearRecordTimer();
      recordTimerRef.current = window.setInterval(() => {
        setRecordingSeconds(Math.floor((Date.now() - recordStartRef.current) / 1000));
      }, 300);
    } catch {
      wantRecordRef.current = false;
      setIsRecording(false);
      showToast(`无法访问麦克风。${MIC_GUIDE_TEXT}`, "error", 7000);
    }
  };

  const handleRetryVoice = async (voiceMsgId: string) => {
    const cached = failedVoiceBlobsRef.current.get(voiceMsgId);
    if (!cached) {
      showToast("原录音已过期，请重新按住说话或改用文字输入。", "warning");
      return;
    }
    updateMessage(voiceMsgId, (m) => ({
      ...m,
      voiceNote: m.voiceNote
        ? { ...m.voiceNote, status: "processing", error: undefined }
        : null,
    }));
    try {
      const job = await uploadVoiceNote(cached.blob, cached.filename, "chat");
      voiceJobToMsgRef.current.set(job.id, voiceMsgId);
      voiceJobStartedAtRef.current.set(job.id, Date.now());
      updateMessage(voiceMsgId, (m) => ({
        ...m,
        voiceNote: m.voiceNote ? { ...m.voiceNote, jobId: job.id } : null,
      }));
      const early = pendingVoiceResultsRef.current.get(job.id);
      if (early) {
        pendingVoiceResultsRef.current.delete(job.id);
        applyVoiceTranscriptRef.current(
          job.id,
          early.status,
          early.transcript,
          early.errorMessage
        );
      } else {
        ensureVoicePolling();
      }
    } catch (err) {
      updateMessage(voiceMsgId, (m) => ({
        ...m,
        voiceNote: m.voiceNote
          ? {
              ...m.voiceNote,
              status: "failed",
              error: err instanceof Error ? err.message : "语音发送失败",
            }
          : null,
      }));
    }
  };

  const handleStopVoiceRecord = (cancelled: boolean) => {
    wantRecordRef.current = false;
    cancelVoiceRef.current = cancelled;
    clearRecordTimer();
    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
    } else {
      setIsRecording(false);
      setRecordingSeconds(0);
    }
  };

  const handleApprovalDecision = async (
    msgId: string,
    approval: PendingApproval,
    decision: ApprovalDecision
  ) => {
    if (approvalBusyId) return;
    setApprovalBusyId(msgId);
    const followUpId = crypto.randomUUID();
    addMessage({
      id: followUpId,
      role: "assistant",
      content: "",
      activeNode: "persist_node",
      isStreaming: true,
    });
    try {
      await resumeApprovalStream(approval.thread_id, approval.checkpoint_id, decision, {
        onNode: (node) => updateMessage(followUpId, (m) => ({ ...m, activeNode: node })),
        onDelta: (chunk) =>
          updateMessage(followUpId, (m) => ({ ...m, content: m.content + chunk })),
        onEventCreated: (ev) =>
          updateMessage(followUpId, (m) => ({ ...m, eventCreated: ev })),
        onCommunicationDraft: (draft) =>
          updateMessage(followUpId, (m) => ({ ...m, communicationDraft: draft })),
        onDone: ({ metrics }) => {
          updateMessage(msgId, (m) => ({
            ...m,
            pendingApproval: m.pendingApproval
              ? { ...m.pendingApproval, resolvedDecision: decision }
              : null,
          }));
          updateMessage(followUpId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            metrics,
          }));
          invalidateScheduleQueries();
        },
        onError: (errMsg) =>
          updateMessage(followUpId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            content: errMsg,
          })),
      });
    } catch (err) {
      updateMessage(followUpId, (m) => ({
        ...m,
        activeNode: null,
        isStreaming: false,
        content: err instanceof Error ? err.message : "操作未能完成，请稍后重试",
      }));
    } finally {
      setApprovalBusyId(null);
    }
  };

  const handleOpenRollover = async () => {
    try {
      const rollover = await fetchTodayRollover();
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content:
          rollover.unfinished_count > 0
            ? `今天还有 ${rollover.unfinished_count} 项未完成，可一键顺延或核销：`
            : "今天的安排全部完成了！",
        rolloverCard: rollover,
      });
      setActiveTab("chat");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "加载提醒失败", "error");
    }
  };

  const handleRolloverAction = async (
    msgId: string,
    eventId: string,
    action: RolloverAction
  ) => {
    setRolloverBusyId(eventId);
    try {
      await applyRolloverAction(eventId, action);
      updateMessage(msgId, (m) => {
        if (!m.rolloverCard) return m;
        const remaining = m.rolloverCard.events.filter((e) => e.id !== eventId);
        return {
          ...m,
          rolloverCard: {
            ...m.rolloverCard,
            unfinished_count: remaining.length,
            events: remaining,
          },
        };
      });
      invalidateScheduleQueries();
    } finally {
      setRolloverBusyId(null);
    }
  };

  const handleCompleteEvent = async (eventId: string) => {
    await applyRolloverAction(eventId, "complete");
    invalidateScheduleQueries();
  };

  const handleOpenBriefing = async (ev: EventRecord) => {
    setActiveTab("chat");
    try {
      const briefing = await triggerEventBriefing(ev.id, false);
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `为你准备好了「${ev.title}」的会前提醒：`,
        briefingCard: briefing,
      });
    } catch (err) {
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: err instanceof Error ? err.message : "暂时无法生成会前提醒，请稍后再试。",
      });
    }
  };

  const handleDraftForEvent = async (ev: EventRecord) => {
    setActiveTab("chat");
    try {
      const draft = await requestCommunicationDraft({
        event_id: ev.id,
        audience: ev.authority_level === "high" ? "导师" : "同事/伙伴",
        scenario: "因日程临时冲突，希望协商微调时间",
        proposed_time: ev.start_time,
      });
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `为你起草了「${ev.title}」的沟通文案（请核对后手动发送）：`,
        communicationDraft: draft,
      });
    } catch (err) {
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: err instanceof Error ? err.message : "暂时无法生成沟通文案，请稍后再试。",
      });
    }
  };

  const handleSubmitReflection = async (payload: {
    summary: string;
    open_issues: string[];
    actual_minutes: number | null;
    category: string;
  }) => {
    if (!reflectTarget) return;
    setReflectBusy(true);
    try {
      await createEventReflection(reflectTarget.id, payload);
      const title = reflectTarget.title;
      setReflectTarget(null);
      invalidateScheduleQueries();
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已保存「${title}」的复盘记录${
          payload.actual_minutes ? `（实际耗时 ${payload.actual_minutes} 分钟）` : ""
        }，后续排期会自动参考。`,
      });
      setActiveTab("chat");
    } finally {
      setReflectBusy(false);
    }
  };

  const handleLaunchSunlogin = async () => {
    if (launchingSunlogin) return;
    setLaunchingSunlogin(true);
    try {
      const res = await launchWhitelistedApp("sunlogin", "用户在手机端发起远程协助");
      addMessage({ id: crypto.randomUUID(), role: "assistant", content: res.message });
      setActiveTab("chat");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "未能打开远程协助应用", "error");
    } finally {
      setLaunchingSunlogin(false);
    }
  };

  const handleGenerateChatReport = async (msgId: string, offset: number) => {
    setReportBusyMsgId(msgId);
    try {
      const rep = await generateWeeklyReport(offset);
      updateMessage(msgId, (m) => ({ ...m, weeklyReportCard: rep }));
      setWeeklyReport(rep);
    } finally {
      setReportBusyMsgId(null);
    }
  };

  const handleApplyChatPlanA = async (msgId: string, proposal: CapacityTradeoffProposal) => {
    setPlanABusyDate(proposal.target_date);
    try {
      const res = await applyCapacityPlanA(proposal.target_date, proposal.plan_a_defer_items);
      const refreshed = await fetchWeeklyAnalytics(0);
      updateMessage(msgId, (m) => ({
        ...m,
        analyticsCard: refreshed,
        communicationDraft: res.communication_draft ?? m.communicationDraft,
      }));
      invalidateScheduleQueries();
    } finally {
      setPlanABusyDate(null);
    }
  };

  const handleGenerateTabReport = async () => {
    setLoadingReport(true);
    try {
      const rep = await generateWeeklyReport(analyticsWeekOffset);
      setWeeklyReport(rep);
    } finally {
      setLoadingReport(false);
    }
  };

  const handleApplyTabPlanA = async (proposal: CapacityTradeoffProposal) => {
    setApplyingPlanA(true);
    try {
      const res = await applyCapacityPlanA(proposal.target_date, proposal.plan_a_defer_items);
      invalidateScheduleQueries();
      if (res.communication_draft) {
        addMessage({
          id: crypto.randomUUID(),
          role: "assistant",
          content: `已按方案 A 顺延 ${res.updated_count} 项低优事项，并为你起草了沟通文案：`,
          communicationDraft: res.communication_draft,
        });
        setActiveTab("chat");
      }
    } finally {
      setApplyingPlanA(false);
    }
  };

  const navItems: Array<{ key: UserTabKey; label: string; icon: typeof MessageCircle }> = [
    { key: "chat", label: "会话助手", icon: MessageCircle },
    { key: "weekly", label: "周计划", icon: CalendarDays },
    { key: "analytics", label: "智能分析", icon: BarChart3 },
    { key: "profile", label: "我的", icon: User },
  ];

  return (
    <div className="flex h-full w-full items-center justify-center overflow-hidden overscroll-none bg-[#EEF0F4]">
      <div className="flex h-full w-full max-w-[460px] flex-col overflow-hidden overscroll-none bg-[#F7F8FA] shadow-2xl shadow-slate-300/60 sm:h-[calc(100%-24px)] sm:rounded-[32px] sm:border sm:border-slate-200/90">
        <div className="min-h-0 flex-1 overflow-hidden">
          {activeTab === "chat" && (
            <UserChatTab
              messages={messages}
              isSending={isSending}
              isRecording={isRecording}
              recordingSeconds={recordingSeconds}
              playingVoiceId={playingVoiceId}
              notifConnected={notifConnected}
              approvalBusyId={approvalBusyId}
              rolloverBusyId={rolloverBusyId}
              reportBusyMsgId={reportBusyMsgId}
              planABusyDate={planABusyDate}
              launchingSunlogin={launchingSunlogin}
              onSendText={handleSendText}
              onStartVoiceRecord={handleStartVoiceRecord}
              onStopVoiceRecord={handleStopVoiceRecord}
              onPrepareVoiceMode={handlePrepareVoiceMode}
              onReleaseVoiceMode={releaseMicStream}
              onPlayVoice={handlePlayVoice}
              onRetryVoice={handleRetryVoice}
              onOpenRollover={handleOpenRollover}
              onApprovalDecision={handleApprovalDecision}
              onRolloverAction={handleRolloverAction}
              onGenerateReport={handleGenerateChatReport}
              onApplyPlanA={handleApplyChatPlanA}
              onLaunchSunlogin={handleLaunchSunlogin}
              onSwitchToWeekly={() => setActiveTab("weekly")}
              icsToken={extractIcsToken(profile?.ics_path)}
            />
          )}

          {activeTab === "weekly" && (
            <Suspense
              fallback={
                <div className="flex h-full items-center justify-center text-slate-400">
                  <Loader2 className="h-5 w-5 animate-spin text-[#2563EB]" />
                </div>
              }
            >
              <UserWeeklyTab
                plan={weeklyPlan}
                monthlyCalendar={monthlyCalendar}
                monthlyLoading={monthlyLoading}
                monthCursor={monthCursor}
                dailyCapacityMinutes={profile?.daily_capacity_minutes ?? 480}
                weekOffset={weekOffset}
                onChangeWeek={setWeekOffset}
                onChangeMonth={(year, month) => setMonthCursor({ year, month })}
                onAddEventViaChat={() => setActiveTab("chat")}
                onCompleteEvent={handleCompleteEvent}
                onOpenBriefing={handleOpenBriefing}
                onOpenReflection={setReflectTarget}
                onDraftForEvent={handleDraftForEvent}
              />
            </Suspense>
          )}

          {activeTab === "analytics" && (
            <Suspense
              fallback={
                <div className="flex h-full items-center justify-center text-slate-400">
                  <Loader2 className="h-5 w-5 animate-spin text-[#2563EB]" />
                </div>
              }
            >
              <UserAnalyticsTab
                username={username}
                events={events}
                analytics={analytics}
                report={weeklyReport}
                weekOffset={analyticsWeekOffset}
                loadingReport={loadingReport}
                applyingPlanA={applyingPlanA}
                onChangeWeek={(offset) => {
                  setAnalyticsWeekOffset(offset);
                  setWeeklyReport(null);
                }}
                onGenerateReport={handleGenerateTabReport}
                onApplyPlanA={handleApplyTabPlanA}
              />
            </Suspense>
          )}

          {activeTab === "profile" && (
            <Suspense
              fallback={
                <div className="flex h-full items-center justify-center text-slate-400">
                  <Loader2 className="h-5 w-5 animate-spin text-[#2563EB]" />
                </div>
              }
            >
              <UserProfileTab
                profile={profile}
                events={events}
                oauthNotice={oauthNotice}
                onDismissOauthNotice={() => setOauthNotice(null)}
                onRefreshProfile={() => refetchProfile()}
                onSavePreferences={async (payload) => {
                  await updateUserProfile(payload);
                  await refetchProfile();
                  queryClient.invalidateQueries({ queryKey: ["weekly-analytics"] });
                }}
                onLaunchSunlogin={handleLaunchSunlogin}
                onOpenReflection={setReflectTarget}
                onLogout={() => {
                  queryClient.clear();
                  clearAuth();
                }}
              />
            </Suspense>
          )}
        </div>

        {/* 清晰舒适的纯白四键底栏（适配手势条安全区） */}
        <nav className="pb-safe-nav relative z-20 grid shrink-0 touch-none select-none grid-cols-4 border-t border-slate-200/80 bg-white px-2 pt-2">
          {navItems.map(({ key, label, icon: Icon }) => {
            const active = activeTab === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setActiveTab(key)}
                className={`flex flex-col items-center gap-0 rounded-xl py-1 text-[11px] font-medium transition ${
                  active ? "text-[#0F766E]" : "text-[#64748B] hover:text-[#0F172A]"
                }`}
              >
                <span
                  className={`flex h-7 w-12 items-center justify-center rounded-full transition ${
                    active ? "bg-teal-50 text-[#0D9488]" : "bg-transparent"
                  }`}
                >
                  <Icon className={`h-[22px] w-[22px] ${active ? "stroke-[2.2]" : "stroke-[1.7]"}`} />
                </span>
                <span className="mt-1 leading-none">{label}</span>
              </button>
            );
          })}
        </nav>

        <ReflectionModal
          event={reflectTarget}
          busy={reflectBusy}
          onSubmit={handleSubmitReflection}
          onClose={() => setReflectTarget(null)}
        />
        <ToastViewport toast={toast} onDismiss={dismissToast} />
      </div>
    </div>
  );
}