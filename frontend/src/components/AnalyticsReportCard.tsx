import { useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  Check,
  Clock,
  Copy,
  FileText,
  Loader2,
  Sparkles,
} from "lucide-react";
import type {
  CapacityTradeoffProposal,
  WeeklyAnalyticsResponse,
  WeeklyReportResponse,
} from "../types";

interface AnalyticsReportCardProps {
  analytics?: WeeklyAnalyticsResponse | null;
  report?: WeeklyReportResponse | null;
  reportLoading?: boolean;
  planABusyDate?: string | null;
  onGenerateReport?: (weekOffset: number) => void;
  onApplyPlanA?: (proposal: CapacityTradeoffProposal) => void;
}

export function AnalyticsReportCard({
  analytics,
  report,
  reportLoading = false,
  planABusyDate = null,
  onGenerateReport,
  onApplyPlanA,
}: AnalyticsReportCardProps) {
  const [copied, setCopied] = useState(false);

  const handleCopyReport = async () => {
    if (!report) return;
    await navigator.clipboard.writeText(report.report_markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="mt-3 space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs text-slate-800">
      {/* 1. 本周每日个人带宽容量负载 */}
      {analytics && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-semibold text-slate-900">
              <BarChart3 className="h-4 w-4 text-blue-600" />
              <span>
                个人带宽容量分析（{analytics.week_start} ~ {analytics.week_end}）
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded bg-white px-2 py-0.5 text-[11px] text-slate-600 shadow-sm">
                上限 {Math.round(analytics.daily_capacity_minutes / 60)}h/天
              </span>
              {!report && onGenerateReport && (
                <button
                  type="button"
                  disabled={reportLoading}
                  onClick={() => onGenerateReport(analytics.week_offset)}
                  className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-blue-600 disabled:opacity-50"
                >
                  {reportLoading ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <Sparkles className="h-3 w-3" />
                  )}
                  生成本周周报草稿
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-7">
            {analytics.days.map((day) => {
              const pct = Math.round(day.load_ratio * 100);
              const barPct = Math.min(100, pct);
              const barCls =
                day.status === "overloaded"
                  ? "bg-rose-500"
                  : day.status === "warning"
                  ? "bg-amber-500"
                  : "bg-emerald-500";
              return (
                <div
                  key={day.date}
                  className={`rounded-lg border p-2 ${
                    day.status === "overloaded"
                      ? "border-rose-300 bg-rose-50/70"
                      : day.is_today
                      ? "border-blue-300 bg-blue-50/50"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-semibold text-slate-800">{day.weekday_label}</span>
                    <span
                      className={
                        day.status === "overloaded"
                          ? "font-bold text-rose-600"
                          : "text-slate-500"
                      }
                    >
                      {pct}%
                    </span>
                  </div>
                  <div className="mt-1 text-[10px] text-slate-400">{day.date.slice(5)}</div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div className={`h-full ${barCls}`} style={{ width: `${barPct}%` }} />
                  </div>
                  <div className="mt-1 text-[10px] text-slate-500">
                    {(day.scheduled_minutes / 60).toFixed(1)}h · {day.event_count}项
                  </div>
                </div>
              );
            })}
          </div>

          {/* 超载日建议取舍面板 */}
          {analytics.days
            .filter((d) => d.overload_proposal !== null)
            .map((day) => {
              const prop = day.overload_proposal!;
              return (
                <div
                  key={day.date}
                  className="rounded-lg border border-rose-200 bg-rose-50/80 p-2.5 text-[11px]"
                >
                  <div className="mb-1 flex items-center gap-1 font-semibold text-rose-800">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    <span>
                      {day.date}（{day.weekday_label}）已超载 {prop.overtime_hours} 小时
                    </span>
                  </div>
                  <p className="text-slate-700">{prop.plan_a_summary}</p>
                  <p className="mt-0.5 text-slate-600">{prop.plan_b_summary}</p>
                  {prop.plan_a_defer_items.length > 0 && onApplyPlanA && (
                    <button
                      type="button"
                      disabled={planABusyDate === day.date}
                      onClick={() => onApplyPlanA(prop)}
                      className="mt-2 inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-emerald-700 disabled:opacity-50"
                    >
                      {planABusyDate === day.date && (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      )}
                      一键执行方案 A（顺延低优并起草沟通文案）
                    </button>
                  )}
                </div>
              );
            })}

          {/* 2. 预估 vs 实际工时校准 */}
          <div className="rounded-lg border border-violet-200/80 bg-white p-2.5">
            <div className="mb-1 flex items-center justify-between">
              <span className="inline-flex items-center gap-1 font-semibold text-violet-900">
                <Clock className="h-3.5 w-3.5 text-violet-600" />
                预估 vs 实际工时偏差校准
              </span>
              <span className="rounded bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700">
                建议系数 ×{analytics.duration_calibration.suggested_multiplier}（样本{" "}
                {analytics.duration_calibration.sample_count} 条）
              </span>
            </div>
            <p className="text-[11px] leading-relaxed text-slate-700">
              {analytics.duration_calibration.pacing_advice}
            </p>
          </div>
        </div>
      )}

      {/* 3. 自动周报草稿 */}
      {report && (
        <div className="rounded-lg border border-blue-200 bg-white p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
            <div className="flex items-center gap-1.5 font-semibold text-slate-900">
              <FileText className="h-4 w-4 text-blue-600" />
              <span>
                自动周报草稿（{report.week_start} ~ {report.week_end}）
              </span>
            </div>
            <button
              type="button"
              onClick={handleCopyReport}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700 transition hover:bg-slate-100"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-emerald-600" />
                  已复制
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  复制 Markdown
                </>
              )}
            </button>
          </div>
          <div className="mb-2 flex flex-wrap gap-1.5 text-[10px]">
            <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-700">
              已完成 {report.completed_count}
            </span>
            <span className="rounded bg-blue-50 px-1.5 py-0.5 text-blue-700">
              进行中 {report.in_progress_count}
            </span>
            <span className="rounded bg-rose-50 px-1.5 py-0.5 text-rose-700">
              阻塞 {report.blocked_count}
            </span>
            <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-indigo-700">
              下周计划 {report.next_week_count}
            </span>
            <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-800">
              代码/文档证据 {report.evidence_count}
            </span>
          </div>
          <pre className="max-h-72 overflow-y-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-2.5 font-sans text-[11px] leading-relaxed text-slate-800">
            {report.report_markdown}
          </pre>
        </div>
      )}
    </div>
  );
}