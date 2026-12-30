import { useEffect, useState } from "react";
import {
  Check,
  FileText,
  GitCommitHorizontal,
  Link2,
  Loader2,
  RefreshCw,
  X,
} from "lucide-react";
import { fetchEventEvidence, fetchWorkspaceEvidence, linkWorkspaceEvidence } from "../api/chat";
import type { EventRecord, WorkspaceEvidenceItem } from "../types";

interface WorkspaceEvidenceModalProps {
  event: EventRecord | null;
  onClose: () => void;
}

export function WorkspaceEvidenceModal({ event, onClose }: WorkspaceEvidenceModalProps) {
  const [items, setItems] = useState<WorkspaceEvidenceItem[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const [linkedRefs, setLinkedRefs] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [linkingRef, setLinkingRef] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadData = async (ev: EventRecord) => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [feed, existing] = await Promise.all([
        fetchWorkspaceEvidence(7),
        fetchEventEvidence(ev.id),
      ]);
      setItems(feed.items);
      setNotes(feed.notes);
      setLinkedRefs(new Set(existing.map((x) => `${x.source}:${x.ref_id}`)));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "加载工作区改动失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (event) {
      loadData(event);
    }
  }, [event]);

  if (!event) return null;

  const handleLink = async (item: WorkspaceEvidenceItem) => {
    const key = `${item.source}:${item.ref_id}`;
    setLinkingRef(key);
    setErrorMsg(null);
    try {
      await linkWorkspaceEvidence(event.id, item);
      setLinkedRefs((prev) => new Set(prev).add(key));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "关联证据失败");
    } finally {
      setLinkingRef(null);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/45 p-4 backdrop-blur-[1px]">
      <div className="flex max-h-[82vh] w-full max-w-lg flex-col rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-slate-900">
              关联代码与文档 · {event.title}
            </h3>
            <p className="text-[11px] text-slate-500">
              经 workspace-mcp（只读白名单）拉取本周 Commit 与文档改动
            </p>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => loadData(event)}
              disabled={loading}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              title="重新拉取"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-4 text-xs">
          {errorMsg && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-700">
              {errorMsg}
            </div>
          )}
          {notes.length > 0 && (
            <div className="rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
              {notes.join("；")}
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              正在拉取本周工作区改动...
            </div>
          ) : items.length === 0 ? (
            <p className="py-10 text-center text-slate-400">
              近 7 天暂无可关联的 Commit 或白名单文档改动
            </p>
          ) : (
            items.map((item) => {
              const key = `${item.source}:${item.ref_id}`;
              const isLinked = linkedRefs.has(key);
              const isBusy = linkingRef === key;
              const isCode = item.source === "github" || item.source === "local_git";
              return (
                <div
                  key={key}
                  className="flex items-start justify-between gap-2 rounded-xl border border-slate-200 p-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                      {isCode ? (
                        <GitCommitHorizontal className="h-3.5 w-3.5 shrink-0 text-blue-600" />
                      ) : (
                        <FileText className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      )}
                      <span className="truncate">{item.title}</span>
                    </div>
                    {item.summary && (
                      <p className="mt-1 line-clamp-2 text-[11px] text-slate-600">
                        {item.summary}
                      </p>
                    )}
                    <div className="mt-1 text-[10px] text-slate-400">
                      {item.source} · {item.ref_id}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={isLinked || isBusy}
                    onClick={() => handleLink(item)}
                    className={`inline-flex shrink-0 items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition ${
                      isLinked
                        ? "border border-emerald-200 bg-emerald-50 text-emerald-700"
                        : "bg-slate-900 text-white hover:bg-blue-600 disabled:opacity-50"
                    }`}
                  >
                    {isBusy ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : isLinked ? (
                      <Check className="h-3 w-3" />
                    ) : (
                      <Link2 className="h-3 w-3" />
                    )}
                    {isLinked ? "已关联" : "关联"}
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}