import { useEffect, useRef, useState } from "react";
import { ArrowUpCircle, CheckCircle2, Download, Loader2, X } from "lucide-react";
import {
  downloadExeWithProgress,
  fetchLatestDesktopRelease,
  fetchMyDevices,
  formatBytesMb,
  getRecordedDownloadedVersion,
  isNewerVersion,
  recordDownloadedVersion,
  triggerDeviceSelfUpdate,
  type DesktopAgentReleaseInfo,
  type DownloadProgressState,
  type UserDeviceItem,
} from "../api/devices";

interface DesktopUpdateModalProps {
  username: string | null;
}

interface UpdateCandidate {
  release: DesktopAgentReleaseInfo;
  currentVersion: string;
  outdatedOnlineDevices: UserDeviceItem[];
}

export function DesktopUpdateModal({ username }: DesktopUpdateModalProps) {
  const [candidate, setCandidate] = useState<UpdateCandidate | null>(null);
  const [updating, setUpdating] = useState(false);
  const [statusText, setStatusText] = useState<string | null>(null);
  const [doneOk, setDoneOk] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [downloadState, setDownloadState] = useState<DownloadProgressState | null>(null);
  const downloadAbortRef = useRef<AbortController | null>(null);
  const pollTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setCandidate(null);
    setUpdating(false);
    setStatusText(null);
    setDoneOk(false);
    setErrorText(null);

    if (!username) return;
    let cancelled = false;

    const checkForUpdates = async () => {
      try {
        const [release, devices] = await Promise.all([
          fetchLatestDesktopRelease(),
          fetchMyDevices(),
        ]);
        if (cancelled || !release.available || !release.version) return;

        const dismissKey = `chief_desktop_update_dismissed_${username}_${release.version}`;
        if (sessionStorage.getItem(dismissKey) === "1") return;

        const recordedVer = getRecordedDownloadedVersion();
        const hasDesktopUsage = devices.length > 0 || Boolean(recordedVer);
        if (!hasDesktopUsage) return;

        const outdatedOnline = devices.filter(
          (d) => d.is_online && isNewerVersion(release.version, d.agent_version)
        );
        const recordedOutdated = Boolean(
          recordedVer && isNewerVersion(release.version, recordedVer)
        );

        // 若没有在线旧设备，且存在已绑定但离线设备且无最新版本记录，也提示用户更新
        const offlineBoundNeedUpdate =
          outdatedOnline.length === 0 &&
          devices.length > 0 &&
          !devices.some((d) => d.is_online && !isNewerVersion(release.version, d.agent_version)) &&
          (!recordedVer || isNewerVersion(release.version, recordedVer));

        if (outdatedOnline.length > 0) {
          const curVer = outdatedOnline[0].agent_version || recordedVer || "旧版本";
          setCandidate({
            release,
            currentVersion: curVer,
            outdatedOnlineDevices: outdatedOnline,
          });
        } else if (recordedOutdated || offlineBoundNeedUpdate) {
          setCandidate({
            release,
            currentVersion: recordedVer || "旧版本",
            outdatedOnlineDevices: [],
          });
        }
      } catch {
        // 静默忽略后台版本检测失败，不影响正常使用
      }
    };

    void checkForUpdates();

    return () => {
      cancelled = true;
      if (pollTimerRef.current !== null) {
        window.clearTimeout(pollTimerRef.current);
        pollTimerRef.current = null;
      }
      downloadAbortRef.current?.abort();
      downloadAbortRef.current = null;
    };
  }, [username]);

  if (!candidate) return null;

  const { release, currentVersion, outdatedOnlineDevices } = candidate;
  const hasOnlineTargets = outdatedOnlineDevices.length > 0;

  const dismiss = () => {
    if (username) {
      sessionStorage.setItem(`chief_desktop_update_dismissed_${username}_${release.version}`, "1");
    }
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    setCandidate(null);
  };

  const handleConfirmUpdate = async () => {
    setErrorText(null);
    if (!hasOnlineTargets) {
      // 电脑当前离线：流式下载安装包并展示实时进度条
      downloadAbortRef.current?.abort();
      const ctrl = new AbortController();
      downloadAbortRef.current = ctrl;
      setUpdating(true);
      setStatusText(null);
      await downloadExeWithProgress(
        release,
        (next) => {
          setDownloadState(next);
          if (next.status === "done") {
            setUpdating(false);
            setDoneOk(true);
            setStatusText(
              `下载完成！${release.filename}（${formatBytesMb(next.loadedBytes)}），双击替换运行即可。`
            );
          } else if (next.status === "error") {
            setUpdating(false);
            setErrorText(next.error || "下载安装包失败，请重试。");
          } else if (next.status === "cancelled") {
            setUpdating(false);
          }
        },
        ctrl.signal
      );
      if (downloadAbortRef.current === ctrl) downloadAbortRef.current = null;
      return;
    }

    setUpdating(true);
    setStatusText(`正在向你的电脑推送 v${release.version} 并静默安装重启...`);
    try {
      const results = await Promise.all(
        outdatedOnlineDevices.map((d) => triggerDeviceSelfUpdate(d.id))
      );
      const failed = results.filter((r) => !r.ok);
      if (failed.length === results.length) {
        throw new Error(failed[0]?.error || "未能下发更新指令，请稍后重试。");
      }

      recordDownloadedVersion(release.version);
      const anyRestarting = results.some((r) => r.restarting);
      if (!anyRestarting) {
        setUpdating(false);
        setDoneOk(true);
        setStatusText(results[0]?.message || `已将 v${release.version} 下载到你的电脑。`);
        return;
      }

      // 轮询等待电脑端自动替换重启并带着新版本号重连上线（最多 20 秒）
      let attempts = 0;
      const pollReconnect = async () => {
        attempts += 1;
        try {
          const latestDevices = await fetchMyDevices();
          const allUpgraded = outdatedOnlineDevices.every((orig) => {
            const matched = latestDevices.find((d) => d.id === orig.id);
            return matched?.is_online && !isNewerVersion(release.version, matched.agent_version);
          });
          if (allUpgraded || attempts >= 10) {
            setUpdating(false);
            setDoneOk(true);
            setStatusText(
              allUpgraded
                ? `更新安装完成！你的电脑已自动重启并运行 v${release.version}。`
                : `更新包 v${release.version} 已在电脑后台安装重启，稍后在「我的电脑」即可看到最新版本号。`
            );
            return;
          }
        } catch {
          // ignore transient poll errors
        }
        pollTimerRef.current = window.setTimeout(() => void pollReconnect(), 2000);
      };
      pollTimerRef.current = window.setTimeout(() => void pollReconnect(), 2500);
    } catch (err) {
      setUpdating(false);
      setErrorText(err instanceof Error ? err.message : "自动更新失败");
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/35 p-4"
      onClick={() => {
        if (!updating) dismiss();
      }}
    >
      <div
        className="w-full max-w-sm rounded-3xl bg-white p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-start justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-blue-50 text-[#2563EB]">
              {doneOk ? (
                <CheckCircle2 className="h-5 w-5 text-[#10B981]" />
              ) : (
                <ArrowUpCircle className="h-5 w-5" />
              )}
            </div>
            <div>
              <h3 className="text-sm font-bold text-[#111827]">
                发现电脑端新版本 v{release.version}
              </h3>
              <p className="mt-0.5 text-[11px] text-[#6B7280]">
                当前 {currentVersion.startsWith("v") || currentVersion === "旧版本" ? currentVersion : `v${currentVersion}`} → 最新 v{release.version}
              </p>
            </div>
          </div>
          {!updating && (
            <button
              type="button"
              onClick={dismiss}
              className="rounded-full p-1 text-[#6B7280] hover:bg-slate-100"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>

        <div className="space-y-2.5 text-xs">
          {release.notes && (
            <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2.5 text-[11px] leading-relaxed text-[#374151]">
              <div className="mb-0.5 font-medium text-[#111827]">更新内容</div>
              <div className="line-clamp-3 whitespace-pre-line">{release.notes}</div>
            </div>
          )}

          {hasOnlineTargets ? (
            <p className="text-[11px] leading-relaxed text-[#4B5563]">
              检测到你的在线电脑（
              <strong className="text-[#111827]">
                {outdatedOnlineDevices.map((d) => d.device_name).join("、")}
              </strong>
              ）正在运行旧版客户端。点击下方按钮将直接推送并静默替换安装，无需跳转页面。
            </p>
          ) : (
            <p className="text-[11px] leading-relaxed text-[#4B5563]">
              是否更新到最新版 <strong>v{release.version}</strong>？点击后将直接开始下载安装包，无需跳转页面。
            </p>
          )}

          {downloadState &&
            (downloadState.status === "preparing" ||
              downloadState.status === "downloading" ||
              downloadState.status === "done") && (
              <div className="rounded-2xl border border-blue-100 bg-blue-50/70 px-3 py-2 text-[11px]">
                <div className="flex items-center justify-between text-[#1E3A8A]">
                  <span>
                    {downloadState.status === "preparing"
                      ? "正在准备安装包..."
                      : downloadState.status === "done"
                      ? "安装包已下载完成"
                      : `${formatBytesMb(downloadState.loadedBytes)}${
                          downloadState.totalBytes > 0
                            ? ` / ${formatBytesMb(downloadState.totalBytes)}`
                            : ""
                        }`}
                  </span>
                  {downloadState.percent !== null && (
                    <span className="font-mono font-semibold text-[#2563EB]">
                      {downloadState.percent}%
                    </span>
                  )}
                </div>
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
              </div>
            )}

          {statusText && (
            <div
              className={`rounded-2xl px-3 py-2 text-[11px] leading-relaxed ${
                doneOk
                  ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border border-blue-100 bg-blue-50 text-blue-800"
              }`}
            >
              {statusText}
            </div>
          )}

          {errorText && (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-700">
              {errorText}
            </div>
          )}
        </div>

        <div className="mt-4 flex items-center gap-2">
          {doneOk ? (
            <button
              type="button"
              onClick={dismiss}
              className="w-full rounded-xl bg-[#10B981] py-2.5 text-xs font-semibold text-white transition hover:bg-emerald-600"
            >
              知道了
            </button>
          ) : (
            <>
              <button
                type="button"
                disabled={updating}
                onClick={dismiss}
                className="flex-1 rounded-xl border border-[#E5E7EB] bg-white py-2.5 text-xs font-medium text-[#6B7280] transition hover:bg-slate-50 disabled:opacity-50"
              >
                暂不更新
              </button>
              <button
                type="button"
                disabled={updating}
                onClick={() => void handleConfirmUpdate()}
                className="flex flex-[1.6] items-center justify-center gap-1.5 rounded-xl bg-[#2563EB] py-2.5 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-55"
              >
                {updating ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>正在自动更新...</span>
                  </>
                ) : hasOnlineTargets ? (
                  <>
                    <ArrowUpCircle className="h-3.5 w-3.5" />
                    <span>立即更新安装</span>
                  </>
                ) : (
                  <>
                    <Download className="h-3.5 w-3.5" />
                    <span>直接下载 v{release.version}</span>
                  </>
                )}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
