import { useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Plus,
  Sparkles,
} from "lucide-react";
import type { EventRecord, WeeklyPlanResponse } from "../../types";

interface UserWeeklyTabProps {
  plan: WeeklyPlanResponse | null;
  dailyCapacityMinutes: number;
  weekOffset: number;
  onChangeWeek: (offset: number) => void;
  onAddEventViaChat: () => void;
  onCompleteEvent: (eventId: string) => void;
  onOpenBriefing: (ev: EventRecord) => void;
  onOpenReflection: (ev: EventRecord) => void;
  onDraftForEvent: (ev: EventRecord) => void;
}

function getIsoWeekNumber(dateStr: string): number {
  const d = new Date(dateStr);
  if (Number.isNaN(d.getTime())) return 1;
  const target = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const dayNum = target.getUTCDay() || 7;
  target.setUTCDate(target.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(target.getUTCFullYear(), 0, 1));
  return Math.ceil(((target.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
}

function formatHHMM(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function UserWeeklyTab({
  plan,
  dailyCapacityMinutes,
  weekOffset,
  onChangeWeek,
  onAddEventViaChat,
  onCompleteEvent,
  onOpenBriefing,
  onOpenReflection,
  onDraftForEvent,
}: UserWeeklyTabProps) {
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [showUnscheduled, setShowUnscheduled] = useState(false);
  const [activeEvent, setActiveEvent] = useState<EventRecord | null>(null);

  useEffect(() => {
    if (!plan || plan.days.length === 0) return;
    const stillExists = plan.days.some((d) => d.date === selectedDate);
    if (!stillExists) {
      const todayBucket = plan.days.find((d) => d.is_today) ?? plan.days[0];
      setSelectedDate(todayBucket.date);
    }
  }, [plan, selectedDate]);

  const activeDay =
    plan?.days.find((d) => d.date === selectedDate) ?? plan?.days[0] ?? null;

  const monthNum = activeDay ? Number(activeDay.date.slice(5, 7)) : new Date().getMonth() + 1;
  const weekNum = activeDay ? getIsoWeekNumber(activeDay.date) : 1;
  const loadPct = activeDay
    ? Math.round((activeDay.total_estimated_minutes / Math.max(60, dailyCapacityMinutes)) * 100)
    : 0;
  const loadTone =
    loadPct > 100
      ? { label: `超载 ${loadPct}%`, cls: "bg-rose-50 text-[#F43F5E]" }
      : loadPct >= 85
      ? { label: `较忙 ${loadPct}%`, cls: "bg-amber-50 text-amber-600" }
      : { label: `负载适中 ${loadPct}%`, cls: "bg-emerald-50 text-[#10B981]" };

  return (
    <div className="flex h-full flex-col bg-[#F7F8FA]">
      {/* 顶栏 */}
      <header className="shrink-0 border-b border-[#E5E7EB]/80 bg-white px-5 pb-3 pt-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1">
            <h1 className="text-[19px] font-bold tracking-tight text-[#111827]">
              {monthNum}月 · 第{weekNum}周
            </h1>
            <button
              type="button"
              onClick={() => onChangeWeek(weekOffset - 1)}
              className="ml-1 rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
              title="上一周"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => onChangeWeek(weekOffset + 1)}
              className="rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
              title="下一周"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onChangeWeek(0)}
              className="rounded-full bg-[#F3F4F6] px-3 py-1 text-xs font-medium text-[#111827] transition hover:bg-slate-200"
            >
              今天
            </button>
            <button
              type="button"
              onClick={onAddEventViaChat}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-[#F3F4F6] text-[#111827] transition hover:bg-[#2563EB] hover:text-white"
              title="通过对话添加安排"
            >
              <Plus className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 周日 ~ 周六 7天横条 */}
        {plan && (
          <div className="mt-4 grid grid-cols-7 gap-1">
            {plan.days.map((day) => {
              const selected = day.date === activeDay?.date;
              const pct = Math.round(
                (day.total_estimated_minutes / Math.max(60, dailyCapacityMinutes)) * 100
              );
              const dotColor = selected
                ? "bg-white/90"
                : pct > 100
                ? "bg-[#F43F5E]"
                : pct >= 85
                ? "bg-amber-400"
                : day.events.length > 0
                ? "bg-[#10B981]"
                : "bg-transparent";

              return (
                <button
                  key={day.date}
                  type="button"
                  onClick={() => setSelectedDate(day.date)}
                  className={`flex flex-col items-center gap-1 rounded-2xl py-2 transition ${
                    selected
                      ? "bg-[#2563EB] text-white shadow-sm shadow-blue-500/25"
                      : "text-[#111827] hover:bg-slate-100"
                  }`}
                >
                  <span className={`text-[11px] ${selected ? "text-blue-100" : "text-[#6B7280]"}`}>
                    {day.weekday_label.replace("周", "")}
                  </span>
                  <span className="text-sm font-semibold">{day.date.slice(8, 10)}</span>
                  <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} />
                </button>
              );
            })}
          </div>
        )}
      </header>

      {/* 当日清爽议程流 */}
      <main className="flex-1 space-y-3.5 overflow-y-auto px-4 py-4">
        {activeDay && (
          <div className="flex items-center justify-between px-1 text-xs">
            <span className="text-[#6B7280]">
              {activeDay.weekday_label} · {activeDay.events.length} 项安排 · 预计{" "}
              {(activeDay.total_estimated_minutes / 60).toFixed(1)} 小时
            </span>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${loadTone.cls}`}>
              {loadTone.label}
            </span>
          </div>
        )}

        {activeDay && activeDay.events.length === 0 && (
          <div className="rounded-2xl border border-dashed border-[#E5E7EB] bg-white px-4 py-10 text-center">
            <p className="text-sm font-medium text-[#6B7280]">这一天暂时没有安排</p>
            <button
              type="button"
              onClick={onAddEventViaChat}
              className="mt-3 rounded-full bg-[#2563EB] px-4 py-1.5 text-xs font-medium text-white"
            >
              去对话说一句添加
            </button>
          </div>
        )}

        {activeDay?.events.map((ev) => {
          const isDone = ev.status === "done";
          const isBlocked = ev.status === "blocked";
          const isHigh = ev.authority_level === "high" || ev.is_hard_ddl;
          const isResearch = Boolean(ev.probe_log_alias);
          const accentBar = isDone
            ? "border-l-[#10B981]"
            : isHigh
            ? "border-l-[#F43F5E]"
            : isResearch
            ? "border-l-[#6366F1]"
            : "border-l-[#2563EB]";

          return (
            <div
              key={ev.id}
              onClick={() => setActiveEvent(ev)}
              className={`cursor-pointer rounded-2xl border border-[#E5E7EB] border-l-4 ${accentBar} bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)] transition hover:shadow-md ${
                isDone ? "opacity-75" : ""
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-xs">
                    {isDone && <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10B981]" />}
                    <span
                      className={`font-medium ${
                        isHigh && !isDone ? "text-[#F43F5E]" : "text-[#6B7280]"
                      }`}
                    >
                      {formatHHMM(ev.start_time)}
                      {ev.end_time ? ` - ${formatHHMM(ev.end_time)}` : ""}
                    </span>
                    {isBlocked && (
                      <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-medium text-[#F43F5E]">
                        前置待处理
                      </span>
                    )}
                  </div>

                  <div
                    className={`mt-1 text-[15px] font-semibold ${
                      isDone ? "text-[#6B7280] line-through" : "text-[#111827]"
                    }`}
                  >
                    {ev.title}
                  </div>

                  <div className="mt-1 text-xs text-[#6B7280]">
                    {ev.location ? `${ev.location} · ` : ""}提前 10 分钟提醒
                  </div>

                  {ev.probe_log_alias && (
                    <div className="mt-2.5 inline-flex items-center gap-1.5 rounded-lg bg-[#F3F4F6] px-2.5 py-1 text-[11px] text-[#374151]">
                      <Cpu className="h-3.5 w-3.5 text-[#6366F1]" />
                      <span>已绑定实验监控：{ev.probe_log_alias}</span>
                    </div>
                  )}
                </div>

                {isDone ? (
                  <span className="shrink-0 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-[#10B981]">
                    已完成
                  </span>
                ) : isHigh ? (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpenBriefing(ev);
                    }}
                    className="shrink-0 rounded-full border border-[#E5E7EB] bg-white px-3 py-1 text-[11px] font-medium text-[#111827] transition hover:border-blue-300 hover:text-[#2563EB]"
                  >
                    会前简报
                  </button>
                ) : null}
              </div>
            </div>
          );
        })}

        {/* 可折叠未排期事项 */}
        {plan && (
          <div className="pt-2">
            <button
              type="button"
              onClick={() => setShowUnscheduled((v) => !v)}
              className="flex w-full items-center justify-between border-t border-[#E5E7EB] px-1 py-3 text-sm font-semibold text-[#111827]"
            >
              <span>待排期事项 ({plan.unscheduled.length})</span>
              {showUnscheduled ? (
                <ChevronDown className="h-4 w-4 text-[#6B7280]" />
              ) : (
                <ChevronRight className="h-4 w-4 text-[#6B7280]" />
              )}
            </button>

            {showUnscheduled && (
              <div className="space-y-2 pb-4">
                {plan.unscheduled.length === 0 ? (
                  <p className="px-1 text-xs text-[#6B7280]">暂无未排期事项</p>
                ) : (
                  plan.unscheduled.map((ev) => (
                    <div
                      key={ev.id}
                      onClick={() => setActiveEvent(ev)}
                      className="flex cursor-pointer items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white px-4 py-3 text-sm shadow-sm"
                    >
                      <span className="font-medium text-[#111827]">{ev.title}</span>
                      <span className="text-xs text-[#6B7280]">{ev.estimated_minutes}m</span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}
      </main>

      {/* 轻量底部操作抽屉（Things 3 / Sunsama 风格） */}
      {activeEvent && (
        <div
          className="fixed inset-0 z-30 flex items-end justify-center bg-slate-900/30 backdrop-blur-[1px]"
          onClick={() => setActiveEvent(null)}
        >
          <div
            className="w-full max-w-[460px] rounded-t-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-slate-200" />
            <h3 className="text-base font-bold text-[#111827]">{activeEvent.title}</h3>
            <p className="mt-1 text-xs text-[#6B7280]">
              {activeEvent.start_time ? `${formatHHMM(activeEvent.start_time)} · ` : ""}
              预计 {activeEvent.estimated_minutes} 分钟
              {activeEvent.location ? ` · ${activeEvent.location}` : ""}
            </p>
            <div className="mt-4 grid grid-cols-2 gap-2.5 text-xs font-medium">
              {activeEvent.status !== "done" && (
                <button
                  type="button"
                  onClick={() => {
                    onCompleteEvent(activeEvent.id);
                    setActiveEvent(null);
                  }}
                  className="rounded-xl bg-[#10B981] py-2.5 text-white"
                >
                  标记已完成
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  const target = activeEvent;
                  setActiveEvent(null);
                  onOpenReflection(target);
                }}
                className="rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] py-2.5 text-[#111827]"
              >
                写复盘与耗时
              </button>
              <button
                type="button"
                onClick={() => {
                  const target = activeEvent;
                  setActiveEvent(null);
                  onOpenBriefing(target);
                }}
                className="inline-flex items-center justify-center gap-1 rounded-xl border border-blue-200 bg-blue-50 py-2.5 text-[#2563EB]"
              >
                <Sparkles className="h-3.5 w-3.5" />
                生成会前简报
              </button>
              <button
                type="button"
                onClick={() => {
                  const target = activeEvent;
                  setActiveEvent(null);
                  onDraftForEvent(target);
                }}
                className="rounded-xl border border-[#E5E7EB] bg-white py-2.5 text-[#111827]"
              >
                起草改期文案
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
