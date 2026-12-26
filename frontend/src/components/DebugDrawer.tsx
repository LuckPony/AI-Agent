import { useState } from "react";
import {
  Activity,
  ChevronDown,
  ChevronRight,
  CopyCheck,
  Plug,
  RefreshCw,
  X,
} from "lucide-react";
import type { AgentTraceRecord } from "../types";

interface DebugDrawerProps {
  open: boolean;
  traces: AgentTraceRecord[];
  isLoading: boolean;
  onRefresh: () => void;
  onClose: () => void;
}

export function DebugDrawer({
  open,
  traces,
  isLoading,
  onRefresh,
  onClose,
}: DebugDrawerProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-30 flex justify-end bg-slate-900/35 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-md flex-col bg-slate-950 text-slate-100 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-sky-400" />
            <h2 className="text-sm font-semibold">全链路调试 Trace 面板</h2>
            <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
              {traces.length}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onRefresh}
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
              title="刷新 Trace"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
          {traces.length === 0 ? (
            <p className="py-12 text-center text-xs text-slate-500">
              暂无执行追踪记录，发一条消息试试吧
            </p>
          ) : (
            traces.map((t) => {
              const isExpanded = expandedId === t.id;
              const wmPercent = Math.min(100, Math.round(t.context_watermark_ratio * 1000) / 10);
              return (
                <div
                  key={t.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/80 p-3 text-xs"
                >
                  <button
                    type="button"
                    onClick={() => setExpandedId(isExpanded ? null : t.id)}
                    className="flex w-full items-start justify-between gap-2 text-left"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {t.dedup_hit ? (
                          <span className="inline-flex items-center gap-1 rounded bg-emerald-950 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                            <CopyCheck className="h-3 w-3" />
                            DEDUP 短路
                          </span>
                        ) : (
                          <span className="rounded bg-sky-950 px-1.5 py-0.5 text-[10px] font-semibold text-sky-300">
                            {t.final_action}
                          </span>
                        )}
                        {t.mcp_calls.length > 0 && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-violet-950 px-1.5 py-0.5 text-[10px] font-semibold text-violet-300">
                            <Plug className="h-2.5 w-2.5" />
                            MCP x{t.mcp_calls.length}
                          </span>
                        )}
                        <span className="text-[10px] text-slate-400">
                          自纠 {t.retry_count} 轮 · {t.total_tokens} tok · {t.duration_ms}ms
                        </span>
                      </div>
                      <p className="mt-1 truncate text-slate-200">
                        {t.user_input_preview || "（图片输入）"}
                      </p>
                    </div>
                    {isExpanded ? (
                      <ChevronDown className="h-4 w-4 shrink-0 text-slate-500" />
                    ) : (
                      <ChevronRight className="h-4 w-4 shrink-0 text-slate-500" />
                    )}
                  </button>

                  {/* 节点流转 */}
                  <div className="mt-2 flex flex-wrap gap-1">
                    {t.executed_nodes.map((node, i) => (
                      <span
                        key={`${t.id}-${node}-${i}`}
                        className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        {node}
                        {t.node_timings_ms[node] !== undefined
                          ? ` (${t.node_timings_ms[node]}ms)`
                          : ""}
                      </span>
                    ))}
                  </div>

                  {/* 上下文水位线 */}
                  <div className="mt-2">
                    <div className="mb-0.5 flex justify-between text-[10px] text-slate-400">
                      <span>上下文水位线（tiktoken）</span>
                      <span>
                        {wmPercent}% (P:{t.prompt_tokens} / C:{t.completion_tokens})
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full rounded-full ${
                          wmPercent >= 75 ? "bg-amber-400" : "bg-sky-500"
                        }`}
                        style={{ width: `${Math.max(2, wmPercent)}%` }}
                      />
                    </div>
                  </div>

                  {isExpanded && (
                    <div className="mt-2.5 space-y-2 border-t border-slate-800 pt-2 text-[11px] text-slate-300">
                      <div className="font-mono text-[10px] text-slate-400">
                        req: {t.request_id}
                        {t.content_hash ? ` · sha256: ${t.content_hash.slice(0, 12)}...` : ""}
                      </div>

                      {t.validation_error_history.length > 0 && (
                        <div className="rounded-lg border border-amber-900/60 bg-amber-950/40 p-2">
                          <div className="mb-1 font-semibold text-amber-300">
                            Schema 自纠历史报错
                          </div>
                          {t.validation_error_history.map((item, idx) => (
                            <div key={idx} className="mb-1 text-[10px] text-amber-200/90">
                              第 {item.attempt} 轮：{item.errors.join("；")}
                            </div>
                          ))}
                        </div>
                      )}

                      {t.mcp_calls.length > 0 ? (
                        <div className="rounded-lg border border-violet-900/60 bg-violet-950/40 p-2">
                          <div className="mb-1 font-semibold text-violet-300">
                            FastMCP 工具调用明细（{t.mcp_calls.length} 次）
                          </div>
                          <div className="space-y-1">
                            {t.mcp_calls.map((mc, idx) => (
                              <div
                                key={idx}
                                className="rounded bg-slate-900/80 px-2 py-1 font-mono text-[10px] text-slate-300"
                              >
                                <span className="text-violet-300">{mc.server}</span>.{mc.tool}() ·{" "}
                                <span className="text-sky-300">{mc.transport}</span> ·{" "}
                                {mc.duration_ms}ms · {mc.status}
                                {mc.result_count !== undefined ? ` · hits=${mc.result_count}` : ""}
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : (
                        <div className="text-[10px] text-slate-500">本次未触发外部 MCP 调用</div>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}