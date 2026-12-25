import {
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Copy,
  MessageSquarePlus,
  ShieldAlert,
} from "lucide-react";
import type { EventRecord, WeeklyPlanResponse } from "../types";

interface WeeklyPlanCardProps {
  plan: WeeklyPlanResponse;
  onChangeWeek?: (newOffset: number) => void;
  onCompleteEvent?: (eventId: string) => void;
  onGenerateDraft?: (event: EventRecord) => void;
  onCopyIcs?: () => void;
}

export function WeeklyPlanCard({
  plan,
  onChangeWeek,
  onCompleteEvent,
  onGenerateDraft,
  onCopyIcs,
}: WeeklyPlanCardProps) {
  return (
    <div className="mt-3 rounded-2xl border border-slate-200 bg-white p-3.5 text-xs text-slate-800 shadow-sm">
      {/* 头部：周范围 + 切换按钮 */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
        <div className="flex items-center gap-2">
          <CalendarDays className="h-4 w-4 text-blue-600" />
          <div>
            <div className="font-semibold text-slate-900">
              周计划图谱（{plan.week_start} ~ {plan.week_end}）
            </div>
            <div className="text-[11px] text-slate-500">
              共 {plan.total_events} 项排期 · 预估总投入{" "}
              {(plan.total_estimated_minutes / 60).toFixed(1)} 小时
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1">
          {onChangeWeek && (
            <>
              <button
                type="button"
                onClick={() => onChangeWeek(plan.week_offset - 1)}
                className="rounded-lg border border-slate-200 p-1 text-slate-600 hover:bg-slate-50"
                title="上一周"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => onChangeWeek(0)}
                className="rounded-lg border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
              >
                本周
              </button>
              <button
                type="button"
                onClick={() => onChangeWeek(plan.week_offset + 1)}
                className="rounded-lg border border-slate-200 p-1 text-slate-600 hover:bg-slate-50"
                title="下一周"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </>
          )}
          {onCopyIcs && (
            <button
              type="button"
              onClick={onCopyIcs}
              className="ml-1 inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
              title="复制手机系统日历 .ics 订阅链接"
            >
              <Copy className="h-3 w-3" />
              .ics订阅
            </button>
          )}
        </div>
      </div>

      {/* 周日 ~ 周六 7 列响应表格 */}
      <div className="overflow-x-auto pb-1">
        <div className="grid min-w-[640px] grid-cols-7 gap-2">
          {plan.days.map((day) => (
            <div
              key={day.date}
              className={`flex min-h-[120px] flex-col rounded-xl border p-2 ${
                day.is_today
                  ? "border-blue-400 bg-blue-50/40"
                  : "border-slate-200/80 bg-slate-50/60"
              }`}
            >
              <div className="mb-1.5 flex items-center justify-between border-b border-slate-200/60 pb-1">
                <span
                  className={`font-semibold ${
                    day.is_today ? "text-blue-700" : "text-slate-700"
                  }`}
                >
                  {day.weekday_label}
                </span>
                <span className="text-[10px] text-slate-500">
                  {day.date.slice(5)}
                </span>
              </div>

              <div className="flex-1 space-y-1.5">
                {day.events.length === 0 ? (
                  <div className="py-4 text-center text-[10px] text-slate-400">
                    空闲
                  </div>
                ) : (
                  day.events.map((ev) => {
                    const isDone = ev.status === "done";
                    const isBlocked = ev.status === "blocked";
                    const timeStr = ev.start_time ? ev.start_time.slice(11, 16) : "";
                    return (
                      <div
                        key={ev.id}
                        className={`rounded-lg border p-1.5 text-[11px] leading-snug ${
                          isBlocked
                            ? "border-rose-300 bg-rose-50 text-rose-900"
                            : isDone
                            ? "border-emerald-200 bg-emerald-50/60 text-slate-500 line-through"
                            : ev.authority_level === "high"
                            ? "border-amber-200 bg-amber-50/80 text-slate-900"
                            : "border-slate-200 bg-white text-slate-800"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1 text-[10px] text-slate-500">
                          <span className="font-mono font-semibold text-slate-700">
                            {timeStr}
                          </span>
                          {ev.is_hard_ddl && (
                            <ShieldAlert className="h-3 w-3 text-rose-500" />
                          )}
                        </div>
                        <div className="mt-0.5 font-medium break-words">
                          {ev.title}
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[10px] text-slate-400">
                          <span>{ev.estimated_minutes}m</span>
                          <div className="flex items-center gap-1">
                            {!isDone && onCompleteEvent && (
                              <button
                                type="button"
                                onClick={() => onCompleteEvent(ev.id)}
                                className="rounded p-0.5 text-emerald-600 hover:bg-emerald-100"
                                title="核销完成"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                              </button>
                            )}
                            {onGenerateDraft && (
                              <button
                                type="button"
                                onClick={() => onGenerateDraft(ev)}
                                className="rounded p-0.5 text-blue-600 hover:bg-blue-100"
                                title="生成改期沟通文案草稿"
                              >
                                <MessageSquarePlus className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              {day.total_estimated_minutes > 0 && (
                <div className="mt-1.5 border-t border-slate-200/60 pt-1 text-right text-[10px] font-medium text-slate-500">
                  {(day.total_estimated_minutes / 60).toFixed(1)}h
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* 未排期待办池 */}
      {plan.unscheduled.length > 0 && (
        <div className="mt-3 rounded-xl border border-slate-200/80 bg-slate-50 p-2.5">
          <div className="mb-1.5 text-[11px] font-semibold text-slate-600">
            未指定时间的灵活待办（{plan.unscheduled.length}）
          </div>
          <div className="flex flex-wrap gap-1.5">
            {plan.unscheduled.map((ev) => (
              <span
                key={ev.id}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-700"
              >
                <span>{ev.title}</span>
                {onCompleteEvent && (
                  <button
                    type="button"
                    onClick={() => onCompleteEvent(ev.id)}
                    className="text-emerald-600 hover:text-emerald-800"
                    title="勾选完成"
                  >
                    <CheckCircle2 className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}