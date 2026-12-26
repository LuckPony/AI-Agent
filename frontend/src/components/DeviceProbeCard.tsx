import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  ExternalLink,
  Loader2,
  Terminal,
} from "lucide-react";
import type { DeviceProbePayload } from "../types";

interface DeviceProbeCardProps {
  probe: DeviceProbePayload;
  launching?: boolean;
  onLaunchSunlogin?: () => void;
}

export function DeviceProbeCard({
  probe,
  launching = false,
  onLaunchSunlogin,
}: DeviceProbeCardProps) {
  return (
    <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-950 p-3.5 text-xs text-slate-200 shadow-md">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
        <div className="flex items-center gap-1.5 font-semibold text-sky-300">
          <Cpu className="h-4 w-4" />
          <span>跨设备只读巡检（device-probe-mcp）</span>
        </div>
        {onLaunchSunlogin && (
          <button
            type="button"
            disabled={launching}
            onClick={onLaunchSunlogin}
            className="inline-flex items-center gap-1 rounded-lg border border-sky-700 bg-sky-900/60 px-2.5 py-1 text-[11px] font-medium text-sky-200 transition hover:bg-sky-800 disabled:opacity-50"
          >
            {launching ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <ExternalLink className="h-3 w-3" />
            )}
            打开向日葵
          </button>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-2.5 font-mono text-[11px]">
        <div className="text-slate-400">GPU 状态</div>
        <div className="mt-0.5 text-emerald-300">{probe.gpu_summary}</div>
      </div>

      {probe.active_processes.length > 0 && (
        <div className="mt-2 rounded-xl border border-slate-800 bg-slate-900/90 p-2.5">
          <div className="mb-1 text-[11px] font-medium text-slate-400">
            活跃 Python / 实验进程（{probe.active_processes.length}）
          </div>
          <div className="max-h-24 space-y-0.5 overflow-y-auto font-mono text-[10px] text-slate-300">
            {probe.active_processes.map((proc, idx) => (
              <div key={idx} className="truncate">
                {proc}
              </div>
            ))}
          </div>
        </div>
      )}

      {probe.log_alias && (
        <div className="mt-2 rounded-xl border border-slate-800 bg-slate-900/90 p-2.5">
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-300">
              <Terminal className="h-3.5 w-3.5 text-sky-400" />
              日志别名：{probe.log_alias}
            </span>
            {probe.has_error ? (
              <span className="inline-flex items-center gap-1 rounded bg-rose-950 px-1.5 py-0.5 text-[10px] font-semibold text-rose-300">
                <AlertTriangle className="h-3 w-3" />
                检测到异常
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded bg-emerald-950 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                <CheckCircle2 className="h-3 w-3" />
                运行正常
              </span>
            )}
          </div>
          {probe.error_summary && (
            <div className="mb-1.5 rounded bg-rose-950/70 px-2 py-1 font-mono text-[10px] text-rose-200">
              {probe.error_summary}
            </div>
          )}
          {probe.log_tail && (
            <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-black/60 p-2 font-mono text-[10px] leading-relaxed text-slate-300">
              {probe.log_tail}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}