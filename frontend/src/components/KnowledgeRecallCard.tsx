import { AlertCircle, BookMarked, Clock } from "lucide-react";
import type { KnowledgeRecallItem } from "../types";

interface KnowledgeRecallCardProps {
  items: KnowledgeRecallItem[];
}

export function KnowledgeRecallCard({ items }: KnowledgeRecallCardProps) {
  if (items.length === 0) return null;

  return (
    <div className="mt-3 rounded-2xl border border-violet-200 bg-violet-50/70 p-3.5 text-xs text-slate-800 shadow-sm">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5 font-semibold text-violet-950">
          <BookMarked className="h-4 w-4 text-violet-600" />
          <span>knowledge-mcp 召回历史复盘（pgvector）</span>
        </div>
        <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-medium text-violet-800">
          命中 {items.length} 条
        </span>
      </div>

      <div className="space-y-2">
        {items.map((item) => {
          const scorePct = Math.round(item.score * 100);
          return (
            <div
              key={item.reflection_id}
              className="rounded-xl border border-violet-100 bg-white p-2.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-900">
                  {item.event_title}
                </span>
                <span className="shrink-0 rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-semibold text-violet-700">
                  相关度 {scorePct}%
                </span>
              </div>

              <p className="mt-1 whitespace-pre-wrap leading-relaxed text-slate-700">
                {item.summary}
              </p>

              {item.open_issues.length > 0 && (
                <div className="mt-2 rounded-lg bg-amber-50/80 p-2 text-[11px] text-amber-900">
                  <div className="mb-1 flex items-center gap-1 font-semibold">
                    <AlertCircle className="h-3 w-3 text-amber-600" />
                    遗留问题
                  </div>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {item.open_issues.map((issue, idx) => (
                      <li key={idx}>{issue}</li>
                    ))}
                  </ul>
                </div>
              )}

              {item.actual_minutes !== null && (
                <div className="mt-1.5 flex items-center gap-1 text-[10px] text-slate-500">
                  <Clock className="h-3 w-3" />
                  <span>
                    实际耗时 {item.actual_minutes}m
                    {item.estimated_minutes !== null
                      ? `（预估 ${item.estimated_minutes}m）`
                      : ""}
                  </span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}