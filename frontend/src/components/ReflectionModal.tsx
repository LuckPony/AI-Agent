import React, { useState } from "react";
import { BookOpen, Loader2, X } from "lucide-react";
import type { EventRecord } from "../types";

interface ReflectionModalProps {
  event: EventRecord | null;
  busy: boolean;
  onSubmit: (payload: {
    summary: string;
    open_issues: string[];
    actual_minutes: number | null;
    category: string;
  }) => Promise<void>;
  onClose: () => void;
}

export function ReflectionModal({
  event,
  busy,
  onSubmit,
  onClose,
}: ReflectionModalProps) {
  const [summary, setSummary] = useState("");
  const [issuesText, setIssuesText] = useState("");
  const [actualMinutes, setActualMinutes] = useState<string>(
    event ? String(event.actual_minutes ?? event.estimated_minutes) : "60"
  );
  const [category, setCategory] = useState("meeting");

  if (!event) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!summary.trim() || busy) return;
    const parsedMinutes = actualMinutes.trim() ? Number(actualMinutes) : null;
    const openIssues = issuesText
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);

    await onSubmit({
      summary: summary.trim(),
      open_issues: openIssues,
      actual_minutes:
        parsedMinutes && !Number.isNaN(parsedMinutes) && parsedMinutes > 0
          ? Math.round(parsedMinutes)
          : null,
      category,
    });
    setSummary("");
    setIssuesText("");
  };

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-violet-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              记录事件复盘与实际耗时
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3 p-4 text-xs">
          <div className="rounded-xl bg-slate-50 px-3 py-2 text-slate-700">
            <div className="font-semibold text-slate-900">{event.title}</div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              预估耗时：{event.estimated_minutes} 分钟 · 提交后自动写入 pgvector 知识库并核销完成
            </div>
          </div>

          <div>
            <label className="mb-1 block font-medium text-slate-700">
              感悟总结 / 关键结论 *
            </label>
            <textarea
              rows={3}
              required
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              placeholder="例如：导师认可了第三章实验架构，但指出消融实验缺少基线对比..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs outline-none focus:border-violet-500 focus:bg-white"
            />
          </div>

          <div>
            <label className="mb-1 block font-medium text-slate-700">
              遗留问题清单（每行一条，可选）
            </label>
            <textarea
              rows={2}
              value={issuesText}
              onChange={(e) => setIssuesText(e.target.value)}
              placeholder={"补齐单模态基线对比实验\n确认 MCP Server 超时重试阈值"}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs outline-none focus:border-violet-500 focus:bg-white"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block font-medium text-slate-700">
                实际耗时（分钟）
              </label>
              <input
                type="number"
                min={1}
                max={1440}
                value={actualMinutes}
                onChange={(e) => setActualMinutes(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs outline-none focus:border-violet-500 focus:bg-white"
              />
            </div>

            <div>
              <label className="mb-1 block font-medium text-slate-700">
                复盘分类
              </label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs outline-none focus:border-violet-500 focus:bg-white"
              >
                <option value="meeting">组会/会议</option>
                <option value="research">科研/实验</option>
                <option value="interview">面试/求职</option>
                <option value="general">通用事项</option>
              </select>
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={busy || !summary.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3.5 py-1.5 font-medium text-white hover:bg-violet-700 disabled:opacity-50"
            >
              {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              写入知识库
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}