import { AlertTriangle, FileCode2, GitCommitHorizontal, History, Sparkles } from "lucide-react";
import type { BriefingCardPayload } from "../types";

interface BriefingCardProps {
  briefing: BriefingCardPayload;
}

export function BriefingCard({ briefing }: BriefingCardProps) {
  return (
    <div className="mt-3 rounded-2xl border border-amber-200 bg-gradient-to-br from-amber-50/90 to-white p-3.5 text-xs text-slate-800 shadow-sm">
      <div className="mb-2 flex items-center justify-between gap-2 border-b border-amber-200/70 pb-2">
        <div className="flex items-center gap-1.5 font-semibold text-amber-950">
          <Sparkles className="h-4 w-4 text-amber-600" />
          <span>会前作战简报 · {briefing.event_title}</span>
        </div>
        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
          3 源融合
        </span>
      </div>

      <div className="whitespace-pre-wrap rounded-xl border border-amber-100 bg-white/90 p-2.5 leading-relaxed text-slate-700">
        {briefing.briefing_markdown}
      </div>

      {briefing.previous_reflections.length > 0 && (
        <div className="mt-2.5 rounded-xl bg-rose-50/70 p-2.5 text-[11px] text-rose-900">
          <div className="mb-1 flex items-center gap-1 font-semibold">
            <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
            历史复盘与待办遗留（knowledge-mcp）
          </div>
          {briefing.previous_reflections.map((r) => (
            <div key={r.reflection_id} className="mt-1">
              <span className="font-medium">{r.event_title}：</span>
              <span>{r.summary}</span>
            </div>
          ))}
        </div>
      )}

      {briefing.workspace_evidence.length > 0 && (
        <div className="mt-2.5 rounded-xl bg-slate-50 p-2.5 text-[11px] text-slate-700">
          <div className="mb-1 flex items-center gap-1 font-semibold text-slate-900">
            <GitCommitHorizontal className="h-3.5 w-3.5 text-blue-600" />
            本周代码 Commit 与文档改动（workspace-mcp）
          </div>
          <div className="space-y-1">
            {briefing.workspace_evidence.slice(0, 4).map((ev, idx) => (
              <div key={`${ev.ref_id}-${idx}`} className="flex items-start gap-1.5">
                <FileCode2 className="mt-0.5 h-3 w-3 shrink-0 text-slate-400" />
                <span className="break-all">
                  {ev.linked ? "[已关联] " : ""}
                  {ev.title}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {briefing.ledger_changes.length > 0 && (
        <div className="mt-2 flex items-center gap-1.5 text-[10px] text-slate-500">
          <History className="h-3 w-3" />
          <span>
            承诺账本轨迹：共 {briefing.ledger_changes.length} 版（最新 v
            {briefing.ledger_changes[briefing.ledger_changes.length - 1]?.version}）
          </span>
        </div>
      )}
    </div>
  );
}