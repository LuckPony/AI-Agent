import { useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Loader2,
  Plus,
  Sparkles,
} from "lucide-react";
import type { EventRecord, MonthlyCalendarResponse, WeeklyPlanResponse } from "../../types";

type ScheduleViewMode = "day" | "week" | "month";

const WEEKDAY_HEADERS = ["日", "一", "二", "三", "四", "五", "六"];

interface UserWeeklyTabProps {
  plan: WeeklyPlanResponse | null;
  monthlyCalendar: MonthlyCalendarResponse | null;
  monthlyLoading: boolean;
  monthCursor: { year: number; month: number };
  dailyCapacityMinutes: number;
  weekOffset: number;
  onChangeWeek: (offset: number) => void;
  onChangeMonth: (year: number, month: number) => void;
  onAddEventViaChat: () => void;
  onCompleteEvent: (eventId: string) => void;
  onOpenBriefing: (ev: EventRecord) => void;
  onOpenReflection: (ev: EventRecord) => void;
  onDraftForEvent: (ev: EventRecord) => void;
}

function parseYmd(dateStr: string): Date {
  const [y, m, d] = dateStr.split("-").map(Number);
  return new Date(y || 2026, (m || 1) - 1, d || 1);
}

function getTodayYmd(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/** 从本月 1 号开始计时的本月第几周（按周日作为一周第一天对齐） */
function getWeekOfMonth(dateStr: string): number {
  const [y, m, d] = dateStr.split("-").map(Number);
  if (!y || !m || !d) return 1;
  const firstDayWeekday = new Date(y, m - 1, 1).getDay();
  return Math.floor((d + firstDayWeekday - 1) / 7) + 1;
}

function getSundayOfWeek(d: Date): Date {
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  copy.setDate(copy.getDate() - copy.getDay());
  return copy;
}

function computeSundayWeekOffset(targetDateStr: string): number {
  const todaySunday = getSundayOfWeek(new Date());
  const targetSunday = getSundayOfWeek(parseYmd(targetDateStr));
  const diffDays = Math.round((targetSunday.getTime() - todaySunday.getTime()) / 86400000);
  return Math.max(-12, Math.min(12, Math.round(diffDays / 7)));
}

function formatHHMM(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function UserWeeklyTab({
  plan,
  monthlyCalendar,
  monthlyLoading,
  monthCursor,
  dailyCapacityMinutes,
  weekOffset,
  onChangeWeek,
  onChangeMonth,
  onAddEventViaChat,
  onCompleteEvent,
  onOpenBriefing,
  onOpenReflection,
  onDraftForEvent,
}: UserWeeklyTabProps) {
  const [viewMode, setViewMode] = useState<ScheduleViewMode>("day");
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [pendingDateJump, setPendingDateJump] = useState<string | null>(null);
  const [showUnscheduled, setShowUnscheduled] = useState(false);
  const [activeEvent, setActiveEvent] = useState<EventRecord | null>(null);

  useEffect(() => {
    if (!plan || plan.days.length === 0) return;
    if (pendingDateJump) {
      if (plan.days.some((d) => d.date === pendingDateJump)) {
        setSelectedDate(pendingDateJump);
        setPendingDateJump(null);
      }
      return;
    }
    const stillExists = plan.days.some((d) => d.date === selectedDate);
    if (!stillExists) {
      const todayBucket = plan.days.find((d) => d.is_today) ?? plan.days[0];
      setSelectedDate(todayBucket.date);
    }
  }, [plan, selectedDate, pendingDateJump]);

  const activeDay =
    plan?.days.find((d) => d.date === selectedDate) ?? plan?.days[0] ?? null;

  const anchorDateStr = activeDay?.date ?? plan?.week_start ?? getTodayYmd();
  const monthNum = Number(anchorDateStr.slice(5, 7)) || new Date().getMonth() + 1;
  const weekOfMonth = getWeekOfMonth(anchorDateStr);

  const loadPct = activeDay
    ? Math.round((activeDay.total_estimated_minutes / Math.max(60, dailyCapacityMinutes)) * 100)
    : 0;
  const loadTone =
    loadPct > 100
      ? { label: `偏满 ${loadPct}%`, cls: "bg-rose-50 text-[#F43F5E]" }
      : loadPct >= 85
      ? { label: `较忙 ${loadPct}%`, cls: "bg-amber-50 text-amber-600" }
      : { label: `负载适中 ${loadPct}%`, cls: "bg-emerald-50 text-[#10B981]" };

  const handleStepPrev = () => {
    if (viewMode === "month") {
      if (monthCursor.month === 1) {
        onChangeMonth(monthCursor.year - 1, 12);
      } else {
        onChangeMonth(monthCursor.year, monthCursor.month - 1);
      }
    } else {
      onChangeWeek(weekOffset - 1);
    }
  };

  const handleStepNext = () => {
    if (viewMode === "month") {
      if (monthCursor.month === 12) {
        onChangeMonth(monthCursor.year + 1, 1);
      } else {
        onChangeMonth(monthCursor.year, monthCursor.month + 1);
      }
    } else {
      onChangeWeek(weekOffset + 1);
    }
  };

  const handleJumpToday = () => {
    const now = new Date();
    const todayStr = getTodayYmd();
    onChangeMonth(now.getFullYear(), now.getMonth() + 1);
    setPendingDateJump(todayStr);
    setSelectedDate(todayStr);
    onChangeWeek(0);
    if (viewMode === "month") {
      setViewMode("day");
    }
  };

  const handleSelectMonthDate = (dateStr: string) => {
    const targetOffset = computeSundayWeekOffset(dateStr);
    setPendingDateJump(dateStr);
    setSelectedDate(dateStr);
    onChangeWeek(targetOffset);
    setViewMode("day");
  };

  const handleSwitchMode = (mode: ScheduleViewMode) => {
    if (mode === "month") {
      const d = parseYmd(anchorDateStr);
      onChangeMonth(d.getFullYear(), d.getMonth() + 1);
    }
    setViewMode(mode);
  };

  const todayYmd = getTodayYmd();
  const firstWeekdayOfMonth = new Date(monthCursor.year, monthCursor.month - 1, 1).getDay();
  const daysInMonth = new Date(monthCursor.year, monthCursor.month, 0).getDate();
  const monthlyMap = new Map(
    (monthlyCalendar?.days ?? []).map((item) => [item.date, item])
  );

  return (
    <div className="flex h-full flex-col bg-[#F7F8FA]">
      {/* 顶栏（自动避开 iOS 灵动岛与状态栏） */}
      <header className="pt-safe-top shrink-0 border-b border-[#E5E7EB]/80 bg-white">
        <div className="px-5 pb-3 pt-3.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => handleSwitchMode(viewMode === "month" ? "day" : "month")}
              className="inline-flex items-center gap-1 rounded-xl px-1.5 py-0.5 text-[18px] font-bold tracking-tight text-[#111827] transition hover:bg-slate-100"
              title={viewMode === "month" ? "返回按日视图" : "点击展开月历选日期"}
            >
              <span>
                {viewMode === "month"
                  ? `${monthCursor.year}年${monthCursor.month}月`
                  : `${monthNum}月 · 第${weekOfMonth}周`}
              </span>
              <ChevronDown
                className={`h-4 w-4 text-[#6B7280] transition-transform ${
                  viewMode === "month" ? "rotate-180" : ""
                }`}
              />
            </button>
            <button
              type="button"
              onClick={handleStepPrev}
              className="rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
              title={viewMode === "month" ? "上个月" : "上一周"}
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={handleStepNext}
              className="rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
              title={viewMode === "month" ? "下个月" : "下一周"}
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleJumpToday}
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

        {/* 日 / 周 / 月 三视图切换器 */}
        <div className="mt-3 grid grid-cols-3 rounded-xl bg-[#F3F4F6] p-1 text-xs font-medium">
          {(
            [
              { key: "day", label: "按日" },
              { key: "week", label: "按周" },
              { key: "month", label: "按月" },
            ] as const
          ).map((item) => {
            const active = viewMode === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => handleSwitchMode(item.key)}
                className={`rounded-lg py-1.5 transition ${
                  active
                    ? "bg-white text-[#111827] shadow-sm"
                    : "text-[#6B7280] hover:text-[#111827]"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        {/* 按日模式：周日 ~ 周六 7天横条 */}
        {viewMode === "day" && plan && (
          <div className="mt-3 grid grid-cols-7 gap-1">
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
        </div>
      </header>

      {/* 主体内容区 */}
      <main className="scroll-area-touch flex-1 space-y-3.5 overflow-y-auto px-4 py-4">
        {/* ================= 视图 1：按日视图 ================= */}
        {viewMode === "day" && (
          <>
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
                          <span>已绑定设备日志：{ev.probe_log_alias}</span>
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
                        会前提醒
                      </button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </>
        )}

        {/* ================= 视图 2：按周全景视图 ================= */}
        {viewMode === "week" && plan && (
          <>
            <div className="flex items-center justify-between px-1 text-xs text-[#6B7280]">
              <span>
                {plan.week_start.slice(5)} ~ {plan.week_end.slice(5)} · 共 {plan.total_events} 项安排
              </span>
              <span>总计 {(plan.total_estimated_minutes / 60).toFixed(1)} 小时</span>
            </div>

            <div className="space-y-2.5">
              {plan.days.map((day) => {
                const pct = Math.round(
                  (day.total_estimated_minutes / Math.max(60, dailyCapacityMinutes)) * 100
                );
                return (
                  <div
                    key={day.date}
                    className={`rounded-2xl border bg-white p-3.5 shadow-[0_2px_10px_rgba(15,23,42,0.03)] ${
                      day.is_today ? "border-blue-300 ring-1 ring-blue-100" : "border-[#E5E7EB]"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedDate(day.date);
                        setViewMode("day");
                      }}
                      className="flex w-full items-center justify-between text-left"
                    >
                      <div className="flex items-center gap-2">
                        <span
                          className={`text-sm font-bold ${
                            day.is_today ? "text-[#2563EB]" : "text-[#111827]"
                          }`}
                        >
                          {day.weekday_label}
                        </span>
                        <span className="text-xs text-[#6B7280]">{day.date.slice(5)}</span>
                        {day.is_today && (
                          <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-semibold text-[#2563EB]">
                            今天
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2 text-[11px]">
                        {day.events.length > 0 ? (
                          <>
                            <span className="text-[#6B7280]">
                              {day.events.length} 项 · {(day.total_estimated_minutes / 60).toFixed(1)}h
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 font-medium ${
                                pct > 100
                                  ? "bg-rose-50 text-[#F43F5E]"
                                  : pct >= 85
                                  ? "bg-amber-50 text-amber-600"
                                  : "bg-emerald-50 text-[#10B981]"
                              }`}
                            >
                              {pct}%
                            </span>
                          </>
                        ) : (
                          <span className="text-[#9CA3AF]">无安排</span>
                        )}
                      </div>
                    </button>

                    {day.events.length > 0 && (
                      <div className="mt-2.5 space-y-1.5 border-t border-[#F1F5F9] pt-2.5">
                        {day.events.map((ev) => {
                          const isDone = ev.status === "done";
                          const isHigh = ev.authority_level === "high" || ev.is_hard_ddl;
                          return (
                            <div
                              key={ev.id}
                              onClick={() => setActiveEvent(ev)}
                              className="flex cursor-pointer items-center justify-between gap-2 rounded-xl bg-[#F7F8FA] px-3 py-2 text-xs transition hover:bg-blue-50/70"
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                <span
                                  className={`h-2 w-2 shrink-0 rounded-full ${
                                    isDone
                                      ? "bg-[#10B981]"
                                      : isHigh
                                      ? "bg-[#F43F5E]"
                                      : "bg-[#2563EB]"
                                  }`}
                                />
                                <span className="shrink-0 font-mono text-[11px] text-[#6B7280]">
                                  {formatHHMM(ev.start_time) || "全天"}
                                </span>
                                <span
                                  className={`truncate font-medium ${
                                    isDone ? "text-[#9CA3AF] line-through" : "text-[#111827]"
                                  }`}
                                >
                                  {ev.title}
                                </span>
                              </div>
                              {isDone && (
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#10B981]" />
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )}

        {/* ================= 视图 3：按月视图（每日仅显示任务数） ================= */}
        {viewMode === "month" && (
          <div className="rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
            <div className="mb-3 grid grid-cols-7 text-center text-[11px] font-medium text-[#6B7280]">
              {WEEKDAY_HEADERS.map((label) => (
                <div key={label} className="py-1">
                  {label}
                </div>
              ))}
            </div>

            {monthlyLoading ? (
              <div className="flex items-center justify-center py-16 text-xs text-[#6B7280]">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#2563EB]" />
                正在加载月历...
              </div>
            ) : (
              <div className="grid grid-cols-7 gap-1.5">
                {Array.from({ length: firstWeekdayOfMonth }).map((_, idx) => (
                  <div key={`blank-${idx}`} className="h-14" />
                ))}
                {Array.from({ length: daysInMonth }).map((_, idx) => {
                  const dayNum = idx + 1;
                  const dateStr = `${monthCursor.year}-${String(monthCursor.month).padStart(
                    2,
                    "0"
                  )}-${String(dayNum).padStart(2, "0")}`;
                  const info = monthlyMap.get(dateStr);
                  const count = info?.event_count ?? 0;
                  const isToday = dateStr === todayYmd;
                  const isSelected = dateStr === selectedDate;

                  return (
                    <button
                      key={dateStr}
                      type="button"
                      onClick={() => handleSelectMonthDate(dateStr)}
                      className={`flex h-14 flex-col items-center justify-between rounded-2xl border py-2 transition ${
                        isSelected
                          ? "border-[#2563EB] bg-[#2563EB] text-white shadow-sm"
                          : isToday
                          ? "border-blue-200 bg-blue-50/80 text-[#2563EB]"
                          : "border-transparent bg-[#F7F8FA]/80 text-[#111827] hover:border-[#E5E7EB] hover:bg-slate-100"
                      }`}
                    >
                      <span className="text-sm font-semibold leading-none">{dayNum}</span>
                      {count > 0 ? (
                        <span
                          className={`inline-flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[11px] font-bold leading-none ${
                            isSelected
                              ? "bg-white/25 text-white"
                              : info?.has_high_authority
                              ? "bg-rose-100 text-[#F43F5E]"
                              : "bg-blue-100 text-[#2563EB]"
                          }`}
                        >
                          {count}
                        </span>
                      ) : (
                        <span className="h-5" />
                      )}
                    </button>
                  );
                })}
              </div>
            )}

            <p className="mt-4 text-center text-[11px] text-[#9CA3AF]">
              数字表示当日任务数量 · 点击任意日期查看当天详情
            </p>
          </div>
        )}

        {/* 可折叠未排期事项（按日 / 按周模式下显示） */}
        {viewMode !== "month" && plan && (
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

      {/* 轻量底部操作抽屉 */}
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
                生成会前提醒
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