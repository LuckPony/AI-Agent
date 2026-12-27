import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Flame,
  GitBranch,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type { ApprovalDecision, PendingApproval } from "../types";

interface ApprovalCardProps {
  approval: PendingApproval;
  busy: boolean;
  onDecide: (decision: ApprovalDecision) => void;
}

export function ApprovalCard({ approval, busy, onDecide }: ApprovalCardProps) {
  const { payload, resolvedDecision } = approval;
  const capacity = payload.capacity_proposal;

  const titleMap: Record<string, string> = {
    time_conflict: "检测到日程时间冲突 · 请审批决策",
    high_authority_guard: "Scope Guard 高权威权限门禁 · 需人工审批",
    dag_cascade: "检测到因果依赖阻塞 · 下游任务预警",
    capacity_overload: "个人带宽超载 (>100%) · 请选择方案 A 或 B",
    device_action: "对端电脑敏感文件操作 · 需人工审批确认",
  };

  return (
    <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/80 p-3.5 text-xs text-slate-800 shadow-sm">
      <div className="mb-2 flex items-center gap-1.5 font-semibold text-amber-900">
        {payload.approval_type === "high_authority_guard" ? (
          <ShieldAlert className="h-4 w-4 text-rose-600" />
        ) : payload.approval_type === "dag_cascade" ? (
          <GitBranch className="h-4 w-4 text-rose-600" />
        ) : payload.approval_type === "capacity_overload" ? (
          <Flame className="h-4 w-4 text-rose-600" />
        ) : (
          <AlertTriangle className="h-4 w-4 text-amber-600" />
        )}
        <span>{titleMap[payload.approval_type] ?? "需要人工审批确认"}</span>
      </div>

      <p className="mb-2 text-slate-700">{payload.summary}</p>

      {/* 对端电脑敏感文件操作详情 */}
      {payload.approval_type === "device_action" && payload.device_action && (
        <div className="mb-2.5 space-y-1 rounded-lg border border-amber-200/80 bg-white/95 p-2.5 text-[11px] text-slate-700">
          <div className="flex items-center justify-between">
            <span className="text-slate-500">目标电脑</span>
            <span className="font-semibold text-slate-900">
              {payload.device_action.device_name}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-500">执行操作</span>
            <span className="font-mono font-medium text-blue-600">
              {payload.device_action.tool}
            </span>
          </div>
          {Object.entries(payload.device_action.args || {}).map(([k, v]) => (
            <div key={k} className="flex items-start justify-between gap-2">
              <span className="shrink-0 text-slate-500">{k}</span>
              <span className="break-all text-right font-mono text-[10px] text-slate-800">
                {typeof v === "string" ? v : JSON.stringify(v)}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* 容量超载 A/B 取舍详情 */}
      {capacity && (
        <div className="mb-2.5 space-y-2">
          <div className="rounded-lg border border-rose-200 bg-rose-50/90 p-2 text-[11px] text-rose-900">
            <div className="flex items-center justify-between font-semibold">
              <span>
                {capacity.target_date}（{capacity.weekday_label}）预计负载{" "}
                {Math.round(capacity.load_ratio * 100)}%
              </span>
              <span>
                {capacity.projected_minutes}m / {capacity.capacity_minutes}m（超载{" "}
                {capacity.overtime_hours}h）
              </span>
            </div>
          </div>

          <div className="rounded-lg border border-emerald-200 bg-white/95 p-2.5 text-[11px]">
            <div className="font-semibold text-emerald-800">{capacity.plan_a_summary}</div>
            {capacity.plan_a_defer_items.length > 0 && (
              <div className="mt-1.5 space-y-1 border-t border-slate-100 pt-1.5">
                {capacity.plan_a_defer_items.map((item) => (
                  <div
                    key={item.event_id}
                    className="flex items-center justify-between text-slate-600"
                  >
                    <span>
                      • 《{item.title}》（{item.estimated_minutes}m）
                    </span>
                    <span className="text-emerald-700">→ 顺延至 {item.suggested_date}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-lg border border-amber-200 bg-white/95 p-2.5 text-[11px] text-slate-700">
            <span className="font-semibold text-amber-900">{capacity.plan_b_summary}</span>
          </div>
        </div>
      )}

      {/* 冲突日程列表 */}
      {payload.conflicts && payload.conflicts.length > 0 && (
        <div className="mb-2 space-y-1 rounded-lg border border-amber-200/80 bg-white/90 p-2">
          <div className="text-[11px] font-semibold text-slate-600">冲突的既有日程：</div>
          {payload.conflicts.map((c) => (
            <div key={c.id} className="flex items-center justify-between text-[11px]">
              <span className="font-medium text-slate-900">{c.title}</span>
              <span className="text-slate-500">
                {c.start_time?.slice(5, 16).replace("T", " ")}
                {c.authority_level === "high" ? " · 高权威" : ""}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* 下游阻塞任务标红警示 */}
      {payload.blocked_downstream && payload.blocked_downstream.length > 0 && (
        <div className="mb-2 space-y-1 rounded-lg border border-rose-200 bg-rose-50 p-2">
          <div className="text-[11px] font-semibold text-rose-800">
            受上游推迟影响的下游阻塞任务（标红预警）：
          </div>
          {payload.blocked_downstream.map((d) => (
            <div
              key={d.id}
              className="flex items-center justify-between text-[11px] text-rose-700"
            >
              <span className="font-semibold">● {d.title}</span>
              <span>原计划 {d.start_time?.slice(5, 16).replace("T", " ")}</span>
            </div>
          ))}
        </div>
      )}

      {/* 推荐空闲时段 */}
      {payload.suggested_slot && (
        <div className="mb-2.5 flex items-center gap-1 text-[11px] text-blue-700">
          <CalendarClock className="h-3.5 w-3.5" />
          <span>
            推荐改期空闲时段：{payload.suggested_slot.slice(0, 16).replace("T", " ")}
          </span>
        </div>
      )}

      {resolvedDecision ? (
        <div className="inline-flex items-center gap-1 rounded-lg bg-emerald-100 px-2.5 py-1 text-[11px] font-medium text-emerald-800">
          <CheckCircle2 className="h-3.5 w-3.5" />
          已审批提交：{resolvedDecision}
        </div>
      ) : (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {payload.approval_type === "time_conflict" && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("replace")}
                className="rounded-lg bg-rose-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-rose-700 disabled:opacity-50"
              >
                替换原日程
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("reschedule")}
                className="rounded-lg bg-blue-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
              >
                采纳推荐改期
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("parallel")}
                className="rounded-lg bg-slate-800 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-slate-900 disabled:opacity-50"
              >
                并行合并
              </button>
            </>
          )}

          {payload.approval_type === "high_authority_guard" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onDecide("approve_change")}
              className="rounded-lg bg-rose-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-rose-700 disabled:opacity-50"
            >
              确认授权变更
            </button>
          )}

          {payload.approval_type === "device_action" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onDecide("approve_device_action")}
              className="rounded-lg bg-blue-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
            >
              确认在电脑执行
            </button>
          )}

          {payload.approval_type === "dag_cascade" && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("cascade_shift")}
                className="rounded-lg bg-blue-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
              >
                一键顺延所有下游
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("mark_blocked")}
                className="rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-amber-700 disabled:opacity-50"
              >
                仅标红下游不顺延
              </button>
            </>
          )}

          {payload.approval_type === "capacity_overload" && (
            <>
              <button
                type="button"
                disabled={busy || (capacity?.plan_a_defer_items.length ?? 0) === 0}
                onClick={() => onDecide("capacity_plan_a")}
                className="rounded-lg bg-emerald-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-emerald-700 disabled:opacity-50"
              >
                采纳方案 A（顺延低优）
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onDecide("capacity_plan_b")}
                className="rounded-lg bg-amber-600 px-2.5 py-1.5 text-[11px] font-medium text-white transition hover:bg-amber-700 disabled:opacity-50"
              >
                采纳方案 B（保留加班）
              </button>
            </>
          )}

          <button
            type="button"
            disabled={busy}
            onClick={() => onDecide("reject")}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
          >
            <XCircle className="h-3 w-3" />
            取消操作
          </button>
        </div>
      )}
    </div>
  );
}