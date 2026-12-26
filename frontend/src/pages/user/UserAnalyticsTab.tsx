import { useState } from "react";
import { Check, ChevronRight, Copy, Loader2, X } from "lucide-react";
import type {
  CapacityTradeoffProposal,
  WeeklyAnalyticsResponse,
  WeeklyReportResponse,
} from "../../types";

interface UserAnalyticsTabProps {
  analytics: WeeklyAnalyticsResponse | null;
  report: WeeklyReportResponse | null;
  weekOffset: number;
  loadingReport: boolean;
  applyingPlanA: boolean;
  onChangeWeek: (offset: number) => void;
  onGenerateReport: () => void;
  onApplyPlanA: (proposal: CapacityTradeoffProposal) => void;
}

export function UserAnalyticsTab({
  analytics,
  report,
  weekOffset,
  loadingReport,
  applyingPlanA,
  onChangeWeek,
  onGenerateReport,
  onApplyPlanA,
}: UserAnalyticsTabProps) {
  const [showReportModal, setShowReportModal] = useState(false);
  const [copied, setCopied] = useState(false);

  const cal = analytics?.duration_calibration;
  const overloadedDay = analytics?.days.find((d) => d.overload_proposal !== null) ?? null;
  const biasPct = cal ? Math.round(cal.avg_bias_ratio * 100) : 0;
  const maxDur = Math.max(cal?.avg_estimated_minutes ?? 60, cal?.avg_actual_minutes ?? 60, 1);

  const handleCopy = async () => {
    if (!report) return;
    await navigator.clipboard.writeText(report.report_markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="flex h-full flex-col bg-[#F7F8FA]">
      <header className="flex shrink-0 items-center justify-between border-b border-[#E5E7EB]/80 bg-white px-5 py-3.5">
        <h1 className="text-[19px] font-bold tracking-tight text-[#111827]">智能分析</h1>
        <select
          value={weekOffset}
          onChange={(e) => onChangeWeek(Number(e.target.value))}
          className="rounded-full border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-1 text-xs font-medium text-[#111827] outline-none"
        >
          <option value={0}>本周</option>
          <option value={-1}>上周</option>
          <option value={1}>下周</option>
        </select>
      </header>

      <main className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {/* Card 1: 本周负荷分布 */}
        <section className="rounded-[18px] border border-[#E5E7EB] bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
          <div className="flex items-center justify-between">
            <h2 className="text-[15px] font-semibold text-[#111827]">本周负荷分布</h2>
            <span className="text-xs text-[#6B7280]">
              每日上限 {Math.round((analytics?.daily_capacity_minutes ?? 480) / 60)}h
            </span>
          </div>

          <div className="relative mt-5 h-32">
            {/* 100% 参考虚线 */}
            <div className="pointer-events-none absolute inset-x-0 top-[24%] flex items-center">
              <div className="flex-1 border-t border-dashed border-slate-300" />
              <span className="ml-1.5 text-[10px] text-[#6B7280]">100%</span>
            </div>

            <div className="grid h-full grid-cols-7 items-end gap-2 pr-8">
              {(analytics?.days ?? []).map((day) => {
                const pct = Math.round(day.load_ratio * 100);
                const heightPct = Math.max(8, Math.min(100, Math.round((pct / 130) * 100)));
                const barCls =
                  day.status === "overloaded"
                    ? "bg-[#F43F5E]"
                    : day.status === "warning"
                    ? "bg-amber-400"
                    : day.is_today
                    ? "bg-[#2563EB]"
                    : pct >= 55
                    ? "bg-[#10B981]"
                    : "bg-[#2563EB]/85";
                return (
                  <div key={day.date} className="flex h-full flex-col items-center justify-end gap-1.5">
                    <span
                      className={`text-[10px] font-semibold ${
                        day.status === "overloaded" ? "text-[#F43F5E]" : "text-transparent"
                      }`}
                    >
                      {pct}%
                    </span>
                    <div
                      className={`w-full max-w-[26px] rounded-t-lg transition-all ${barCls}`}
                      style={{ height: `${heightPct}%` }}
                    />
                    <span className="text-[11px] text-[#6B7280]">
                      {day.weekday_label.replace("周", "")}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>

          {overloadedDay?.overload_proposal ? (
            <div className="mt-4 flex items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs">
              <div className="flex items-center gap-1.5 text-[#111827]">
                <span className="h-2 w-2 shrink-0 rounded-full bg-[#F43F5E]" />
                <span>
                  {overloadedDay.weekday_label}超载 {overloadedDay.overload_proposal.overtime_hours}{" "}
                  小时，建议顺延 {overloadedDay.overload_proposal.plan_a_defer_items.length || 1} 项低优事项
                </span>
              </div>
              {overloadedDay.overload_proposal.plan_a_defer_items.length > 0 && (
                <button
                  type="button"
                  disabled={applyingPlanA}
                  onClick={() => onApplyPlanA(overloadedDay.overload_proposal!)}
                  className="inline-flex shrink-0 items-center font-medium text-[#2563EB]"
                >
                  {applyingPlanA ? "调整中..." : "去调整"}
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ) : (
            <div className="mt-4 border-t border-slate-100 pt-3 text-xs text-[#6B7280]">
              本周日程负荷均衡，没有超载风险。
            </div>
          )}
        </section>

        {/* Card 2: 工时预估校准 */}
        <section className="rounded-[18px] border border-[#E5E7EB] bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
          <h2 className="text-[15px] font-semibold text-[#111827]">工时预估校准</h2>

          <div className="mt-3 grid grid-cols-2 gap-4">
            <div>
              <div className="text-xs text-[#6B7280]">平均偏差</div>
              <div className="mt-0.5 text-2xl font-bold text-amber-500">
                {biasPct > 0 ? `+${biasPct}%` : `${biasPct}%`}
              </div>
            </div>
            <div>
              <div className="text-xs text-[#6B7280]">建议系数</div>
              <div className="mt-0.5 text-2xl font-bold text-[#2563EB]">
                ×{cal?.suggested_multiplier ?? 1.0}
              </div>
            </div>
          </div>

          <div className="mt-4 space-y-2.5 text-xs">
            <div className="flex items-center gap-3">
              <span className="w-20 shrink-0 text-[#6B7280]">
                预估均时 {Math.round(cal?.avg_estimated_minutes ?? 0)}m
              </span>
              <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-slate-400"
                  style={{
                    width: `${Math.max(
                      6,
                      Math.round(((cal?.avg_estimated_minutes ?? 0) / maxDur) * 100)
                    )}%`,
                  }}
                />
              </div>
            </div>
            <div className="flex items-center gap-3">
              <span className="w-20 shrink-0 text-[#6B7280]">
                实际均时 {Math.round(cal?.avg_actual_minutes ?? 0)}m
              </span>
              <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                <div
                  className="h-full rounded-full bg-amber-400"
                  style={{
                    width: `${Math.max(
                      6,
                      Math.round(((cal?.avg_actual_minutes ?? 0) / maxDur) * 100)
                    )}%`,
                  }}
                />
              </div>
            </div>
          </div>

          <p className="mt-3.5 text-xs leading-relaxed text-[#6B7280]">
            {cal?.pacing_advice ?? "完成日程后填写实际耗时，系统将自动校准你的排期节奏。"}
          </p>
        </section>

        {/* Card 3: 自动周报草稿 */}
        <section className="rounded-[18px] border border-[#E5E7EB] bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
          <h2 className="text-[15px] font-semibold text-[#111827]">自动周报草稿</h2>
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold text-[#111827]">
              {report ? `${report.week_start.slice(5)} ~ ${report.week_end.slice(5)} 周报` : "本周总结草稿"}
            </span>
            <div className="flex items-center gap-1.5 text-[11px]">
              <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-medium text-[#10B981]">
                已完成 {report?.completed_count ?? 0} 项
              </span>
              <span className="rounded-full bg-blue-50 px-2.5 py-0.5 font-medium text-[#2563EB]">
                关联证据 {report?.evidence_count ?? 0} 条
              </span>
            </div>
          </div>

          <div className="mt-3 space-y-1 text-xs leading-relaxed text-[#6B7280]">
            {report ? (
              report.report_markdown
                .split("\n")
                .filter((line) => line.trim() && !line.startsWith("# "))
                .slice(0, 3)
                .map((line, i) => (
                  <p key={i} className="truncate">
                    {line.replace(/^##\s*/, "").replace(/\*\*/g, "")}
                  </p>
                ))
            ) : (
              <>
                <p>一、本周产出：自动汇总已完成日程与代码提交</p>
                <p>二、风险与待办：识别阻塞项与高负荷预警</p>
                <p>三、下周计划：整理已排期核心重点与工时建议</p>
              </>
            )}
          </div>

          <button
            type="button"
            disabled={loadingReport}
            onClick={() => {
              if (report) {
                setShowReportModal(true);
              } else {
                onGenerateReport();
              }
            }}
            className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-[#2563EB] py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-50"
          >
            {loadingReport && <Loader2 className="h-4 w-4 animate-spin" />}
            {report ? "查看并一键复制周报" : "生成本周周报草稿"}
          </button>
        </section>
      </main>

      {showReportModal && report && (
        <div
          className="fixed inset-0 z-30 flex items-end justify-center bg-slate-900/35 backdrop-blur-[1px] sm:items-center sm:p-4"
          onClick={() => setShowReportModal(false)}
        >
          <div
            className="flex max-h-[82vh] w-full max-w-lg flex-col rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">周报草稿预览</h3>
              <button
                type="button"
                onClick={() => setShowReportModal(false)}
                className="rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <pre className="flex-1 overflow-y-auto whitespace-pre-wrap rounded-2xl bg-[#F7F8FA] p-3.5 font-sans text-xs leading-relaxed text-[#111827]">
              {report.report_markdown}
            </pre>
            <button
              type="button"
              onClick={handleCopy}
              className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#2563EB] py-2.5 text-sm font-medium text-white"
            >
              {copied ? (
                <>
                  <Check className="h-4 w-4" />
                  已复制到剪贴板
                </>
              ) : (
                <>
                  <Copy className="h-4 w-4" />
                  一键复制 Markdown
                </>
              )}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
