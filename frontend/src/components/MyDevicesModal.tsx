import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUpCircle,
  Camera,
  Check,
  ClipboardCopy,
  Cpu,
  Download,
  FolderOpen,
  Laptop,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Smartphone,
  Trash2,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import {
  approveDevicePair,
  callDeviceRpc,
  downloadExeWithProgress,
  fetchLatestDesktopRelease,
  fetchMyDevices,
  formatBytesMb,
  isNewerVersion,
  recordDownloadedVersion,
  renameMyDevice,
  revokeMyDevice,
  triggerDeviceSelfUpdate,
  type DesktopAgentReleaseInfo,
  type DownloadProgressState,
  type UserDeviceItem,
} from "../api/devices";
import { navigateTo } from "../pages/navigation";

interface MyDevicesModalProps {
  open: boolean;
  onClose: () => void;
  onChanged?: () => void;
}

interface DeviceActionFeedback {
  ok: boolean;
  text: string;
}

function summarizeSystemStatus(data: Record<string, unknown>): string {
  const parts: string[] = [];
  if (typeof data.cpu_percent === "number") {
    parts.push(`CPU ${data.cpu_percent.toFixed(0)}%`);
  }
  if (typeof data.memory_summary === "string" && data.memory_summary.trim()) {
    parts.push(data.memory_summary.trim());
  } else if (typeof data.memory_percent === "number") {
    parts.push(`内存 ${data.memory_percent.toFixed(0)}%`);
  }
  if (typeof data.disk_summary === "string" && data.disk_summary.trim()) {
    parts.push(data.disk_summary.trim());
  }
  if (typeof data.gpu_summary === "string" && data.gpu_summary.trim()) {
    parts.push(data.gpu_summary.trim());
  }
  return parts.length > 0 ? parts.join(" · ") : "已获取设备状态，一切正常";
}

export function MyDevicesModal({ open, onClose, onChanged }: MyDevicesModalProps) {
  const [devices, setDevices] = useState<UserDeviceItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [feedbackMap, setFeedbackMap] = useState<Record<string, DeviceActionFeedback>>({});
  const [screenshotMap, setScreenshotMap] = useState<Record<string, string>>({});
  const [zoomScreenshot, setZoomScreenshot] = useState<string | null>(null);
  const [clipInputDevId, setClipInputDevId] = useState<string | null>(null);
  const [clipTextDraft, setClipTextDraft] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState("");
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);

  const [quickCode, setQuickCode] = useState("");
  const [quickName, setQuickName] = useState("");
  const [pairingBusy, setPairingBusy] = useState(false);
  const [pairNotice, setPairNotice] = useState<DeviceActionFeedback | null>(null);
  const [releaseInfo, setReleaseInfo] = useState<DesktopAgentReleaseInfo | null>(null);
  const [downloadState, setDownloadState] = useState<DownloadProgressState | null>(null);
  const downloadAbortRef = useRef<AbortController | null>(null);
  const refreshTimerRef = useRef<number | null>(null);

  const loadDevices = useCallback(async (forceRefreshRelease = false) => {
    setLoading(true);
    setError(null);
    try {
      const [list, rel] = await Promise.all([
        fetchMyDevices(),
        fetchLatestDesktopRelease(forceRefreshRelease).catch(() => null),
      ]);
      setDevices(list);
      if (rel) setReleaseInfo(rel);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载设备列表失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void loadDevices();
      setPairNotice(null);
      setConfirmRevokeId(null);
      setEditingId(null);
    }
    return () => {
      if (refreshTimerRef.current !== null) {
        window.clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
      downloadAbortRef.current?.abort();
      downloadAbortRef.current = null;
    };
  }, [open, loadDevices]);

  if (!open) return null;

  const handleCaptureScreenshot = async (dev: UserDeviceItem) => {
    const key = `shot:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await callDeviceRpc(dev.id, "capture_screenshot", {}, 40);
      const url = String(res.data?.image_url ?? "");
      if (res.ok && url) {
        setScreenshotMap((prev) => ({ ...prev, [dev.id]: url }));
        setFeedbackMap((prev) => ({
          ...prev,
          [dev.id]: {
            ok: true,
            text: `已获取实时截图（${res.data?.width || "?"}×${res.data?.height || "?"}，10 分钟临时预览）`,
          },
        }));
      } else {
        setFeedbackMap((prev) => ({
          ...prev,
          [dev.id]: { ok: false, text: res.error || "截屏失败，请确认桌面端已更新到最新版" },
        }));
      }
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "截屏失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const handleReadClipboard = async (dev: UserDeviceItem) => {
    const key = `clipread:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await callDeviceRpc(dev.id, "get_clipboard", {}, 15);
      if (res.ok) {
        const text = String(res.data?.text ?? "");
        if (text) {
          await navigator.clipboard?.writeText(text).catch(() => {});
        }
        setFeedbackMap((prev) => ({
          ...prev,
          [dev.id]: {
            ok: true,
            text: text
              ? `剪贴板内容（已尝试复制到手机）：${text.slice(0, 180)}${text.length > 180 ? "..." : ""}`
              : "电脑当前剪贴板为空或非纯文本。",
          },
        }));
      } else {
        setFeedbackMap((prev) => ({
          ...prev,
          [dev.id]: { ok: false, text: res.error || "读取剪贴板失败" },
        }));
      }
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "读取剪贴板失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const handleSendClipboard = async (dev: UserDeviceItem) => {
    const trimmed = clipTextDraft.trim();
    if (!trimmed) return;
    const key = `clipwrite:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await callDeviceRpc(dev.id, "set_clipboard", { text: trimmed }, 15);
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: {
          ok: res.ok,
          text: res.ok
            ? `已同步 ${trimmed.length} 字到电脑剪贴板，在电脑按 Ctrl+V 即可粘贴。`
            : res.error || "同步剪贴板失败",
        },
      }));
      if (res.ok) {
        setClipTextDraft("");
        setClipInputDevId(null);
      }
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "同步剪贴板失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const handleStatusProbe = async (dev: UserDeviceItem) => {
    const key = `status:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await callDeviceRpc(dev.id, "get_system_status", {});
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: res.ok
          ? { ok: true, text: summarizeSystemStatus(res.data) }
          : { ok: false, text: res.error || "获取状态失败" },
      }));
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "请求失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const handleLaunchSunlogin = async (dev: UserDeviceItem) => {
    const key = `sunlogin:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await callDeviceRpc(dev.id, "launch_app", {
        app: "sunlogin",
        reason: "用户端一键远程协助",
      });
      const msg =
        (typeof res.data?.message === "string" && res.data.message) ||
        (res.ok ? "已在电脑端唤起向日葵" : res.error || "唤起向日葵失败");
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: res.ok, text: msg },
      }));
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "唤起失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const handleSelfUpdate = async (dev: UserDeviceItem) => {
    const key = `update:${dev.id}`;
    setBusyKey(key);
    try {
      const res = await triggerDeviceSelfUpdate(dev.id);
      if (res.ok && res.target_version) {
        recordDownloadedVersion(res.target_version);
      }
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: {
          ok: res.ok,
          text:
            res.message ||
            (res.ok
              ? `已推送 v${res.target_version} 到电脑并开始自动安装`
              : res.error || "推送更新失败"),
        },
      }));
      if (res.ok && res.restarting) {
        if (refreshTimerRef.current !== null) {
          window.clearTimeout(refreshTimerRef.current);
        }
        refreshTimerRef.current = window.setTimeout(() => {
          refreshTimerRef.current = null;
          void loadDevices();
          onChanged?.();
        }, 4500);
      }
    } catch (err) {
      setFeedbackMap((prev) => ({
        ...prev,
        [dev.id]: { ok: false, text: err instanceof Error ? err.message : "推送更新失败" },
      }));
    } finally {
      setBusyKey(null);
    }
  };

  const isDownloading =
    downloadState?.status === "preparing" || downloadState?.status === "downloading";

  const handleDirectDownload = () => {
    if (isDownloading) return;
    downloadAbortRef.current?.abort();
    const ctrl = new AbortController();
    downloadAbortRef.current = ctrl;
    void downloadExeWithProgress(
      releaseInfo,
      (next) => {
        setDownloadState(next);
        if (next.status === "done" || next.status === "error" || next.status === "cancelled") {
          if (downloadAbortRef.current === ctrl) downloadAbortRef.current = null;
        }
      },
      ctrl.signal
    );
  };

  const handleCancelDownload = () => {
    downloadAbortRef.current?.abort();
    downloadAbortRef.current = null;
  };

  const handleSaveRename = async (deviceId: string) => {
    const trimmed = editingName.trim();
    if (!trimmed) return;
    setBusyKey(`rename:${deviceId}`);
    try {
      const updated = await renameMyDevice(deviceId, trimmed);
      setDevices((prev) => prev.map((d) => (d.id === deviceId ? updated : d)));
      setEditingId(null);
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "改名失败");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRevoke = async (deviceId: string) => {
    setBusyKey(`revoke:${deviceId}`);
    try {
      await revokeMyDevice(deviceId);
      setDevices((prev) => prev.filter((d) => d.id !== deviceId));
      setConfirmRevokeId(null);
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "解绑失败");
    } finally {
      setBusyKey(null);
    }
  };

  const handleQuickPair = async () => {
    const code = quickCode.trim().toUpperCase();
    if (!code) return;
    setPairingBusy(true);
    setPairNotice(null);
    try {
      const res = await approveDevicePair(code, quickName.trim() || undefined);
      setQuickCode("");
      setQuickName("");
      setPairNotice({
        ok: true,
        text: `已绑定「${res.device_name}」！请稍等 2 秒后点右上角刷新查看绿色在线状态。`,
      });
      if (refreshTimerRef.current !== null) {
        window.clearTimeout(refreshTimerRef.current);
      }
      refreshTimerRef.current = window.setTimeout(() => {
        refreshTimerRef.current = null;
        void loadDevices();
        onChanged?.();
      }, 1500);
    } catch (err) {
      setPairNotice({
        ok: false,
        text: err instanceof Error ? err.message : "配对失败，请确认 6 位码正确且未过期",
      });
    } finally {
      setPairingBusy(false);
    }
  };

  const onlineCount = devices.filter((d) => d.is_online).length;

  return (
    <div
      className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
      onClick={onClose}
    >
      <div
        className="max-h-[86vh] w-full max-w-md overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h3 className="text-base font-bold text-[#111827]">我的电脑与远程设备</h3>
            <p className="text-[11px] text-[#6B7280]">
              当前 {onlineCount} 台在线 / 共 {devices.length} 台已绑定
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void loadDevices(true)}
              disabled={loading}
              title="刷新在线状态与最新版本"
              className="rounded-full p-1.5 text-[#6B7280] transition hover:bg-slate-100 hover:text-[#111827]"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-full p-1.5 text-[#6B7280] transition hover:bg-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {error && (
          <div className="mb-3 rounded-2xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}

        {/* 已绑定设备列表 */}
        <div className="space-y-2.5">
          {loading && devices.length === 0 ? (
            <div className="flex items-center justify-center py-8 text-xs text-[#6B7280]">
              <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#2563EB]" />
              正在检查设备在线状态...
            </div>
          ) : devices.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-[#D1D5DB] bg-[#F7F8FA] p-5 text-center text-xs text-[#6B7280]">
              <Laptop className="mx-auto mb-2 h-6 w-6 text-slate-400" />
              <div className="font-medium text-[#374151]">还没有绑定任何电脑</div>
              <p className="mt-1 text-[11px]">
                在需要操控的电脑上双击运行 <code className="font-mono">chief-agent.exe</code>{" "}
                即可 2 步接入
              </p>
            </div>
          ) : (
            devices.map((dev) => {
              const fb = feedbackMap[dev.id];
              const isEditing = editingId === dev.id;
              const isConfirmRevoke = confirmRevokeId === dev.id;
              return (
                <div
                  key={dev.id}
                  className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3.5 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      {isEditing ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            value={editingName}
                            onChange={(e) => setEditingName(e.target.value)}
                            className="w-full rounded-lg border border-[#2563EB] bg-white px-2 py-1 text-xs font-medium text-[#111827] outline-none"
                          />
                          <button
                            type="button"
                            disabled={busyKey === `rename:${dev.id}`}
                            onClick={() => void handleSaveRename(dev.id)}
                            className="rounded-lg bg-[#2563EB] p-1.5 text-white"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="rounded-lg bg-slate-200 p-1.5 text-slate-600"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${
                              dev.is_online ? "bg-[#10B981]" : "bg-slate-300"
                            }`}
                          />
                          <span className="truncate font-semibold text-[#111827]">
                            {dev.device_name}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setEditingId(dev.id);
                              setEditingName(dev.device_name);
                            }}
                            title="重命名"
                            className="text-slate-400 hover:text-[#2563EB]"
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                        </div>
                      )}
                      <div className="mt-0.5 truncate text-[11px] text-[#6B7280]">
                        {dev.hostname || "未上报主机名"}
                        {dev.os_info ? ` · ${dev.os_info}` : ""}
                        {dev.agent_version ? ` · v${dev.agent_version}` : ""}
                      </div>
                    </div>

                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        dev.is_online
                          ? "bg-emerald-50 text-[#10B981]"
                          : "bg-slate-200/70 text-[#6B7280]"
                      }`}
                    >
                      {dev.is_online ? (
                        <>
                          <Wifi className="h-3 w-3" /> 在线
                        </>
                      ) : (
                        <>
                          <WifiOff className="h-3 w-3" /> 离线
                        </>
                      )}
                    </span>
                  </div>

                  {/* 已授权沙箱目录 */}
                  <div className="mt-2.5 flex flex-wrap items-center gap-1">
                    <FolderOpen className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    {dev.allowed_dirs.length > 0 ? (
                      dev.allowed_dirs.map((dir) => (
                        <span
                          key={dir}
                          className="max-w-full truncate rounded-md border border-[#E5E7EB] bg-white px-2 py-0.5 font-mono text-[10px] text-[#374151]"
                          title={dir}
                        >
                          {dir}
                        </span>
                      ))
                    ) : (
                      <span className="text-[10px] text-[#9CA3AF]">
                        尚未授权文件夹（右键电脑托盘图标可添加）
                      </span>
                    )}
                  </div>

                  {/* 快捷操作栏 */}
                  <div className="mt-3 flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={!dev.is_online || busyKey !== null}
                      onClick={() => void handleStatusProbe(dev)}
                      className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-45"
                    >
                      {busyKey === `status:${dev.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin text-[#2563EB]" />
                      ) : (
                        <Cpu className="h-3 w-3 text-[#2563EB]" />
                      )}
                      查状态
                    </button>

                    <button
                      type="button"
                      disabled={!dev.is_online || busyKey !== null}
                      onClick={() => void handleCaptureScreenshot(dev)}
                      className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-45"
                    >
                      {busyKey === `shot:${dev.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin text-[#0D9488]" />
                      ) : (
                        <Camera className="h-3 w-3 text-[#0D9488]" />
                      )}
                      截屏
                    </button>

                    <button
                      type="button"
                      disabled={!dev.is_online || busyKey !== null}
                      onClick={() => void handleReadClipboard(dev)}
                      className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-45"
                    >
                      {busyKey === `clipread:${dev.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin text-amber-600" />
                      ) : (
                        <ClipboardCopy className="h-3 w-3 text-amber-600" />
                      )}
                      读剪贴板
                    </button>

                    <button
                      type="button"
                      disabled={!dev.is_online || busyKey !== null}
                      onClick={() =>
                        setClipInputDevId((cur) => (cur === dev.id ? null : dev.id))
                      }
                      className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-45"
                    >
                      <Send className="h-3 w-3 text-indigo-600" />
                      传剪贴板
                    </button>

                    <button
                      type="button"
                      disabled={!dev.is_online || busyKey !== null}
                      onClick={() => void handleLaunchSunlogin(dev)}
                      className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] font-medium text-[#111827] transition hover:bg-slate-50 disabled:opacity-45"
                    >
                      {busyKey === `sunlogin:${dev.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin text-[#10B981]" />
                      ) : (
                        <Smartphone className="h-3 w-3 text-[#10B981]" />
                      )}
                      开向日葵
                    </button>

                    {dev.is_online &&
                      releaseInfo?.available &&
                      isNewerVersion(releaseInfo.version, dev.agent_version) && (
                        <button
                          type="button"
                          disabled={busyKey !== null}
                          onClick={() => void handleSelfUpdate(dev)}
                          className="inline-flex items-center gap-1 rounded-xl border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-[11px] font-medium text-[#2563EB] transition hover:bg-blue-100 disabled:opacity-45"
                        >
                          {busyKey === `update:${dev.id}` ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <ArrowUpCircle className="h-3 w-3" />
                          )}
                          更新至 v{releaseInfo.version}
                        </button>
                      )}

                    {isConfirmRevoke ? (
                      <div className="ml-auto flex items-center gap-1">
                        <button
                          type="button"
                          disabled={busyKey === `revoke:${dev.id}`}
                          onClick={() => void handleRevoke(dev.id)}
                          className="rounded-xl bg-rose-600 px-2.5 py-1.5 text-[11px] font-semibold text-white"
                        >
                          确认踢下线
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmRevokeId(null)}
                          className="rounded-xl border border-[#E5E7EB] bg-white px-2 py-1.5 text-[11px] text-[#6B7280]"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmRevokeId(dev.id)}
                        className="ml-auto inline-flex items-center gap-1 rounded-xl px-2 py-1.5 text-[11px] font-medium text-rose-600 hover:bg-rose-50"
                      >
                        <Trash2 className="h-3 w-3" />
                        解绑
                      </button>
                    )}
                  </div>

                  {clipInputDevId === dev.id && (
                    <div className="mt-2.5 flex items-center gap-1.5">
                      <input
                        value={clipTextDraft}
                        onChange={(e) => setClipTextDraft(e.target.value)}
                        placeholder="输入或粘贴要同步到电脑剪贴板的文字..."
                        className="min-w-0 flex-1 rounded-xl border border-[#E5E7EB] bg-white px-2.5 py-1.5 text-[11px] outline-none focus:border-[#2563EB]"
                      />
                      <button
                        type="button"
                        disabled={busyKey === `clipwrite:${dev.id}` || !clipTextDraft.trim()}
                        onClick={() => void handleSendClipboard(dev)}
                        className="shrink-0 rounded-xl bg-[#2563EB] px-3 py-1.5 text-[11px] font-semibold text-white disabled:opacity-45"
                      >
                        发送
                      </button>
                    </div>
                  )}

                  {screenshotMap[dev.id] && (
                    <div className="mt-2.5 overflow-hidden rounded-xl border border-slate-200 bg-slate-900">
                      <img
                        src={screenshotMap[dev.id]}
                        alt="电脑实时截图"
                        onClick={() => setZoomScreenshot(screenshotMap[dev.id])}
                        className="max-h-48 w-full cursor-zoom-in object-contain"
                      />
                    </div>
                  )}

                  {fb && (
                    <div
                      className={`mt-2.5 rounded-xl px-2.5 py-2 text-[11px] leading-relaxed ${
                        fb.ok
                          ? "bg-emerald-50 text-emerald-800"
                          : "bg-rose-50 text-rose-700"
                      }`}
                    >
                      {fb.text}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* 2 步添加新电脑 */}
        <div className="mt-4 rounded-2xl border border-blue-100 bg-blue-50/60 p-3.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-semibold text-[#111827]">
              <Plus className="h-4 w-4 text-[#2563EB]" />
              <span>2 步添加新电脑</span>
            </div>
            {releaseInfo?.available && (
              <button
                type="button"
                disabled={isDownloading}
                onClick={handleDirectDownload}
                className="inline-flex items-center gap-1 rounded-full border border-blue-200/80 bg-white/90 px-2.5 py-1 text-[11px] font-medium text-[#2563EB] transition hover:bg-blue-50 disabled:opacity-60"
                title="点击直接下载 Windows 客户端，无需跳转页面"
              >
                {isDownloading ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <Download className="h-3 w-3" />
                )}
                <span>{isDownloading ? "下载中..." : "下载客户端"}</span>
                {releaseInfo.version && (
                  <span className="font-mono text-[10px] text-slate-400">
                    v{releaseInfo.version}
                  </span>
                )}
              </button>
            )}
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-[#374151]">
            1. 在电脑上双击运行 <code className="font-mono">chief-agent.exe</code>
            {releaseInfo?.available ? "（右上角可直接下载最新版）" : ""}；
            <br />
            2. 在弹出的网页点「确认绑定」，或者把电脑显示的 <strong>6 位配对码</strong> 填在下面直接确认：
          </p>
          {downloadState && downloadState.status !== "cancelled" && (
            <div
              className={`mt-2 rounded-xl border px-3 py-2 text-[11px] ${
                downloadState.status === "error"
                  ? "border-rose-200 bg-rose-50/90 text-rose-700"
                  : downloadState.status === "done"
                  ? "border-emerald-200 bg-emerald-50/90 text-emerald-800"
                  : "border-blue-100 bg-white/95 text-[#1E3A8A]"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate font-medium">
                  {downloadState.status === "preparing" &&
                    `正在准备桌面端${releaseInfo?.version ? ` v${releaseInfo.version}` : ""} 安装包...`}
                  {downloadState.status === "downloading" &&
                    `正在下载${releaseInfo?.version ? ` v${releaseInfo.version}` : ""}（chief-agent.exe）`}
                  {downloadState.status === "done" &&
                    `下载完成！${releaseInfo?.filename || "chief-agent.exe"}（${formatBytesMb(downloadState.loadedBytes)}）`}
                  {downloadState.status === "error" &&
                    `下载失败：${downloadState.error || "网络异常"}`}
                </span>
                {downloadState.status === "downloading" && downloadState.percent !== null && (
                  <span className="shrink-0 font-mono text-[10px] font-semibold text-[#2563EB]">
                    {downloadState.percent}%
                  </span>
                )}
                {downloadState.status === "done" && (
                  <Check className="h-3.5 w-3.5 shrink-0 text-[#10B981]" />
                )}
                {isDownloading && (
                  <button
                    type="button"
                    onClick={handleCancelDownload}
                    className="shrink-0 text-[10px] font-medium text-slate-400 hover:text-rose-600"
                  >
                    取消
                  </button>
                )}
                {downloadState.status === "error" && (
                  <button
                    type="button"
                    onClick={handleDirectDownload}
                    className="shrink-0 rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-rose-700"
                  >
                    重试
                  </button>
                )}
              </div>

              {(downloadState.status === "preparing" ||
                downloadState.status === "downloading" ||
                downloadState.status === "done") && (
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200/80">
                  {downloadState.status === "preparing" || downloadState.percent === null ? (
                    <div className="h-full w-2/5 animate-pulse rounded-full bg-gradient-to-r from-[#2563EB] to-[#06B6D4]" />
                  ) : (
                    <div
                      className={`h-full rounded-full transition-all duration-150 ${
                        downloadState.status === "done"
                          ? "bg-[#10B981]"
                          : "bg-gradient-to-r from-[#2563EB] to-[#06B6D4]"
                      }`}
                      style={{ width: `${downloadState.percent}%` }}
                    />
                  )}
                </div>
              )}

              {downloadState.status === "downloading" && (
                <div className="mt-1 flex items-center justify-between text-[10px] text-slate-500">
                  <span>
                    {formatBytesMb(downloadState.loadedBytes)}
                    {downloadState.totalBytes > 0
                      ? ` / ${formatBytesMb(downloadState.totalBytes)}`
                      : ""}
                  </span>
                  {downloadState.speedBytesPerSec > 0 && (
                    <span className="font-mono">
                      {formatBytesMb(downloadState.speedBytesPerSec)}/s
                    </span>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="mt-2.5 grid grid-cols-2 gap-2">
            <input
              value={quickCode}
              onChange={(e) => setQuickCode(e.target.value.toUpperCase())}
              placeholder="6 位配对码"
              maxLength={12}
              className="rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 font-mono text-xs font-semibold uppercase outline-none focus:border-[#2563EB]"
            />
            <input
              value={quickName}
              onChange={(e) => setQuickName(e.target.value)}
              placeholder="备注名（可选）"
              className="rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 text-xs outline-none focus:border-[#2563EB]"
            />
          </div>

          <button
            type="button"
            disabled={pairingBusy || !quickCode.trim()}
            onClick={() => void handleQuickPair()}
            className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#2563EB] py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            {pairingBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            输入配对码立即绑定
          </button>

          {pairNotice && (
            <div
              className={`mt-2 rounded-xl px-2.5 py-2 text-[11px] ${
                pairNotice.ok
                  ? "bg-emerald-100/80 text-emerald-900"
                  : "bg-rose-100/80 text-rose-800"
              }`}
            >
              {pairNotice.text}
            </div>
          )}

          <div className="mt-2.5 flex items-center justify-between border-t border-blue-100 pt-2 text-[10px] text-[#6B7280]">
            <span className="inline-flex items-center gap-1">
              <ShieldCheck className="h-3.5 w-3.5 text-[#2563EB]" />
              出站加密长连接，无需公网端口
            </span>
            <button
              type="button"
              onClick={() => {
                onClose();
                navigateTo("/setup/desktop");
              }}
              className="font-medium text-[#2563EB] hover:underline"
            >
              飞书/Notion 配置 ›
            </button>
          </div>
        </div>
      </div>

      {zoomScreenshot && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/90 p-3"
          onClick={() => setZoomScreenshot(null)}
        >
          <button
            type="button"
            onClick={() => setZoomScreenshot(null)}
            className="absolute right-4 top-4 rounded-full bg-white/15 p-2 text-white hover:bg-white/25"
          >
            <X className="h-5 w-5" />
          </button>
          <img
            src={zoomScreenshot}
            alt="电脑实时截图放大"
            className="max-h-full max-w-full rounded-lg object-contain"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </div>
  );
}