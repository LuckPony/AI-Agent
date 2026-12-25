import React, { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Calendar,
  Clock,
  History,
  ImagePlus,
  Loader2,
  LogOut,
  MapPin,
  RotateCcw,
  Send,
  ShieldAlert,
  Sparkles,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import {
  fetchEventLedger,
  fetchEvents,
  fetchTraces,
  resumeApprovalStream,
  streamChat,
  subscribeNotifications,
  undoEventVersion,
} from "./api/chat";
import { ApprovalCard } from "./components/ApprovalCard";
import { DebugDrawer } from "./components/DebugDrawer";
import { LoginView } from "./components/LoginView";
import { useAppStore } from "./store/useAppStore";
import type { ApprovalDecision, LedgerHistoryResponse, PendingApproval } from "./types";

const NODE_LABELS: Record<string, string> = {
  dedup_node: "SHA-256 入口幂等防重检查...",
  route_node: "前置噪音剪枝与意图分流...",
  query_node: "直查 PostgreSQL 日程...",
  parse_node: "锚定周历 + 多模态解析中...",
  validate_node: "Pydantic 双层语义校验中...",
  guard_and_conflict_node: "Scope Guard 门禁 + 冲突/DAG 检测...",
  approval_node: "等待人工审批恢复...",
  persist_node: "写入事件主表与承诺账本...",
  reply_node: "生成回复与记录 Trace...",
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

export default function App() {
  const queryClient = useQueryClient();

  const token = useAppStore((s) => s.token);
  const messages = useAppStore((s) => s.messages);
  const showEventsDrawer = useAppStore((s) => s.showEventsDrawer);
  const showDebugDrawer = useAppStore((s) => s.showDebugDrawer);
  const notifConnected = useAppStore((s) => s.notifConnected);
  const addMessage = useAppStore((s) => s.addMessage);
  const updateMessage = useAppStore((s) => s.updateMessage);
  const setShowEventsDrawer = useAppStore((s) => s.setShowEventsDrawer);
  const setShowDebugDrawer = useAppStore((s) => s.setShowDebugDrawer);
  const setNotifConnected = useAppStore((s) => s.setNotifConnected);
  const clearAuth = useAppStore((s) => s.clearAuth);

  const [inputText, setInputText] = useState("");
  const [selectedImage, setSelectedImage] = useState<File | null>(null);
  const [imagePreview, setImagePreview] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);

  const [activeLedger, setActiveLedger] = useState<LedgerHistoryResponse | null>(null);
  const [ledgerBusy, setLedgerBusy] = useState(false);
  const [approvalBusyId, setApprovalBusyId] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const { data: events = [], refetch: refetchEvents } = useQuery({
    queryKey: ["events"],
    queryFn: fetchEvents,
    enabled: Boolean(token),
  });

  const {
    data: traces = [],
    isFetching: tracesLoading,
    refetch: refetchTraces,
  } = useQuery({
    queryKey: ["traces"],
    queryFn: fetchTraces,
    enabled: Boolean(token) && showDebugDrawer,
  });

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    subscribeNotifications(controller.signal, setNotifConnected);
    return () => controller.abort();
  }, [token, setNotifConnected]);

  if (!token) {
    return <LoginView />;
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

  const handleOpenLedger = async (eventId: string) => {
    setLedgerBusy(true);
    try {
      const history = await fetchEventLedger(eventId);
      setActiveLedger(history);
    } catch (err) {
      alert(err instanceof Error ? err.message : "加载账本历史失败");
    } finally {
      setLedgerBusy(false);
    }
  };

  const handleUndo = async (eventId: string) => {
    setLedgerBusy(true);
    try {
      await undoEventVersion(eventId);
      await queryClient.invalidateQueries({ queryKey: ["events"] });
      const history = await fetchEventLedger(eventId);
      setActiveLedger(history);
    } catch (err) {
      alert(err instanceof Error ? err.message : "回滚失败");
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
          queryClient.invalidateQueries({ queryKey: ["events"] });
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
          queryClient.invalidateQueries({ queryKey: ["events"] });
          queryClient.invalidateQueries({ queryKey: ["traces"] });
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

    const userMsgId = crypto.randomUUID();
    const assistantMsgId = crypto.randomUUID();
    const currentFile = selectedImage;
    const currentPreview = imagePreview;

    addMessage({
      id: userMsgId,
      role: "user",
      content: trimmed || "（发送了一张图片）",
      imagePreviewUrl: currentPreview ?? undefined,
    });
    addMessage({
      id: assistantMsgId,
      role: "assistant",
      content: "",
      activeNode: "dedup_node",
      isStreaming: true,
    });

    setInputText("");
    setSelectedImage(null);
    setImagePreview(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
    setIsSending(true);

    try {
      await streamChat(trimmed, currentFile, {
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
          queryClient.invalidateQueries({ queryKey: ["events"] });
        },
        onApprovalRequired: (approval) => {
          updateMessage(assistantMsgId, (m) => ({
            ...m,
            activeNode: null,
            isStreaming: false,
            content: m.content || "流程已安全挂起（PostgreSQL Checkpointer），请确认下方审批卡：",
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
          queryClient.invalidateQueries({ queryKey: ["traces"] });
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

  return (
    <div className="flex h-full flex-col bg-slate-50">
      <header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200/80 bg-white/85 px-4 py-3 backdrop-blur-md">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-slate-900 to-blue-600 text-white shadow-sm">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-sm font-semibold text-slate-900">AI 首席幕僚</h1>
            <p className="flex items-center gap-1.5 text-[11px] text-slate-500">
              <span>V2a · 持久挂起 + 门禁 + 冲突审批/DAG</span>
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

        <div className="flex items-center gap-1.5">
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
            onClick={clearAuth}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
            title="退出登录"
          >
            <LogOut className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-4 overflow-y-auto px-4 py-5">
        {messages.map((msg) => {
          const authBadge = msg.eventCreated
            ? AUTHORITY_BADGE[msg.eventCreated.authority_level] ?? AUTHORITY_BADGE.medium
            : null;
          return (
            <div
              key={msg.id}
              className={`flex ${
                msg.role === "user" ? "justify-end" : "justify-start"
              }`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed shadow-sm ${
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

                {/* V2a 交互式审批卡片 */}
                {msg.pendingApproval && (
                  <ApprovalCard
                    approval={msg.pendingApproval}
                    busy={approvalBusyId === msg.id}
                    onDecide={(decision) =>
                      handleApprovalDecision(msg.id, msg.pendingApproval!, decision)
                    }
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
                        {msg.metrics.retry_count ?? 0} 轮 · Tokens：
                        {msg.metrics.total_tokens}
                      </span>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </main>

      <footer className="border-t border-slate-200/80 bg-white px-3 py-3">
        <form
          onSubmit={handleSend}
          className="mx-auto flex w-full max-w-2xl flex-col gap-2"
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
              placeholder="输入日程想法、查询明天安排，或上传通知截图..."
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
                  return (
                    <div
                      key={ev.id}
                      className={`rounded-xl border p-3 text-xs ${
                        isBlocked
                          ? "border-rose-300 bg-rose-50/70"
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
                              : isCancelled
                              ? "text-slate-500 line-through"
                              : "text-slate-900"
                          }`}
                        >
                          {isBlocked ? "● [阻塞] " : ""}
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

                      <div className="mt-2 flex items-center gap-2 border-t border-slate-100 pt-2">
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

      <DebugDrawer
        open={showDebugDrawer}
        traces={traces}
        isLoading={tracesLoading}
        onRefresh={() => refetchTraces()}
        onClose={() => setShowDebugDrawer(false)}
      />
    </div>
  );
}