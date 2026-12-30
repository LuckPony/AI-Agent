import React, { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Bell,
  CalendarCheck,
  CalendarDays,
  CheckCircle2,
  Clock,
  CloudSun,
  Cpu,
  FileText,
  GitCommitHorizontal,
  HelpCircle,
  History,
  ImagePlus,
  Keyboard,
  Loader2,
  Mic,
  Send,
  Sparkles,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import { buildSingleEventIcsUrl } from "../../api/config";
import { AnalyticsReportCard } from "../../components/AnalyticsReportCard";
import { BriefingCard } from "../../components/BriefingCard";
import { DeviceProbeCard } from "../../components/DeviceProbeCard";
import { DraftCopyBox } from "../../components/DraftCopyBox";
import { KnowledgeRecallCard } from "../../components/KnowledgeRecallCard";
import { PwaInstallGuideModal } from "../../components/PwaInstallGuideModal";
import { RichText } from "../../components/RichText";
import { RolloverCard } from "../../components/RolloverCard";
import type {
  ApprovalDecision,
  CapacityTradeoffProposal,
  ChatMessage,
  PendingApproval,
  RolloverAction,
} from "../../types";

interface QuickChipItem {
  label: string;
  prompt: string;
  icon: "calendar" | "sun" | "cpu" | "check" | "report" | "git";
}

const QUICK_CHIPS: QuickChipItem[] = [
  { label: "今日安排", prompt: "今日安排", icon: "calendar" },
  { label: "查天气", prompt: "今天天气怎么样？", icon: "sun" },
  { label: "电脑截屏", prompt: "帮我截个图看看电脑屏幕", icon: "cpu" },
  { label: "查电脑状态", prompt: "帮我查一下我的电脑状态", icon: "cpu" },
  { label: "读剪贴板", prompt: "帮我看看电脑剪贴板里有什么", icon: "check" },
  { label: "未完成事项", prompt: "我还有哪些未完成的任务？", icon: "check" },
  { label: "生成周报", prompt: "帮我生成本周周报", icon: "report" },
  { label: "GitHub 提交", prompt: "我今天 GitHub commit 了多少次？", icon: "git" },
];

interface RecommendedTaskCard {
  id: string;
  title: string;
  subtitle: string;
  prompt: string;
  tag: string;
  accent: string;
  iconBg: string;
  icon: typeof CalendarDays;
}

const RECOMMENDED_TASKS: RecommendedTaskCard[] = [
  {
    id: "today",
    title: "今日排期与待办",
    subtitle: "一览今天安排与未完成清单",
    prompt: "帮我看看今天的日程和未完成事项",
    tag: "日程",
    accent: "hover:border-blue-300/90 hover:shadow-blue-500/10",
    iconBg: "bg-blue-50 text-[#2563EB]",
    icon: CalendarDays,
  },
  {
    id: "device",
    title: "远程巡检电脑",
    subtitle: "实时查显卡、内存或开向日葵",
    prompt: "帮我查一下我的电脑状态和显卡显存",
    tag: "跨设备",
    accent: "hover:border-emerald-300/90 hover:shadow-emerald-500/10",
    iconBg: "bg-emerald-50 text-[#10B981]",
    icon: Cpu,
  },
  {
    id: "report",
    title: "一键生成周报",
    subtitle: "自动汇总日程产出与代码提交",
    prompt: "帮我生成本周周报",
    tag: "周报",
    accent: "hover:border-violet-300/90 hover:shadow-violet-500/10",
    iconBg: "bg-violet-50 text-violet-600",
    icon: FileText,
  },
  {
    id: "recall",
    title: "回顾历史复盘",
    subtitle: "快速捞出上次安排与遗留事项",
    prompt: "帮我回顾上次会议的复盘和遗留问题",
    tag: "记忆",
    accent: "hover:border-amber-300/90 hover:shadow-amber-500/10",
    iconBg: "bg-amber-50 text-amber-600",
    icon: History,
  },
];

function getTimeGreeting(): string {
  const h = new Date().getHours();
  if (h < 6) return "夜深了，注意休息";
  if (h < 12) return "早上好";
  if (h < 14) return "中午好";
  if (h < 18) return "下午好";
  return "晚上好";
}

const USER_NODE_LABELS: Record<string, string> = {
  dedup_node: "正在核对是否重复...",
  route_node: "理解你的意图...",
  casual_chat_node: "正在认真思考回复...",
  query_node: "正在查看你的日程...",
  workspace_query_node: "正在查看 GitHub 绑定与提交记录...",
  weather_query_node: "正在查询实时天气...",
  knowledge_recall_node: "回忆上次复盘记录...",
  device_probe_node: "正在连接你的电脑...",
  device_approval_node: "等待你确认电脑操作...",
  analytics_node: "整理本周负荷与周报...",
  parse_node: "整理日程细节...",
  validate_node: "校验时间安排...",
  guard_and_conflict_node: "检查冲突与今日负荷...",
  approval_node: "等待你的确认...",
  persist_node: "同步日程中...",
  reply_node: "正在回复...",
};

function formatShortTime(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

interface UserChatTabProps {
  messages: ChatMessage[];
  isSending: boolean;
  isRecording: boolean;
  recordingSeconds: number;
  playingVoiceId: string | null;
  notifConnected: boolean;
  approvalBusyId: string | null;
  rolloverBusyId: string | null;
  reportBusyMsgId: string | null;
  planABusyDate: string | null;
  launchingSunlogin: boolean;
  onSendText: (text: string, image: File | null, previewUrl: string | null) => void;
  onStartVoiceRecord: () => void;
  onStopVoiceRecord: (cancelled: boolean) => void;
  onPrepareVoiceMode?: () => void;
  onReleaseVoiceMode?: () => void;
  onPlayVoice: (msgId: string, audioUrl?: string) => void;
  onRetryVoice?: (msgId: string) => void;
  onOpenRollover: () => void;
  onApprovalDecision: (msgId: string, approval: PendingApproval, decision: ApprovalDecision) => void;
  onRolloverAction: (msgId: string, eventId: string, action: RolloverAction) => void;
  onGenerateReport: (msgId: string, weekOffset: number) => void;
  onApplyPlanA: (msgId: string, proposal: CapacityTradeoffProposal) => void;
  onLaunchSunlogin: () => void;
  onSwitchToWeekly: () => void;
  icsToken?: string;
}

export function UserChatTab({
  messages,
  isSending,
  isRecording,
  recordingSeconds,
  playingVoiceId,
  notifConnected,
  approvalBusyId,
  rolloverBusyId,
  reportBusyMsgId,
  planABusyDate,
  launchingSunlogin,
  onSendText,
  onStartVoiceRecord,
  onStopVoiceRecord,
  onPrepareVoiceMode,
  onReleaseVoiceMode,
  onPlayVoice,
  onRetryVoice,
  onOpenRollover,
  onApprovalDecision,
  onRolloverAction,
  onGenerateReport,
  onApplyPlanA,
  onLaunchSunlogin,
  onSwitchToWeekly,
  icsToken = "",
}: UserChatTabProps) {
  const [inputText, setInputText] = useState("");
  const [voiceInputMode, setVoiceInputMode] = useState(false);
  const [isHoldingVoice, setIsHoldingVoice] = useState(false);
  const [isCancellingVoice, setIsCancellingVoice] = useState(false);
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState<string | null>(null);
  const [showPwaGuide, setShowPwaGuide] = useState(false);
  const [voiceNowMs, setVoiceNowMs] = useState(() => Date.now());

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const pointerStartYRef = useRef<number>(0);
  const cancellingRef = useRef<boolean>(false);
  const holdingRef = useRef<boolean>(false);
  const voiceStartTimesRef = useRef<Map<string, number>>(new Map());

  const hasProcessingVoice = messages.some((m) => m.voiceNote?.status === "processing");

  useEffect(() => {
    const activeIds = new Set<string>();
    const now = Date.now();
    for (const m of messages) {
      if (m.voiceNote?.status === "processing") {
        activeIds.add(m.id);
        if (!voiceStartTimesRef.current.has(m.id)) {
          voiceStartTimesRef.current.set(m.id, now);
        }
      }
    }
    for (const id of Array.from(voiceStartTimesRef.current.keys())) {
      if (!activeIds.has(id)) {
        voiceStartTimesRef.current.delete(id);
      }
    }
  }, [messages]);

  useEffect(() => {
    if (!hasProcessingVoice) return;
    setVoiceNowMs(Date.now());
    const timer = window.setInterval(() => setVoiceNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [hasProcessingVoice]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSubmit = (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = inputText.trim();
    if ((!trimmed && !selectedImage) || isSending) return;
    onSendText(trimmed, selectedImage, imagePreview);
    setInputText("");
    setSelectedImage(null);
    setImagePreview(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const handleVoicePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (isSending) return;
    e.preventDefault();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // ignore if unsupported
    }
    pointerStartYRef.current = e.clientY;
    cancellingRef.current = false;
    holdingRef.current = true;
    setIsHoldingVoice(true);
    setIsCancellingVoice(false);
    onStartVoiceRecord();
  };

  const handleVoicePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (!holdingRef.current) return;
    const deltaUp = pointerStartYRef.current - e.clientY;
    const shouldCancel = deltaUp > 60;
    if (shouldCancel !== cancellingRef.current) {
      cancellingRef.current = shouldCancel;
      setIsCancellingVoice(shouldCancel);
    }
  };

  const finishVoiceHold = (e: React.PointerEvent<HTMLButtonElement>, forceCancel = false) => {
    if (!holdingRef.current) return;
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // ignore
    }
    const cancelled = forceCancel || cancellingRef.current;
    holdingRef.current = false;
    cancellingRef.current = false;
    setIsHoldingVoice(false);
    setIsCancellingVoice(false);
    onStopVoiceRecord(cancelled);
  };

  const showOverlay = isHoldingVoice || isRecording;
  const isFreshConversation = messages.length <= 1;

  const renderChipIcon = (kind: QuickChipItem["icon"]) => {
    switch (kind) {
      case "calendar":
        return <CalendarDays className="h-3.5 w-3.5 text-[#2563EB]" />;
      case "sun":
        return <CloudSun className="h-3.5 w-3.5 text-sky-500" />;
      case "cpu":
        return <Cpu className="h-3.5 w-3.5 text-[#10B981]" />;
      case "check":
        return <CheckCircle2 className="h-3.5 w-3.5 text-amber-500" />;
      case "report":
        return <FileText className="h-3.5 w-3.5 text-violet-500" />;
      case "git":
        return <GitCommitHorizontal className="h-3.5 w-3.5 text-slate-600" />;
    }
  };

  return (
    <div className="relative flex h-full flex-col overflow-hidden overscroll-none bg-gradient-to-b from-[#F4F7FC] via-[#F7F8FA] to-[#F3F5F9]">
      {/* 清晰纯白顶栏（安全区已由 #root 统一承接，无雾化遮罩） */}
      <header className="relative z-20 shrink-0 touch-none select-none border-b border-slate-200/80 bg-white">
        <div className="flex items-center justify-between px-4 py-2.5">
          <div className="flex items-center gap-2.5">
            <img
              src="/icon-192.png"
              alt="懂事助手"
              className="h-8 w-8 rounded-xl object-cover shadow-sm ring-1 ring-slate-200/60"
            />
            <div>
              <div className="flex items-center gap-1.5">
                <h1 className="text-[15px] font-bold tracking-tight text-[#0F172A]">懂事助手</h1>
                <span className="rounded-full bg-teal-50 px-1.5 py-0.5 text-[10px] font-semibold text-[#0D9488]">
                  PRO
                </span>
              </div>
              <div className="flex items-center gap-1.5 text-[10px] text-[#64748B]">
                <span className="relative flex h-1.5 w-1.5">
                  {notifConnected && (
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                  )}
                  <span
                    className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                      notifConnected ? "bg-[#10B981]" : "bg-amber-400"
                    }`}
                  />
                </span>
                <span>{notifConnected ? "实时守护在线 · 支持日程、电脑与闲聊" : "正在建立实时连接..."}</span>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowPwaGuide(true)}
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/80 bg-white/90 text-[#1E293B] shadow-sm transition hover:border-teal-200 hover:bg-teal-50/50 hover:text-[#0D9488] active:scale-95"
              title="帮助：如何添加到手机桌面"
            >
              <HelpCircle className="h-4.5 w-4.5" />
            </button>
            <button
              type="button"
              onClick={onOpenRollover}
              className="flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/80 bg-white/90 text-[#1E293B] shadow-sm transition hover:border-teal-200 hover:bg-teal-50/50 hover:text-[#0D9488] active:scale-95"
              title="查看今日未完成提醒"
            >
              <Bell className="h-4.5 w-4.5" />
            </button>
          </div>
        </div>
      </header>

      {/* 对话流 */}
      <main className="scroll-area-touch flex-1 space-y-4 overflow-y-auto px-4 py-5">
        {isFreshConversation && (
          <section className="animate-chat-in relative overflow-hidden rounded-3xl border border-white/80 bg-gradient-to-br from-white via-blue-50/40 to-indigo-50/50 p-4 shadow-[0_8px_30px_rgba(37,99,235,0.06)]">
            <div className="pointer-events-none absolute -right-10 -top-10 h-28 w-28 rounded-full bg-blue-400/15 blur-2xl" />
            <div className="pointer-events-none absolute -bottom-10 -left-8 h-24 w-24 rounded-full bg-indigo-400/10 blur-2xl" />

            <div className="relative">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-blue-100 bg-white/90 px-2.5 py-1 text-[11px] font-medium text-[#2563EB] shadow-sm">
                <Sparkles className="h-3 w-3" />
                <span>{getTimeGreeting()} · 为你推荐的快捷任务</span>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2.5">
                {RECOMMENDED_TASKS.map((task, idx) => {
                  const Icon = task.icon;
                  return (
                    <button
                      key={task.id}
                      type="button"
                      disabled={isSending}
                      onClick={() => onSendText(task.prompt, null, null)}
                      style={{ animationDelay: `${idx * 65}ms` }}
                      className={`animate-chat-in group flex flex-col items-start rounded-2xl border border-slate-200/80 bg-white/90 p-3 text-left shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md active:scale-[0.98] disabled:opacity-50 ${task.accent}`}
                    >
                      <div className="flex w-full items-center justify-between">
                        <span
                          className={`flex h-7 w-7 items-center justify-center rounded-xl transition-transform duration-200 group-hover:scale-105 ${task.iconBg}`}
                        >
                          <Icon className="h-3.5 w-3.5" />
                        </span>
                        <ArrowUpRight className="h-3.5 w-3.5 text-slate-300 transition-all duration-200 group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[#2563EB]" />
                      </div>
                      <div className="mt-2.5 text-[13px] font-semibold text-[#0F172A]">
                        {task.title}
                      </div>
                      <div className="mt-0.5 line-clamp-1 text-[11px] text-[#64748B]">
                        {task.subtitle}
                      </div>
                    </button>
                  );
                })}
              </div>

              <p className="mt-3 text-center text-[11px] text-[#64748B]">
                直接发语音、贴截图排日程，或者随便找我聊聊天、叙叙旧都可以
              </p>
            </div>
          </section>
        )}

        {messages.map((msg) => {
          const voice = msg.voiceNote;
          const isPlaying = playingVoiceId === msg.id;

          if (voice) {
            return (
              <div key={msg.id} className="animate-chat-in flex flex-col items-end gap-1.5">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onPlayVoice(msg.id, voice.audioUrl)}
                    style={{ width: `${Math.min(200, 96 + voice.durationSeconds * 8)}px` }}
                    className="flex items-center justify-end gap-2 rounded-2xl rounded-tr-md bg-gradient-to-r from-[#10B981] to-teal-500 px-3.5 py-2.5 text-sm font-medium text-white shadow-sm shadow-emerald-500/20 transition hover:brightness-105 active:scale-[0.98]"
                  >
                    <span className="text-xs">{voice.durationSeconds}&Prime;</span>
                    <Volume2 className={`h-4 w-4 ${isPlaying ? "animate-pulse" : ""}`} />
                  </button>
                </div>
                <div className="max-w-[82%] rounded-2xl border border-slate-200/80 bg-white/95 px-3.5 py-2 text-xs text-[#111827] shadow-sm">
                  {voice.status === "processing" ? (
                    (() => {
                      const startedAt = voiceStartTimesRef.current.get(msg.id) ?? voiceNowMs;
                      const elapsedSec = Math.max(0, Math.floor((voiceNowMs - startedAt) / 1000));
                      return (
                        <span className="inline-flex items-center gap-1.5 text-[#6B7280]">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          <span>
                            {elapsedSec > 0 ? `转写中 ${elapsedSec}s...` : "转写中..."}
                            {elapsedSec >= 8 ? "（语音服务响应稍慢）" : ""}
                          </span>
                        </span>
                      );
                    })()
                  ) : voice.status === "failed" ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[#F43F5E]">{voice.error || "语音识别失败"}</span>
                      <div className="inline-flex items-center gap-1.5">
                        {onRetryVoice && (
                          <button
                            type="button"
                            onClick={() => onRetryVoice(msg.id)}
                            className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-[#2563EB] transition hover:bg-blue-100"
                          >
                            重试
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setVoiceInputMode(false)}
                          className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600 transition hover:bg-slate-200"
                        >
                          改打字
                        </button>
                      </div>
                    </div>
                  ) : (
                    <span>{voice.transcript}</span>
                  )}
                </div>
              </div>
            );
          }

          if (msg.role === "user") {
            return (
              <div key={msg.id} className="animate-chat-in flex justify-end">
                <div className="max-w-[82%] rounded-2xl rounded-tr-md bg-gradient-to-br from-[#2563EB] to-[#4F46E5] px-4 py-2.5 text-sm leading-relaxed text-white shadow-md shadow-blue-600/15">
                  {msg.imagePreviewUrl && (
                    <img
                      src={msg.imagePreviewUrl}
                      alt="上传图片"
                      className="mb-2 max-h-48 rounded-xl object-cover ring-1 ring-white/25"
                    />
                  )}
                  <div className="whitespace-pre-wrap break-words">{msg.content}</div>
                </div>
              </div>
            );
          }

          const capacity = msg.pendingApproval?.payload.capacity_proposal;
          const approval = msg.pendingApproval;

          return (
            <div key={msg.id} className="animate-chat-in flex items-start gap-2.5">
              <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#2563EB] to-[#4F46E5] text-white shadow-sm shadow-blue-500/20">
                <Sparkles className="h-4 w-4" />
              </div>

              <div className="min-w-0 max-w-[86%] flex-1 space-y-2.5">
                <div className="rounded-2xl rounded-tl-md border border-slate-200/80 bg-white/95 px-4 py-3.5 text-sm text-[#0F172A] shadow-[0_4px_20px_rgba(15,23,42,0.04)] backdrop-blur-sm">
                  {msg.activeNode && (
                    <div className="animate-shimmer-pill mb-2 inline-flex items-center gap-2 rounded-full border border-blue-100 px-3 py-1 text-xs font-medium text-[#2563EB]">
                      <span className="inline-flex items-center gap-0.5">
                        <span
                          className="animate-typing-dot h-1.5 w-1.5 rounded-full bg-[#2563EB]"
                          style={{ animationDelay: "0ms" }}
                        />
                        <span
                          className="animate-typing-dot h-1.5 w-1.5 rounded-full bg-[#4F46E5]"
                          style={{ animationDelay: "160ms" }}
                        />
                        <span
                          className="animate-typing-dot h-1.5 w-1.5 rounded-full bg-[#2563EB]"
                          style={{ animationDelay: "320ms" }}
                        />
                      </span>
                      <span>{USER_NODE_LABELS[msg.activeNode] ?? "处理中..."}</span>
                    </div>
                  )}

                  {msg.content && <RichText text={msg.content} />}

                  {/* 极简 A/B 容量减负决策卡 */}
                  {approval && approval.payload.approval_type === "capacity_overload" && capacity && (
                    <div className="mt-3 space-y-2">
                      <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-3 text-xs">
                        <div className="font-semibold text-emerald-800">方案 A（推荐）</div>
                        <p className="mt-0.5 text-slate-700">
                          {capacity.plan_a_defer_items.length > 0
                            ? `将${capacity.plan_a_defer_items.map((i) => `《${i.title}》`).join("、")}顺延至 ${capacity.plan_a_defer_items[0].suggested_date}，不加班`
                            : capacity.plan_a_summary}
                        </p>
                      </div>
                      <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3 text-xs">
                        <div className="font-semibold text-[#111827]">方案 B</div>
                        <p className="mt-0.5 text-[#6B7280]">
                          保留全部任务，{capacity.weekday_label}预计加班 {capacity.overtime_hours} 小时
                        </p>
                      </div>

                      {approval.resolvedDecision ? (
                        <div className="pt-1 text-xs font-medium text-[#10B981]">
                          已确认决策：
                          {approval.resolvedDecision === "capacity_plan_a"
                            ? "已采纳方案 A"
                            : approval.resolvedDecision === "capacity_plan_b"
                            ? "已选方案 B"
                            : "已取消"}
                        </div>
                      ) : (
                        <div className="grid grid-cols-2 gap-2 pt-1">
                          <button
                            type="button"
                            disabled={
                              approvalBusyId === msg.id ||
                              capacity.plan_a_defer_items.length === 0
                            }
                            onClick={() =>
                              onApprovalDecision(msg.id, approval, "capacity_plan_a")
                            }
                            className="rounded-full bg-[#2563EB] py-2 text-xs font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
                          >
                            采纳方案 A
                          </button>
                          <button
                            type="button"
                            disabled={approvalBusyId === msg.id}
                            onClick={() =>
                              onApprovalDecision(msg.id, approval, "capacity_plan_b")
                            }
                            className="rounded-full border border-[#E5E7EB] bg-white py-2 text-xs font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-50"
                          >
                            选方案 B
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                                    {/* 其他审批卡（冲突 / 重要日程保护 / 后续任务联动 / 电脑文件写删审批） */}
                  {approval && approval.payload.approval_type !== "capacity_overload" && (
                    <div className="mt-3 space-y-2 rounded-2xl border border-amber-200 bg-amber-50/70 p-3 text-xs">
                      <p className="text-slate-700">{approval.payload.summary}</p>
                      {approval.payload.approval_type === "device_action" &&
                        approval.payload.device_action && (
                          <div className="space-y-1 rounded-xl border border-amber-200/80 bg-white/90 p-2.5 text-[11px] text-slate-700">
                            <div className="flex items-center justify-between">
                              <span className="text-slate-500">目标电脑</span>
                              <span className="font-semibold text-[#111827]">
                                {approval.payload.device_action.device_name}
                              </span>
                            </div>
                            <div className="flex items-center justify-between">
                              <span className="text-slate-500">执行操作</span>
                              <span className="font-mono font-medium text-[#2563EB]">
                                {approval.payload.device_action.tool}
                              </span>
                            </div>
                            {Object.entries(approval.payload.device_action.args || {}).map(
                              ([k, v]) => (
                                <div key={k} className="flex items-start justify-between gap-2">
                                  <span className="shrink-0 text-slate-500">{k}</span>
                                  <span className="break-all text-right font-mono text-[10px] text-slate-800">
                                    {typeof v === "string" ? v : JSON.stringify(v)}
                                  </span>
                                </div>
                              )
                            )}
                            <p className="pt-1 text-[10px] text-emerald-700">
                              安全保护：覆盖文件前自动留 .bak 备份，删除仅移入可恢复的 .chief_trash 回收区。
                            </p>
                          </div>
                        )}
                      {approval.resolvedDecision ? (
                        <div className="font-medium text-[#10B981]">已确认处理</div>
                      ) : (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {approval.payload.approval_type === "time_conflict" && (
                            <>
                              <button
                                type="button"
                                disabled={approvalBusyId === msg.id}
                                onClick={() => onApprovalDecision(msg.id, approval, "reschedule")}
                                className="rounded-full bg-[#2563EB] px-3 py-1.5 font-medium text-white"
                              >
                                采纳改期
                              </button>
                              <button
                                type="button"
                                disabled={approvalBusyId === msg.id}
                                onClick={() => onApprovalDecision(msg.id, approval, "replace")}
                                className="rounded-full bg-[#F43F5E] px-3 py-1.5 font-medium text-white"
                              >
                                替换原日程
                              </button>
                              <button
                                type="button"
                                disabled={approvalBusyId === msg.id}
                                onClick={() => onApprovalDecision(msg.id, approval, "parallel")}
                                className="rounded-full border border-[#E5E7EB] bg-white px-3 py-1.5 font-medium text-[#111827]"
                              >
                                并行安排
                              </button>
                            </>
                          )}
                          {approval.payload.approval_type === "high_authority_guard" && (
                            <button
                              type="button"
                              disabled={approvalBusyId === msg.id}
                              onClick={() => onApprovalDecision(msg.id, approval, "approve_change")}
                              className="rounded-full bg-[#F43F5E] px-3 py-1.5 font-medium text-white"
                            >
                              确认修改
                            </button>
                          )}
                          {approval.payload.approval_type === "device_action" && (
                            <button
                              type="button"
                              disabled={approvalBusyId === msg.id}
                              onClick={() =>
                                onApprovalDecision(msg.id, approval, "approve_device_action")
                              }
                              className="rounded-full bg-[#2563EB] px-3 py-1.5 font-medium text-white"
                            >
                              确认在电脑执行
                            </button>
                          )}
                          {approval.payload.approval_type === "dag_cascade" && (
                            <>
                              <button
                                type="button"
                                disabled={approvalBusyId === msg.id}
                                onClick={() => onApprovalDecision(msg.id, approval, "cascade_shift")}
                                className="rounded-full bg-[#2563EB] px-3 py-1.5 font-medium text-white"
                              >
                                一键顺延后续
                              </button>
                              <button
                                type="button"
                                disabled={approvalBusyId === msg.id}
                                onClick={() => onApprovalDecision(msg.id, approval, "mark_blocked")}
                                className="rounded-full bg-amber-500 px-3 py-1.5 font-medium text-white"
                              >
                                仅提示阻塞
                              </button>
                            </>
                          )}
                          <button
                            type="button"
                            disabled={approvalBusyId === msg.id}
                            onClick={() => onApprovalDecision(msg.id, approval, "reject")}
                            className="rounded-full border border-[#E5E7EB] bg-white px-3 py-1.5 font-medium text-[#6B7280]"
                          >
                            取消
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {msg.weeklyPlan && (
                    <button
                      type="button"
                      onClick={onSwitchToWeekly}
                      className="mt-2.5 flex w-full items-center justify-between rounded-2xl border border-blue-100 bg-blue-50/70 px-3.5 py-2.5 text-xs font-medium text-[#2563EB] transition hover:bg-blue-50"
                    >
                      <span>查看本周完整周计划（{msg.weeklyPlan.total_events} 项安排）</span>
                      <span>›</span>
                    </button>
                  )}

                  {msg.recalledKnowledge && msg.recalledKnowledge.length > 0 && (
                    <KnowledgeRecallCard items={msg.recalledKnowledge} />
                  )}

                  {msg.briefingCard && <BriefingCard briefing={msg.briefingCard} friendlyMode />}

                  {msg.deviceProbe && (
                    <DeviceProbeCard
                      probe={msg.deviceProbe}
                      launching={launchingSunlogin}
                      onLaunchSunlogin={onLaunchSunlogin}
                    />
                  )}

                  {(msg.analyticsCard || msg.weeklyReportCard) && (
                    <AnalyticsReportCard
                      analytics={msg.analyticsCard}
                      report={msg.weeklyReportCard}
                      reportLoading={reportBusyMsgId === msg.id}
                      planABusyDate={planABusyDate}
                      onGenerateReport={(offset) => onGenerateReport(msg.id, offset)}
                      onApplyPlanA={(proposal) => onApplyPlanA(msg.id, proposal)}
                    />
                  )}

                  {msg.rolloverCard && (
                    <RolloverCard
                      date={msg.rolloverCard.date}
                      events={msg.rolloverCard.events}
                      busyId={rolloverBusyId}
                      onAction={(eventId, action) => onRolloverAction(msg.id, eventId, action)}
                    />
                  )}

                  {msg.communicationDraft && (
                    <DraftCopyBox
                      audience={msg.communicationDraft.audience}
                      draftText={msg.communicationDraft.draft_text}
                    />
                  )}
                </div>

                {/* 轻量蓝色日历同步回执卡（附带一键写入手机原生系统日历按钮） */}
                {msg.eventCreated && (
                  <div className="rounded-2xl border border-blue-100 bg-blue-50/80 px-3.5 py-3">
                    <button
                      type="button"
                      onClick={onSwitchToWeekly}
                      className="flex w-full items-start gap-2.5 text-left"
                    >
                      <CalendarCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#2563EB]" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-semibold text-[#111827]">
                          {msg.eventCreated.title}
                        </div>
                        {msg.eventCreated.start_time && (
                          <div className="mt-0.5 flex items-center gap-1 text-xs text-[#6B7280]">
                            <Clock className="h-3 w-3" />
                            <span>
                              {formatShortTime(msg.eventCreated.start_time)}
                              {msg.eventCreated.end_time
                                ? ` - ${formatShortTime(msg.eventCreated.end_time).slice(-5)}`
                                : ""}
                            </span>
                          </div>
                        )}
                      </div>
                    </button>
                    <div className="mt-2 flex items-center justify-between gap-2 border-t border-blue-100/90 pt-2">
                      <span className="text-[11px] text-[#6B7280]">提前 10 分钟提醒</span>
                      {icsToken && msg.eventCreated.start_time && (
                        <a
                          href={buildSingleEventIcsUrl(msg.eventCreated.id, icsToken)}
                          className="inline-flex shrink-0 items-center gap-1 rounded-full bg-white px-2.5 py-1 text-[11px] font-semibold text-[#2563EB] shadow-sm ring-1 ring-blue-200/80 transition hover:bg-blue-600 hover:text-white"
                        >
                          <CalendarDays className="h-3 w-3" />
                          <span>加入手机日历</span>
                        </a>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </main>

      {/* 微信式居中录音悬浮提示层 */}
      {showOverlay && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center">
          <div
            className={`flex w-48 flex-col items-center rounded-3xl px-5 py-6 text-white shadow-2xl backdrop-blur-md transition-colors ${
              isCancellingVoice ? "bg-[#F43F5E]/92" : "bg-slate-900/85"
            }`}
          >
            {isCancellingVoice ? (
              <Trash2 className="h-10 w-10 text-white" />
            ) : (
              <div className="flex h-10 items-end gap-1.5">
                {[0, 120, 240, 100, 280].map((delay, idx) => (
                  <span
                    key={idx}
                    style={{ animationDelay: `${delay}ms` }}
                    className={`animate-voice-bar w-1.5 rounded-full ${
                      idx % 2 === 0 ? "h-8 bg-emerald-400" : "h-10 bg-teal-300"
                    }`}
                  />
                ))}
              </div>
            )}
            <div className="mt-3 font-mono text-sm font-semibold">
              {String(recordingSeconds).padStart(2, "0")}&Prime;
            </div>
            <div className="mt-1.5 text-center text-xs font-medium text-white/95">
              {isCancellingVoice ? "松开手指，取消发送" : "正在录音 · 上滑取消"}
            </div>
          </div>
        </div>
      )}

      {/* 快捷推荐任务芯片 + 悬浮磨砂输入栏（支持文字 / 按住说话切换） */}
      <div className="shrink-0 overscroll-none bg-gradient-to-t from-[#F3F5F9] via-[#F3F5F9]/95 to-transparent px-4 pb-3 pt-2">
        <div className="no-scrollbar mb-2.5 flex touch-pan-x items-center gap-2 overflow-x-auto overscroll-x-contain pb-0.5">
          {QUICK_CHIPS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              disabled={isSending}
              onClick={() => onSendText(chip.prompt, null, null)}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-slate-200/90 bg-white/95 px-3 py-1.5 text-xs font-medium text-[#1E293B] shadow-sm transition-all duration-150 hover:-translate-y-0.5 hover:border-blue-300 hover:text-[#2563EB] hover:shadow active:scale-95 disabled:opacity-50"
            >
              {renderChipIcon(chip.icon)}
              <span>{chip.label}</span>
            </button>
          ))}
        </div>

        {imagePreview && (
          <div className="animate-chat-in relative mb-2 inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
            <img src={imagePreview} alt="待发送图片" className="h-14 w-14 rounded-lg object-cover" />
            <button
              type="button"
              onClick={() => {
                setSelectedImage(null);
                setImagePreview(null);
                if (fileInputRef.current) fileInputRef.current.value = "";
              }}
              className="absolute -right-2 -top-2 flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-white shadow"
            >
              <X className="h-3 w-3" />
            </button>
          </div>
        )}

        <form
          onSubmit={handleSubmit}
          className="flex items-center gap-2 rounded-full border border-slate-200/90 bg-white/95 px-2 py-1.5 shadow-[0_6px_24px_rgba(15,23,42,0.06)] transition-all focus-within:border-blue-400 focus-within:ring-4 focus-within:ring-blue-500/10"
        >
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              setSelectedImage(f);
              setImagePreview(URL.createObjectURL(f));
            }}
          />

          {/* 切换文字输入 / 按住说话模式 */}
          <button
            type="button"
            onClick={() => {
              const next = !voiceInputMode;
              setVoiceInputMode(next);
              if (next) {
                onPrepareVoiceMode?.();
              } else {
                onReleaseVoiceMode?.();
              }
            }}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[#6B7280] transition hover:bg-slate-100"
            title={voiceInputMode ? "切换键盘输入" : "切换语音说话"}
          >
            {voiceInputMode ? <Keyboard className="h-4.5 w-4.5" /> : <Mic className="h-4.5 w-4.5" />}
          </button>

          {voiceInputMode ? (
            <button
              type="button"
              disabled={isSending}
              onPointerDown={handleVoicePointerDown}
              onPointerMove={handleVoicePointerMove}
              onPointerUp={(e) => finishVoiceHold(e, false)}
              onPointerCancel={(e) => finishVoiceHold(e, true)}
              onContextMenu={(e) => e.preventDefault()}
              className={`h-9 flex-1 touch-none select-none rounded-full text-sm font-medium transition ${
                isHoldingVoice
                  ? isCancellingVoice
                    ? "bg-rose-50 text-[#F43F5E]"
                    : "bg-blue-50 text-[#2563EB]"
                  : "bg-[#F3F4F6] text-[#111827] hover:bg-slate-200/80"
              }`}
            >
              {isHoldingVoice
                ? isCancellingVoice
                  ? "松开 取消"
                  : "松开 发送"
                : "按住 说话"}
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[#6B7280] transition hover:bg-slate-100"
                title="发送截图"
              >
                <ImagePlus className="h-4.5 w-4.5" />
              </button>

              <input
                type="text"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder="说说你的安排或想法..."
                className="min-w-0 flex-1 bg-transparent text-sm text-[#111827] placeholder-[#9CA3AF] outline-none"
              />

              <button
                type="submit"
                disabled={isSending || (!inputText.trim() && !selectedImage)}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#2563EB] to-[#4F46E5] text-white shadow-sm shadow-blue-500/25 transition hover:brightness-110 active:scale-95 disabled:opacity-40"
              >
                {isSending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
              </button>
            </>
          )}
        </form>
      </div>

      <PwaInstallGuideModal open={showPwaGuide} onClose={() => setShowPwaGuide(false)} />
    </div>
  );
}