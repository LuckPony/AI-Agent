import { useState } from "react";
import {
  AlertTriangle,
  Camera,
  Check,
  CheckCircle2,
  ClipboardCheck,
  ClipboardCopy,
  Cpu,
  Download,
  ExternalLink,
  FileDown,
  Loader2,
  Maximize2,
  Terminal,
  X,
} from "lucide-react";
import type { DeviceProbePayload } from "../types";

interface DeviceProbeCardProps {
  probe: DeviceProbePayload;
  launching?: boolean;
  onLaunchSunlogin?: () => void;
}

function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function DeviceProbeCard({
  probe,
  launching = false,
  onLaunchSunlogin,
}: DeviceProbeCardProps) {
  const [zoomOpen, setZoomOpen] = useState(false);
  const [copiedClip, setCopiedClip] = useState(false);

  const transfer = probe.transfer ?? {};
  const tool = String(probe.tool ?? "");

  // 1) 远程截屏临时预览卡片
  if (probe.mode === "transfer" && tool === "capture_screenshot") {
    const imgUrl = String(transfer.image_url ?? "");
    const width = Number(transfer.width ?? 0);
    const height = Number(transfer.height ?? 0);
    const sizeBytes = Number(transfer.size_bytes ?? 0);
    const expiresMin = Number(transfer.expires_minutes ?? 10);

    return (
      <div className="mt-3 overflow-hidden rounded-2xl border border-slate-200/90 bg-slate-950 text-xs text-slate-200 shadow-md">
        <div className="flex items-center justify-between gap-2 border-b border-slate-800 px-3.5 py-2.5">
          <div className="flex items-center gap-1.5 font-semibold text-teal-300">
            <Camera className="h-4 w-4" />
            <span>{probe.device_name || "电脑"} · 实时屏幕截图</span>
          </div>
          <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
            临时预览 {expiresMin} 分钟
          </span>
        </div>

        {imgUrl ? (
          <div className="relative bg-black">
            <img
              src={imgUrl}
              alt="电脑实时截图"
              onClick={() => setZoomOpen(true)}
              className="max-h-72 w-full cursor-zoom-in object-contain"
            />
            <button
              type="button"
              onClick={() => setZoomOpen(true)}
              className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded-lg bg-slate-900/80 px-2 py-1 text-[10px] text-white backdrop-blur hover:bg-slate-800"
            >
              <Maximize2 className="h-3 w-3" />
              全屏查看
            </button>
          </div>
        ) : (
          <div className="p-4 text-center text-[11px] text-slate-400">未获取到截图数据</div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-[10px] text-slate-400">
          <span>
            {width > 0 && height > 0 ? `${width}×${height}` : "屏幕画面"}
            {sizeBytes > 0 ? ` · ${formatFileSize(sizeBytes)}` : ""} · 不长期留存服务器
          </span>
          {imgUrl && (
            <a
              href={imgUrl}
              download="pc-screenshot.jpg"
              className="inline-flex items-center gap-1 font-medium text-teal-300 hover:underline"
            >
              <Download className="h-3 w-3" />
              保存图片
            </a>
          )}
        </div>

        {zoomOpen && imgUrl && (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/90 p-3"
            onClick={() => setZoomOpen(false)}
          >
            <button
              type="button"
              onClick={() => setZoomOpen(false)}
              className="absolute right-4 top-4 rounded-full bg-white/15 p-2 text-white hover:bg-white/25"
            >
              <X className="h-5 w-5" />
            </button>
            <img
              src={imgUrl}
              alt="电脑实时截图放大"
              className="max-h-full max-w-full rounded-lg object-contain"
              onClick={(e) => e.stopPropagation()}
            />
          </div>
        )}
      </div>
    );
  }

  // 2) 跨端文件回传卡片（15 分钟临时预签名下载链接）
  if (probe.mode === "transfer" && tool === "send_file_to_phone") {
    const filename = String(transfer.filename ?? "文件");
    const sizeBytes = Number(transfer.size_bytes ?? 0);
    const mimeType = String(transfer.mime_type ?? "application/octet-stream");
    const downloadUrl = String(transfer.download_url ?? "");
    const expiresMin = Number(transfer.expires_minutes ?? 15);

    return (
      <div className="mt-3 rounded-2xl border border-blue-200/80 bg-blue-50/70 p-3.5 text-xs">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-[#2563EB] shadow-sm ring-1 ring-blue-100">
            <FileDown className="h-5 w-5" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate font-semibold text-[#0F172A]">{filename}</div>
            <div className="mt-0.5 text-[10px] text-[#64748B]">
              {formatFileSize(sizeBytes)} · {mimeType} · 临时链接 {expiresMin} 分钟有效
            </div>
          </div>
        </div>
        {downloadUrl && (
          <a
            href={downloadUrl}
            target="_blank"
            rel="noreferrer"
            download={filename}
            className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#2563EB] py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700 active:scale-[0.99]"
          >
            <Download className="h-3.5 w-3.5" />
            <span>下载 / 预览文件</span>
          </a>
        )}
      </div>
    );
  }

  // 3) 读取电脑剪贴板卡片
  if (probe.mode === "transfer" && tool === "get_clipboard") {
    const clipText = String(transfer.text ?? "");
    const handleCopy = async () => {
      if (!clipText) return;
      try {
        await navigator.clipboard.writeText(clipText);
        setCopiedClip(true);
        window.setTimeout(() => setCopiedClip(false), 1800);
      } catch {
        // ignore clipboard permission error
      }
    };

    return (
      <div className="mt-3 rounded-2xl border border-emerald-200/80 bg-emerald-50/60 p-3.5 text-xs">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-emerald-900">
            <ClipboardCopy className="h-4 w-4 text-[#10B981]" />
            <span>{probe.device_name || "电脑"} · 当前剪贴板</span>
          </div>
          {clipText && (
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-1 text-[10px] font-semibold text-emerald-700 shadow-sm ring-1 ring-emerald-200 hover:bg-emerald-100"
            >
              {copiedClip ? (
                <>
                  <Check className="h-3 w-3" />
                  已复制
                </>
              ) : (
                <>
                  <ClipboardCopy className="h-3 w-3" />
                  复制到手机
                </>
              )}
            </button>
          )}
        </div>
        <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-xl border border-emerald-100 bg-white p-2.5 font-mono text-[11px] leading-relaxed text-slate-800">
          {clipText || "（当前剪贴板为空或非纯文本）"}
        </pre>
      </div>
    );
  }

  // 4) 写入电脑剪贴板成功回执
  if (probe.mode === "transfer" && tool === "set_clipboard") {
    return (
      <div className="mt-3 flex items-start gap-2.5 rounded-2xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-2.5 text-xs text-emerald-900">
        <ClipboardCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#10B981]" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold">已同步到电脑剪贴板（{Number(transfer.length ?? 0)} 字）</div>
          {Boolean(transfer.preview) && (
            <div className="mt-0.5 truncate text-[11px] text-emerald-800/80">
              {String(transfer.preview)}
            </div>
          )}
        </div>
      </div>
    );
  }

  // 5) 非硬件巡检的纯文字反馈（如开向日葵、未绑定、失败拦截等）不再强行渲染空黑框 GPU 卡
  if (
    probe.mode &&
    probe.mode !== "probe" &&
    !probe.gpu_summary &&
    !(probe.active_processes && probe.active_processes.length > 0)
  ) {
    return null;
  }

  const procs = probe.active_processes ?? [];

  return (
    <div className="mt-3 rounded-2xl border border-slate-800 bg-slate-950 p-3.5 text-xs text-slate-200 shadow-md">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
        <div className="flex items-center gap-1.5 font-semibold text-sky-300">
          <Cpu className="h-4 w-4" />
          <span>跨设备状态巡检</span>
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
        <div className="mt-0.5 text-emerald-300">{probe.gpu_summary || "未检测到独立显卡"}</div>
      </div>

      {procs.length > 0 && (
        <div className="mt-2 rounded-xl border border-slate-800 bg-slate-900/90 p-2.5">
          <div className="mb-1 text-[11px] font-medium text-slate-400">
            活跃 Python / 后台进程（{procs.length}）
          </div>
          <div className="max-h-24 space-y-0.5 overflow-y-auto font-mono text-[10px] text-slate-300">
            {procs.map((proc, idx) => (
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
