import { ArrowRightCircle, CheckCircle2, Moon, XCircle } from "lucide-react";
import type { EventRecord } from "../types";

interface RolloverCardProps {
  date: string;
  events: EventRecord[];
  busyId: string | null;
  onAction: (
    eventId: string,
    action: "postpone_tomorrow" | "complete" | "cancel"
  ) => void;
}

export function RolloverCard({ date, events, busyId, onAction }: RolloverCardProps) {
  return (
    <div className="mt-3 rounded-2xl border border-indigo-200 bg-indigo-50/70 p-3.5 text-xs text-slate-800 shadow-sm">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5 font-semibold text-indigo-950">
          <Moon className="h-4 w-4 text-indigo-600" />
          <span>晚间结转轻提示（{date}）</span>
        </div>
        <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-medium text-indigo-800">
          未完成 {events.length} 项
        </span>
      </div>

      {events.length === 0 ? (
        <p className="py-2 text-slate-600">今日日程已全部勾掉，无僵尸残留！</p>
      ) : (
        <div className="space-y-2">
          {events.map((ev) => {
            const isBusy = busyId === ev.id;
            return (
              <div
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-100 bg-white p-2.5"
              >
                <div className="min-w-0 flex-1">
                  <div className="font-semibold text-slate-900">{ev.title}</div>
                  {ev.start_time && (
                    <div className="text-[11px] text-slate-500">
                      原定 {ev.start_time.slice(11, 16)} · 预估 {ev.estimated_minutes}m
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onAction(ev.id, "postpone_tomorrow")}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    <ArrowRightCircle className="h-3 w-3" />
                    顺延明天
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onAction(ev.id, "complete")}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    核销
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onAction(ev.id, "cancel")}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-100 disabled:opacity-50"
                  >
                    <XCircle className="h-3 w-3" />
                    取消
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}