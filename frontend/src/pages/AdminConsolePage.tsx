import React, { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  BookOpen,
  Calendar,
  CalendarDays,
  Clock,
  Cpu,
  FileCode2,
  History,
  ImagePlus,
  Loader2,
  LogOut,
  MapPin,
  Mic,
  Moon,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  Terminal,
  Users,
  Volume2,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import {
  applyCapacityPlanA,
  applyRolloverAction,
  bindEventProbeAlias,
  createEventReflection,
  fetchDeviceProbe,
  fetchEventLedger,
  fetchEvents,
  fetchIcsSubscribeInfo,
  fetchTodayRollover,
  fetchTraces,
  fetchWeeklyAnalytics,
  fetchWeeklyPlan,
  generateWeeklyReport,
  launchWhitelistedApp,
  requestCommunicationDraft,
  resumeApprovalStream,
  streamChat,
  subscribeNotifications,
  triggerEventBriefing,
  undoEventVersion,
  uploadVoiceNote,
} from "../api/chat";
import { buildPublicApiUrl } from "../api/config";
import { AdminLoginView } from "../components/AdminLoginView";
import { AdminUsersDrawer } from "../components/AdminUsersDrawer";
import { AnalyticsReportCard } from "../components/AnalyticsReportCard";
import { ApprovalCard } from "../components/ApprovalCard";
import { BriefingCard } from "../components/BriefingCard";
import { DebugDrawer } from "../components/DebugDrawer";
import { DeviceProbeCard } from "../components/DeviceProbeCard";
import { DraftCopyBox } from "../components/DraftCopyBox";
import { KnowledgeRecallCard } from "../components/KnowledgeRecallCard";
import { ReflectionModal } from "../components/ReflectionModal";
import { RolloverCard } from "../components/RolloverCard";
import { ToastViewport, useToast } from "../components/Toast";
import { WeeklyPlanCard } from "../components/WeeklyPlanCard";
import { WorkspaceEvidenceModal } from "../components/WorkspaceEvidenceModal";
import { useAppStore } from "../store/useAppStore";
import { navigateTo } from "./navigation";
import type {
  ApprovalDecision,
  BriefingCardPayload,
  CapacityTradeoffProposal,
  DeviceProbePayload,
  EventRecord,
  LedgerHistoryResponse,
  PendingApproval,
  RolloverAction,
  RolloverPayload,
} from "../types";

const NODE_LABELS: Record<string, string> = {
  dedup_node: "SHA-256 入口幂等防重检查...",
  route_node: "前置噪音剪枝与意图分流...",
  query_node: "经 calendar-ledger-mcp 查询周计划...",
  workspace_query_node: "查询租户 GitHub 绑定状态与 Commit 记录...",
  knowledge_recall_node: "经 knowledge-mcp 检索 pgvector 历史复盘...",
  device_probe_node: "经 device-probe-mcp 执行只读巡检/白名单校验...",
  analytics_node: "计算个人容量负载、工时校准与周报草稿...",
  parse_node: "锚定周历 + 多模态解析中...",
  validate_node: "Pydantic 双层语义校验中...",
  guard_and_conflict_node: "Scope Guard 门禁 + 冲突/DAG/容量超载检测...",
  approval_node: "等待人工审批恢复...",
  persist_node: "写入事件主表与承诺账本...",
  reply_node: "生成回复、沟通草稿与 Trace...",
};

const AUTHORITY_BADGE: Record<string, { label: string; cls: string }> = {
  high: { label: "高权威", cls: "bg-rose-100 text-rose-700" },
  medium: { label: "常规", cls: "bg-blue-100 text-blue-700" },
  low: { label: "低优", cls: "bg-slate-100 text-slate-600" },
};

function formatDateTime(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function AdminConsolePage() {
  const queryClient = useQueryClient();

  const token = useAppStore((s) => s.adminToken);
  const adminUsername = useAppStore((s) => s.adminUsername);
  const messages = useAppStore((s) => s.adminMessages);
  const showEventsDrawer = useAppStore((s) => s.showEventsDrawer);
  const showDebugDrawer = useAppStore((s) => s.showDebugDrawer);
  const notifConnected = useAppStore((s) => s.adminNotifConnected);
  const addMessage = useAppStore((s) => s.addAdminMessage);
  const updateMessage = useAppStore((s) => s.updateAdminMessage);
  const setShowEventsDrawer = useAppStore((s) => s.setShowEventsDrawer);
  const setShowDebugDrawer = useAppStore((s) => s.setShowDebugDrawer);
  const setNotifConnected = useAppStore((s) => s.setAdminNotifConnected);
  const clearAdminAuth = useAppStore((s) => s.clearAdminAuth);
  const [showUsersDrawer, setShowUsersDrawer] = useState(false);
  const { toast, showToast, dismissToast } = useToast();

  const [inputText, setInputText] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);

  const [isRecording, setIsRecording] = useState(false);
  const [playingVoiceId, setPlayingVoiceId] = useState<string | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const recordStartRef = useRef<number>(0);
  const audioPlayerRef = useRef<HTMLAudioElement | null>(null);
  const voiceJobToMsgRef = useRef<Map<string, string>>(new Map());
  const pendingVoiceResultsRef = useRef<
    Map<string, { status: string; transcript: string; errorMessage: string }>
  >(new Map());

  const [activeLedger, setActiveLedger] = useState<LedgerHistoryResponse | null>(null);
  const [ledgerBusy, setLedgerBusy] = useState(false);
  const [approvalBusyId, setApprovalBusyId] = useState<string | null>(null);
  const [rolloverBusyId, setRolloverBusyId] = useState<string | null>(null);

  const [reflectTarget, setReflectTarget] = useState<EventRecord | null>(null);
  const [reflectBusy, setReflectBusy] = useState(false);
  const [evidenceTarget, setEvidenceTarget] = useState<EventRecord | null>(null);
  const [briefingBusyId, setBriefingBusyId] = useState<string | null>(null);
  const [launchingSunlogin, setLaunchingSunlogin] = useState(false);
  const [reportBusyMsgId, setReportBusyMsgId] = useState<string | null>(null);
  const [planABusyDate, setPlanABusyDate] = useState<string | null>(null);

  useEffect(() => {
    setActiveLedger(null);
    setReflectTarget(null);
    setEvidenceTarget(null);
    setShowUsersDrawer(false);
    voiceJobToMsgRef.current.clear();
    pendingVoiceResultsRef.current.clear();
  }, [token, adminUsername]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const { data: events = [], refetch: refetchEvents } = useQuery({
    queryKey: ["admin-events", adminUsername],
    queryFn: fetchEvents,
    enabled: Boolean(token),
  });

  const {
    data: traces = [],
    isFetching: tracesLoading,
    refetch: refetchTraces,
  } = useQuery({
    queryKey: ["admin-traces", adminUsername],
    queryFn: fetchTraces,
    enabled: Boolean(token) && showDebugDrawer,
  });

  const dispatchAssistantTurn = async (textToSend: string, imageFile: File | null) => {
    const assistantMsgId = crypto.randomUUID();
    addMessage({
      id: assistantMsgId,
      role: "assistant",
      content: "",
      activeNode: "dedup_node",
      isStreaming: true,
    });
    setIsSending(true);

    try {
      await streamChat(textToSend, imageFile, {
        onNode: (node) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, activeNode: node }));
        },
        onDelta: (chunk) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            content: m.content + chunk,
          }));
        },
        onEventCreated: (event) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, eventCreated: event }));
          queryClient.invalidateQueries({ queryKey: ["admin-events"] });
        },
        onWeeklyPlan: (plan) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, weeklyPlan: plan }));
        },
        onKnowledgeRecalled: (items) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, recalledKnowledge: items }));
        },
        onDeviceProbe: (probe) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, deviceProbe: probe }));
        },
        onAnalyticsCard: (analytics) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, analyticsCard: analytics }));
        },
        onWeeklyReportCard: (report) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, weeklyReportCard: report }));
        },
        onCommunicationDraft: (draft) => {
          updateMessage(assistantMsgId, (m) => ({ ...m, communicationDraft: draft }));
        },
        onApprovalRequired: (approval) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            content:
              m.content || "流程已安全挂起（PostgreSQL Checkpointer），请确认下方审批卡：",
            pendingApproval: approval,
          }));
        },
        onDone: ({ metrics }) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            metrics,
          }));
          queryClient.invalidateQueries({ queryKey: ["admin-traces"] });
        },
        onError: (errMsg) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            error: errMsg,
            content: m.content || `执行出错：${errMsg}`,
          }));
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "网络请求失败";
      updateMessage(assistantMsgId, (m) => ({
        ...m,
        activeNode: null,
        isStreaming: false,
        error: msg,
        content: `请求失败：${msg}`,
      }));
    } finally {
      setIsSending(false);
    }
  };

  const applyVoiceTranscriptRef = useRef<
    (jobId: string, status: string, transcript: string, errorMessage: string) => void
  >(() => {});

  applyVoiceTranscriptRef.current = (jobId, status, transcript, errorMessage) => {
    const msgId = voiceJobToMsgRef.current.get(jobId);
    if (!msgId) {
      pendingVoiceResultsRef.current.set(jobId, { status, transcript, errorMessage });
      return;
    }
    voiceJobToMsgRef.current.delete(jobId);

    if (status === "completed" && transcript) {
      updateMessage(msgId, (m) => ({
        ...m,
        content: transcript,
        voiceNote: m.voiceNote
          ? { ...m.voiceNote, status: "done", transcript }
          : null,
      }));
      void dispatchAssistantTurn(transcript, null);
    } else {
      updateMessage(msgId, (m) => ({
        ...m,
        voiceNote: m.voiceNote
          ? {
              ...m.voiceNote,
              status: "failed",
              error: errorMessage || "语音识别失败，请重试",
            }
          : null,
      }));
    }
  };

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    subscribeNotifications(controller.signal, setNotifConnected, (notif) => {
      if (notif.event_type === "rollover" && notif.payload) {
        const rolloverPayload = notif.payload as unknown as RolloverPayload;
        addMessage({
          id: crypto.randomUUID(),
          role: "assistant",
          content: `🌙 ${notif.title}\n${notif.body}`,
          rolloverCard: rolloverPayload,
        });
      } else if (notif.event_type === "briefing" && notif.payload) {
        const briefingPayload = notif.payload as unknown as BriefingCardPayload;
        addMessage({
          id: crypto.randomUUID(),
          role: "assistant",
          content: `📋 ${notif.title}`,
          briefingCard: briefingPayload,
        });
      } else if (notif.event_type === "voice_transcribed" && notif.payload) {
        const jobId = String(notif.payload.job_id ?? "");
        const status = String(notif.payload.status ?? "");
        const transcript = String(notif.payload.transcript ?? "").trim();
        const errorMessage = String(notif.payload.error_message ?? notif.body ?? "");
        if (jobId) {
          applyVoiceTranscriptRef.current(jobId, status, transcript, errorMessage);
        }
      } else {
        const attachedProbe = notif.payload?.device_probe as DeviceProbePayload | undefined;
        addMessage({
          id: crypto.randomUUID(),
          role: "assistant",
          content: `🔔 ${notif.title}\n${notif.body}`,
          deviceProbe: attachedProbe ?? null,
        });
      }
      queryClient.invalidateQueries({ queryKey: ["admin-events"] });
    });
    return () => controller.abort();
  }, [token, setNotifConnected, addMessage, queryClient]);

  if (!token) {
    return <AdminLoginView />;
  }

  const handleSelectImage = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setSelectedImage(file);
    setImagePreview(URL.createObjectURL(file));
  };

  const clearSelectedImage = () => {
    setSelectedImage(null);
    setImagePreview(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const handlePlayVoice = (msgId: string, audioUrl?: string) => {
    if (!audioUrl) return;
    if (playingVoiceId === msgId && audioPlayerRef.current) {
      audioPlayerRef.current.pause();
      audioPlayerRef.current.currentTime = 0;
      setPlayingVoiceId(null);
      return;
    }
    if (audioPlayerRef.current) {
      audioPlayerRef.current.pause();
    }
    const audio = new Audio(audioUrl);
    audioPlayerRef.current = audio;
    setPlayingVoiceId(msgId);
    audio.onended = () => setPlayingVoiceId(null);
    audio.onerror = () => setPlayingVoiceId(null);
    void audio.play().catch(() => setPlayingVoiceId(null));
  };

  const handleToggleVoiceRecord = async () => {
    if (isRecording && mediaRecorderRef.current) {
      mediaRecorderRef.current.stop();
      setIsRecording(false);
      return;
    }

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      showToast("当前浏览器环境不支持麦克风录音，请使用新版 Chrome / Edge / Safari。", "warning");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      audioChunksRef.current = [];
      recordStartRef.current = Date.now();

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) {
          audioChunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const audioBlob = new Blob(audioChunksRef.current, {
          type: recorder.mimeType || "audio/webm",
        });
        if (audioBlob.size === 0) return;

        const durationSeconds = Math.max(
          1,
          Math.round((Date.now() - recordStartRef.current) / 1000)
        );
        const audioUrl = URL.createObjectURL(audioBlob);
        const voiceMsgId = crypto.randomUUID();

        addMessage({
          id: voiceMsgId,
          role: "user",
          content: "",
          voiceNote: {
            durationSeconds,
            audioUrl,
            status: "processing",
          },
        });

        try {
          const job = await uploadVoiceNote(audioBlob, "voice.webm", "chat");
          voiceJobToMsgRef.current.set(job.id, voiceMsgId);
          updateMessage(voiceMsgId, (m) => ({
            ...m,
            voiceNote: m.voiceNote ? { ...m.voiceNote, jobId: job.id } : null,
          }));
          const earlyResult = pendingVoiceResultsRef.current.get(job.id);
          if (earlyResult) {
            pendingVoiceResultsRef.current.delete(job.id);
            applyVoiceTranscriptRef.current(
              job.id,
              earlyResult.status,
              earlyResult.transcript,
              earlyResult.errorMessage
            );
          }
        } catch (err) {
          const msg = err instanceof Error ? err.message : "语音上传失败";
          updateMessage(voiceMsgId, (m) => ({
            ...m,
            voiceNote: m.voiceNote
              ? { ...m.voiceNote, status: "failed", error: msg }
              : null,
          }));
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setIsRecording(true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "无法访问麦克风，请检查浏览器权限。", "error");
    }
  };

  const handleOpenAnalytics = async () => {
    try {
      const analytics = await fetchWeeklyAnalytics(0);
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已完成 ${analytics.week_start} ~ ${analytics.week_end} 个人容量负载与工时校准分析（超载 ${analytics.overloaded_days_count} 天）：`,
        analyticsCard: analytics,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "加载智能分析失败", "error");
    }
  };

  const handleGenerateWeeklyReport = async (msgId: string, weekOffset: number) => {
    setReportBusyMsgId(msgId);
    try {
      const report = await generateWeeklyReport(weekOffset);
      updateMessage(msgId, (m) => ({ ...m, weeklyReportCard: report }));
    } catch (err) {
      showToast(err instanceof Error ? err.message : "生成周报草稿失败", "error");
    } finally {
      setReportBusyMsgId(null);
    }
  };

  const handleApplyPlanA = async (msgId: string, proposal: CapacityTradeoffProposal) => {
    setPlanABusyDate(proposal.target_date);
    try {
      const result = await applyCapacityPlanA(
        proposal.target_date,
        proposal.plan_a_defer_items
      );
      const refreshed = await fetchWeeklyAnalytics(0);
      updateMessage(msgId, (m) => ({
        ...m,
        analyticsCard: refreshed,
        communicationDraft: result.communication_draft ?? m.communicationDraft,
      }));
      queryClient.invalidateQueries({ queryKey: ["admin-events"] });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "执行方案 A 失败", "error");
    } finally {
      setPlanABusyDate(null);
    }
  };

  const handleOpenDeviceProbe = async () => {
    try {
      const probe = await fetchDeviceProbe();
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: "已完成跨设备只读状态巡检：",
        deviceProbe: probe,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "设备巡检失败", "error");
    }
  };

  const handleLaunchSunlogin = async () => {
    if (launchingSunlogin) return;
    setLaunchingSunlogin(true);
    try {
      const res = await launchWhitelistedApp("sunlogin", "用户在 PWA 巡检卡片点击远程协助");
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: res.message,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "启动失败", "error");
    } finally {
      setLaunchingSunlogin(false);
    }
  };

  const handleBindProbeAlias = async (ev: EventRecord) => {
    const input = window.prompt(
      `为「${ev.title}」绑定设备日志别名（需在 backend/.env 的 DEVICE_EXPERIMENT_LOGS 中注册，留空则解绑）：`,
      ev.probe_log_alias ?? ""
    );
    if (input === null) return;
    try {
      await bindEventProbeAlias(ev.id, input.trim() || null);
      await queryClient.invalidateQueries({ queryKey: ["admin-events"] });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "绑定失败", "error");
    }
  };

  const handleCopyIcs = async () => {
    try {
      const info = await fetchIcsSubscribeInfo();
      const fullUrl = buildPublicApiUrl(info.ics_path);
      await navigator.clipboard.writeText(fullUrl);
      showToast(`已复制日历订阅地址（${info.note}）`, "success", 4500);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "复制日历订阅链接失败", "error");
    }
  };

  const handleOpenWeeklyPlan = async (weekOffset = 0) => {
    try {
      const plan = await fetchWeeklyPlan(weekOffset);
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已为你展开 ${plan.week_start} ~ ${plan.week_end} 周计划图谱（共 ${plan.total_events} 项排期）：`,
        weeklyPlan: plan,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "加载周计划失败", "error");
    }
  };

  const handleSwitchWeekInCard = async (msgId: string, newOffset: number) => {
    try {
      const plan = await fetchWeeklyPlan(newOffset);
      updateMessage(msgId, (m) => ({ ...m, weeklyPlan: plan }));
    } catch (err) {
      showToast(err instanceof Error ? err.message : "切换周计划失败", "error");
    }
  };

  const handleCompleteFromWeekly = async (
    msgId: string,
    weekOffset: number,
    eventId: string
  ) => {
    try {
      await applyRolloverAction(eventId, "complete");
      const refreshed = await fetchWeeklyPlan(weekOffset);
      updateMessage(msgId, (m) => ({ ...m, weeklyPlan: refreshed }));
      queryClient.invalidateQueries({ queryKey: ["admin-events"] });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "核销完成失败", "error");
    }
  };

  const handleGenerateDraftForEvent = async (ev: EventRecord) => {
    try {
      const audience = ev.authority_level === "high" ? "导师" : "同事/伙伴";
      const draft = await requestCommunicationDraft({
        event_id: ev.id,
        audience,
        scenario: "因个人日程临时冲突，希望协商微调时间",
        proposed_time: ev.start_time,
      });
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已为「${ev.title}」起草建议沟通文案（仅草稿，请人工核对后手动发送）：`,
        communicationDraft: draft,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "生成沟通草稿失败", "error");
    }
  };

  const handleTriggerBriefing = async (ev: EventRecord) => {
    setBriefingBusyId(ev.id);
    try {
      const briefing = await triggerEventBriefing(ev.id, false);
      setShowEventsDrawer(false);
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已为你汇总「${ev.title}」的会前作战简报（融合复盘记忆 + 工作区 Commit/文档 + 账本轨迹）：`,
        briefingCard: briefing,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "生成会前简报失败", "error");
    } finally {
      setBriefingBusyId(null);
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
      await queryClient.invalidateQueries({ queryKey: ["admin-events"] });
      addMessage({
        id: crypto.randomUUID(),
        role: "assistant",
        content: `已将「${title}」的复盘感悟与实际耗时（${payload.actual_minutes ?? "未填"}m）存入知识库，后续提问或会前简报将自动召回。`,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "保存复盘失败", "error");
    } finally {
      setReflectBusy(false);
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
            ? `今日尚有 ${rollover.unfinished_count} 项未完成，可一键顺延明天或核销：`
            : "今日所有日程均已勾掉，无需结转！",
        rolloverCard: rollover,
      });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "加载今日结转列表失败", "error");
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
      queryClient.invalidateQueries({ queryKey: ["admin-events"] });
    } catch (err) {
      showToast(err instanceof Error ? err.message : "结转操作失败", "error");
    } finally {
      setRolloverBusyId(null);
    }
  };

  const handleOpenLedger = async (eventId: string) => {
    setLedgerBusy(true);
    try {
      const history = await fetchEventLedger(eventId);
      setActiveLedger(history);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "加载账本历史失败", "error");
    } finally {
      setLedgerBusy(false);
    }
  };

  const handleUndo = async (eventId: string) => {
    setLedgerBusy(true);
    try {
      await undoEventVersion(eventId);
      await queryClient.invalidateQueries({ queryKey: ["admin-events"] });
      const history = await fetchEventLedger(eventId);
      setActiveLedger(history);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "回滚失败", "error");
    } finally {
      setLedgerBusy(false);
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
        onNode: (node) => {
          updateMessage(followUpId, (m) => ({ ...m, activeNode: node }));
        },
        onDelta: (chunk) => {
          updateMessage(followUpId, (m) => ({ ...m, content: m.content + chunk }));
        },
        onEventCreated: (event) => {
          updateMessage(followUpId, (m) => ({ ...m, eventCreated: event }));
          queryClient.invalidateQueries({ queryKey: ["admin-events"] });
        },
        onCommunicationDraft: (draft) => {
          updateMessage(followUpId, (m) => ({ ...m, communicationDraft: draft }));
        },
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
          queryClient.invalidateQueries({ queryKey: ["admin-events"] });
          queryClient.invalidateQueries({ queryKey: ["admin-traces"] });
        },
        onError: (errMsg) => {
          updateMessage(followUpId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            error: errMsg,
            content: `审批恢复失败：${errMsg}`,
          }));
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "审批提交失败";
      updateMessage(followUpId, (m) => ({
        ...m,
        activeNode: null,
        isStreaming: false,
        error: msg,
        content: `审批被拦截：${msg}`,
      }));
    } finally {
      setApprovalBusyId(null);
    }
  };

  const handleSend = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = inputText.trim();
    if ((!trimmed && !selectedImage) || isSending) return;

    const currentFile = selectedImage;
    const currentPreview = imagePreview;

    addMessage({
      id: crypto.randomUUID(),
      role: "user",
      content: trimmed || "（发送了一张图片）",
      imagePreviewUrl: currentPreview ?? undefined,
    });

    setInputText("");
    setSelectedImage(null);
    setImagePreview(null);
    if (fileInputRef.current) fileInputRef.current.value = "";

    await dispatchAssistantTurn(trimmed, currentFile);
  };

  return (
    <div className="flex h-full flex-col overflow-hidden overscroll-none bg-slate-50">
      <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 bg-white/85 px-4 py-3 backdrop-blur-md">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-slate-900 to-blue-600 text-white shadow-sm">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-sm font-semibold text-slate-900">懂事助手 · 调试后台</h1>
            <p className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span>/admin · V4 开发者调试与系统监控视图</span>
              <span
                className={`inline-flex items-center gap-0.5 ${
                  notifConnected ? "text-emerald-600" : "text-amber-600"
                }`}
                title="主动推送 SSE 频道状态"
              >
                {notifConnected ? (
                  <Wifi className="h-3 w-3" />
                ) : (
                  <WifiOff className="h-3 w-3" />
                )}
              </span>
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => navigateTo("/")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-50"
          >
            用户端
          </button>
          <button
            type="button"
            onClick={handleOpenAnalytics}
            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition hover:bg-emerald-100"
          >
            <BarChart3 className="h-3.5 w-3.5" />
            分析/周报
          </button>
          <button
            type="button"
            onClick={handleOpenDeviceProbe}
            className="inline-flex items-center gap-1 rounded-lg border border-sky-200 bg-sky-50 px-2.5 py-1.5 text-xs font-medium text-sky-700 shadow-sm transition hover:bg-sky-100"
          >
            <Cpu className="h-3.5 w-3.5" />
            设备巡检
          </button>
          <button
            type="button"
            onClick={() => handleOpenWeeklyPlan(0)}
            className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-medium text-blue-700 shadow-sm transition hover:bg-blue-100"
          >
            <CalendarDays className="h-3.5 w-3.5" />
            周计划
          </button>
          <button
            type="button"
            onClick={handleOpenRollover}
            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 shadow-sm transition hover:bg-indigo-100"
          >
            <Moon className="h-3.5 w-3.5" />
            结转
          </button>
          <button
            type="button"
            onClick={() => {
              setShowDebugDrawer(true);
              refetchTraces();
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-white shadow-sm transition hover:bg-slate-800"
          >
            <Activity className="h-3.5 w-3.5 text-sky-400" />
            调试
          </button>
          <button
            type="button"
            onClick={() => {
              refetchEvents();
              setShowEventsDrawer(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 shadow-sm transition hover:bg-slate-50"
          >
            <Calendar className="h-3.5 w-3.5 text-blue-600" />
            账本 ({events.length})
          </button>
          <button
            type="button"
            onClick={() => setShowUsersDrawer(true)}
            className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 shadow-sm transition hover:bg-indigo-100"
          >
            <Users className="h-3.5 w-3.5" />
            人员管理
          </button>
          <button
            type="button"
            onClick={() => {
              queryClient.clear();
              clearAdminAuth();
            }}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
            title="退出管理员后台"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <main className="scroll-area-touch mx-auto flex w-full max-w-4xl flex-1 flex-col gap-4 overflow-y-auto px-4 py-5">
        {messages.map((msg) => {
          const authBadge = msg.eventCreated
            ? AUTHORITY_BADGE[msg.eventCreated.authority_level] ?? AUTHORITY_BADGE.medium
            : null;
          const isWideCard = Boolean(
            msg.weeklyPlan || msg.analyticsCard || msg.weeklyReportCard
          );
          const voice = msg.voiceNote;
          const isPlaying = playingVoiceId === msg.id;

          return (
            <div
              key={msg.id}
              className={`flex ${
                msg.role === "user" ? "justify-end" : "justify-start"
              }`}
            >
              {voice ? (
                <div className="flex max-w-[82%] flex-col items-end gap-1.5">
                  <button
                    type="button"
                    onClick={() => handlePlayVoice(msg.id, voice.audioUrl)}
                    style={{
                      width: `${Math.min(220, 108 + voice.durationSeconds * 8)}px`,
                    }}
                    className="flex items-center justify-end gap-2 rounded-2xl bg-emerald-600 px-3.5 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-emerald-700"
                    title="点击播放语音"
                  >
                    <span className="text-xs">{voice.durationSeconds}&Prime;</span>
                    <Volume2
                      className={`h-4 w-4 ${isPlaying ? "animate-pulse" : ""}`}
                    />
                  </button>

                  <div className="max-w-full rounded-xl border border-slate-200/80 bg-white px-3 py-1.5 text-xs text-slate-700 shadow-sm">
                    {voice.status === "processing" ? (
                      <span className="inline-flex items-center gap-1.5 text-slate-400">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        处理中...
                      </span>
                    ) : voice.status === "failed" ? (
                      <span className="text-rose-600">
                        {voice.error || "语音识别失败"}
                      </span>
                    ) : (
                      <span className="whitespace-pre-wrap break-words">
                        {voice.transcript}
                      </span>
                    )}
                  </div>
                </div>
              ) : (
                <div
                  className={`${
                    isWideCard ? "w-full max-w-full" : "max-w-[85%]"
                  } rounded-2xl px-4 py-3 text-sm leading-relaxed shadow-sm ${
                    msg.role === "user"
                      ? "bg-slate-900 text-white"
                      : "border border-slate-200/80 bg-white text-slate-800"
                  }`}
                >
                  {msg.imagePreviewUrl && (
                    <img
                      src={msg.imagePreviewUrl}
                      alt="上传预览"
                      className="mb-2 max-h-52 rounded-xl object-cover"
                    />
                  )}

                  {msg.activeNode && (
                    <div className="mb-2 inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-medium text-blue-700">
                      <Loader2 className="h-3 w-3 animate-spin" />
                      {NODE_LABELS[msg.activeNode] ?? msg.activeNode}
                    </div>
                  )}

                  <div className="whitespace-pre-wrap break-words">{msg.content}</div>

                  {msg.pendingApproval && (
                    <ApprovalCard
                      approval={msg.pendingApproval}
                      busy={approvalBusyId === msg.id}
                      onDecide={(decision) =>
                        handleApprovalDecision(msg.id, msg.pendingApproval!, decision)
                      }
                    />
                  )}

                  {msg.weeklyPlan && (
                    <WeeklyPlanCard
                      plan={msg.weeklyPlan}
                      onChangeWeek={(offset) => handleSwitchWeekInCard(msg.id, offset)}
                      onCompleteEvent={(eventId) =>
                        handleCompleteFromWeekly(msg.id, msg.weeklyPlan!.week_offset, eventId)
                      }
                      onGenerateDraft={handleGenerateDraftForEvent}
                      onCopyIcs={handleCopyIcs}
                    />
                  )}

                  {(msg.analyticsCard || msg.weeklyReportCard) && (
                    <AnalyticsReportCard
                      analytics={msg.analyticsCard}
                      report={msg.weeklyReportCard}
                      reportLoading={reportBusyMsgId === msg.id}
                      planABusyDate={planABusyDate}
                      onGenerateReport={(offset) =>
                        handleGenerateWeeklyReport(msg.id, offset)
                      }
                      onApplyPlanA={(proposal) => handleApplyPlanA(msg.id, proposal)}
                    />
                  )}

                  {msg.recalledKnowledge && msg.recalledKnowledge.length > 0 && (
                    <KnowledgeRecallCard items={msg.recalledKnowledge} />
                  )}

                  {msg.briefingCard && <BriefingCard briefing={msg.briefingCard} />}

                  {msg.deviceProbe && (
                    <DeviceProbeCard
                      probe={msg.deviceProbe}
                      launching={launchingSunlogin}
                      onLaunchSunlogin={handleLaunchSunlogin}
                    />
                  )}

                  {msg.rolloverCard && (
                    <RolloverCard
                      date={msg.rolloverCard.date}
                      events={msg.rolloverCard.events}
                      busyId={rolloverBusyId}
                      onAction={(eventId, action) =>
                        handleRolloverAction(msg.id, eventId, action)
                      }
                    />
                  )}

                  {msg.communicationDraft && (
                    <DraftCopyBox
                      audience={msg.communicationDraft.audience}
                      draftText={msg.communicationDraft.draft_text}
                    />
                  )}

                  {msg.eventCreated && (
                    <div className="mt-3 rounded-xl border border-blue-100 bg-blue-50/60 p-3 text-xs text-slate-700">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="font-semibold text-blue-900">
                          {msg.eventCreated.title}
                        </span>
                        <div className="flex shrink-0 items-center gap-1">
                          {authBadge && (
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${authBadge.cls}`}
                            >
                              {authBadge.label} · v{msg.eventCreated.version}
                            </span>
                          )}
                          {msg.eventCreated.is_hard_ddl && (
                            <span className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                              <ShieldAlert className="h-2.5 w-2.5" />
                              硬DDL
                            </span>
                          )}
                        </div>
                      </div>
                      {msg.eventCreated.start_time && (
                        <div className="mt-1 flex items-center gap-1 text-slate-600">
                          <Clock className="h-3 w-3" />
                          <span>
                            {formatDateTime(msg.eventCreated.start_time)}
                            {msg.eventCreated.end_time
                              ? ` ~ ${formatDateTime(msg.eventCreated.end_time)}`
                              : ""}
                            {` · 预估 ${msg.eventCreated.estimated_minutes}m`}
                          </span>
                        </div>
                      )}
                      {msg.eventCreated.location && (
                        <div className="mt-0.5 flex items-center gap-1 text-slate-600">
                          <MapPin className="h-3 w-3" />
                          <span>{msg.eventCreated.location}</span>
                        </div>
                      )}
                      {msg.eventCreated.image_url && (
                        <img
                          src={msg.eventCreated.image_url}
                          alt={msg.eventCreated.title}
                          className="mt-2 max-h-36 rounded-lg object-cover"
                        />
                      )}
                    </div>
                  )}

                  {msg.metrics && (
                    <div className="mt-2 border-t border-slate-100 pt-1.5 text-[11px] text-slate-400">
                      {msg.metrics.dedup_hit ? (
                        <span className="font-medium text-emerald-600">
                          防重短路命中 · 0 Tokens
                        </span>
                      ) : (
                        <span>
                          节点：{msg.metrics.executed_nodes.join(" → ")} · 自纠：
                          {msg.metrics.retry_count ?? 0} 轮 · MCP：
                          {msg.metrics.mcp_calls?.length ?? 0} 次 · Tokens：
                          {msg.metrics.total_tokens}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
        <div ref={bottomRef} />
      </main>

      <footer className="border-t border-slate-200/80 bg-white px-3 py-3">
        <form
          onSubmit={handleSend}
          className="mx-auto flex w-full max-w-4xl flex-col gap-2"
        >
          {imagePreview && (
            <div className="relative inline-flex w-fit items-center rounded-xl border border-slate-200 bg-slate-50 p-1.5">
              <img
                src={imagePreview}
                alt="待发送图片"
                className="h-16 w-16 rounded-lg object-cover"
              />
              <button
                type="button"
                onClick={clearSelectedImage}
                className="absolute -right-2 -top-2 flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-white shadow"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          )}

          <div className="flex items-end gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              onChange={handleSelectImage}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-600 transition hover:bg-slate-100"
              title="上传日程截图"
            >
              <ImagePlus className="h-5 w-5" />
            </button>

            <button
              type="button"
              onClick={handleToggleVoiceRecord}
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border transition ${
                isRecording
                  ? "animate-pulse border-rose-400 bg-rose-600 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
              }`}
              title={isRecording ? "点击结束录音并直接发送" : "点击录音"}
            >
              {isRecording ? <Square className="h-4 w-4" /> : <Mic className="h-5 w-5" />}
            </button>

            <textarea
              rows={1}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              placeholder="输入日程想法、问「分析本周负载」「生成本周周报」「今天的日程」「查一下GPU进度」，或录音/发图..."
              className="max-h-32 min-h-[44px] flex-1 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm outline-none transition focus:border-blue-500 focus:bg-white"
            />

            <button
              type="submit"
              disabled={isSending || (!inputText.trim() && !selectedImage)}
              className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-900 text-white transition hover:bg-blue-600 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {isSending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
            </button>
          </div>
        </form>
      </footer>

      {showEventsDrawer && (
        <div className="fixed inset-0 z-20 flex justify-end bg-slate-900/30 backdrop-blur-[1px]">
          <div className="flex h-full w-full max-w-sm flex-col bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
              <h2 className="text-sm font-semibold text-slate-900">
                承诺账本（{events.length}）
              </h2>
              <button
                type="button"
                onClick={() => {
                  setShowEventsDrawer(false);
                  setActiveLedger(null);
                }}
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 space-y-2.5 overflow-y-auto p-4">
              {events.length === 0 ? (
                <p className="py-10 text-center text-xs text-slate-400">
                  暂无日程记录，在左侧发送一条试试吧
                </p>
              ) : (
                events.map((ev) => {
                  const badge =
                    AUTHORITY_BADGE[ev.authority_level] ?? AUTHORITY_BADGE.medium;
                  const isLedgerOpen = activeLedger?.event_id === ev.id;
                  const isBlocked = ev.status === "blocked";
                  const isCancelled = ev.status === "cancelled";
                  const isDone = ev.status === "done";
                  return (
                    <div
                      key={ev.id}
                      className={`rounded-xl border p-3 text-xs ${
                        isBlocked
                          ? "border-rose-300 bg-rose-50/70"
                          : isDone
                          ? "border-emerald-200 bg-emerald-50/50"
                          : isCancelled
                          ? "border-slate-200 bg-slate-50 opacity-60"
                          : "border-slate-200"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`font-semibold ${
                            isBlocked
                              ? "text-rose-800"
                              : isDone || isCancelled
                              ? "text-slate-500 line-through"
                              : "text-slate-900"
                          }`}
                        >
                          {isBlocked ? "● [阻塞] " : isDone ? "✓ " : ""}
                          {ev.title}
                        </span>
                        <span
                          className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${badge.cls}`}
                        >
                          {badge.label} · v{ev.version}
                        </span>
                      </div>
                      {ev.start_time && (
                        <div className="mt-1 text-slate-600">
                          时间：{formatDateTime(ev.start_time)}
                          {ev.end_time ? ` ~ ${formatDateTime(ev.end_time)}` : ""}
                        </div>
                      )}
                      {ev.actual_minutes !== null && (
                        <div className="mt-0.5 text-[11px] text-violet-700">
                          工时：预估 {ev.estimated_minutes}m / 实际 {ev.actual_minutes}m
                        </div>
                      )}
                      {ev.probe_log_alias && (
                        <div className="mt-0.5 text-[11px] text-sky-700">
                          绑定巡检日志：{ev.probe_log_alias}
                        </div>
                      )}
                      {ev.location && (
                        <div className="mt-0.5 text-slate-500">
                          地点：{ev.location}
                        </div>
                      )}
                      {ev.image_url && (
                        <img
                          src={ev.image_url}
                          alt={ev.title}
                          className="mt-2 max-h-28 rounded-lg object-cover"
                        />
                      )}

                      <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2">
                        <button
                          type="button"
                          onClick={() => setReflectTarget(ev)}
                          className="inline-flex items-center gap-1 rounded-md border border-violet-200 bg-violet-50 px-2 py-1 text-[11px] font-medium text-violet-700 hover:bg-violet-100"
                        >
                          <BookOpen className="h-3 w-3" />
                          复盘
                        </button>
                        <button
                          type="button"
                          onClick={() => setEvidenceTarget(ev)}
                          className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
                        >
                          <FileCode2 className="h-3 w-3" />
                          关联代码
                        </button>
                        <button
                          type="button"
                          onClick={() => handleTriggerBriefing(ev)}
                          disabled={briefingBusyId === ev.id}
                          className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50"
                        >
                          {briefingBusyId === ev.id ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Sparkles className="h-3 w-3" />
                          )}
                          会前简报
                        </button>
                        <button
                          type="button"
                          onClick={() => handleBindProbeAlias(ev)}
                          className="inline-flex items-center gap-1 rounded-md border border-sky-200 bg-sky-50 px-2 py-1 text-[11px] font-medium text-sky-700 hover:bg-sky-100"
                        >
                          <Terminal className="h-3 w-3" />
                          绑定日志
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            isLedgerOpen
                              ? setActiveLedger(null)
                              : handleOpenLedger(ev.id)
                          }
                          disabled={ledgerBusy}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                        >
                          <History className="h-3 w-3" />
                          {isLedgerOpen ? "收起轨迹" : "版本轨迹"}
                        </button>
                        {ev.version > 1 && (
                          <button
                            type="button"
                            onClick={() => handleUndo(ev.id)}
                            disabled={ledgerBusy}
                            className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800 hover:bg-amber-100"
                          >
                            <RotateCcw className="h-3 w-3" />
                            回滚上一版
                          </button>
                        )}
                      </div>

                      {isLedgerOpen && activeLedger && (
                        <div className="mt-2 space-y-1.5 rounded-lg bg-slate-50 p-2 text-[11px]">
                          {activeLedger.versions.map((ver) => (
                            <div
                              key={ver.id}
                              className="border-l-2 border-blue-400 pl-2"
                            >
                              <div className="font-semibold text-slate-800">
                                v{ver.version} · {ver.change_type}（{ver.actor}）
                              </div>
                              {Object.keys(ver.diff).length > 0 && (
                                <div className="mt-0.5 space-y-0.5 text-[10px] text-slate-600">
                                  {Object.entries(ver.diff).map(([field, delta]) => (
                                    <div key={field}>
                                      {field}: {String(delta.old ?? "空")} →{" "}
                                      {String(delta.new ?? "空")}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      <ReflectionModal
        event={reflectTarget}
        busy={reflectBusy}
        onSubmit={handleSubmitReflection}
        onClose={() => setReflectTarget(null)}
      />

      <WorkspaceEvidenceModal
        event={evidenceTarget}
        onClose={() => setEvidenceTarget(null)}
      />

      <DebugDrawer
        open={showDebugDrawer}
        traces={traces}
        isLoading={tracesLoading}
        onRefresh={() => refetchTraces()}
        onClose={() => setShowDebugDrawer(false)}
      />

      <AdminUsersDrawer
        open={showUsersDrawer}
        onClose={() => setShowUsersDrawer(false)}
      />
      <ToastViewport toast={toast} onDismiss={dismissToast} />
    </div>
  );
}