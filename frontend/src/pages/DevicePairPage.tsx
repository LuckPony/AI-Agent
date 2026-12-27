import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Laptop,
  Loader2,
  Search,
  ShieldCheck,
} from "lucide-react";
import {
  approveDevicePair,
  fetchDevicePairInfo,
  type DevicePairApproveResult,
  type DevicePairInfo,
} from "../api/devices";
import { LoginView } from "../components/LoginView";
import { useAppStore } from "../store/useAppStore";
import { navigateTo } from "./navigation";

function getUrlPairCode(): string {
  const params = new URLSearchParams(window.location.search);
  return (params.get("code") || "").trim().toUpperCase();
}

export function DevicePairPage() {
  const token = useAppStore((s) => s.token);
  const username = useAppStore((s) => s.username);
  const displayName = useAppStore((s) => s.displayName);

  const [codeInput, setCodeInput] = useState<string>(getUrlPairCode);
  const [pairInfo, setPairInfo] = useState<DevicePairInfo | null>(null);
  const [customName, setCustomName] = useState("");
  const [loading, setLoading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [approved, setApproved] = useState<DevicePairApproveResult | null>(null);

  const loadPairInfo = useCallback(async (rawCode: string) => {
    const cleaned = rawCode.trim().toUpperCase();
    if (!cleaned) return;
    setLoading(true);
    setError(null);
    setApproved(null);
    try {
      const info = await fetchDevicePairInfo(cleaned);
      setPairInfo(info);
      setCustomName(info.device_name || info.hostname || "我的电脑");
    } catch (err) {
      setPairInfo(null);
      setError(err instanceof Error ? err.message : "查询配对信息失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setPairInfo(null);
    setApproved(null);
    setError(null);
    if (!token) return;
    const urlCode = getUrlPairCode();
    if (urlCode) {
      setCodeInput(urlCode);
      void loadPairInfo(urlCode);
    }
  }, [token, username, loadPairInfo]);

  const handleApprove = async () => {
    if (!pairInfo) return;
    setApproving(true);
    setError(null);
    try {
      const res = await approveDevicePair(pairInfo.code, customName);
      setApproved(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "确认绑定失败");
    } finally {
      setApproving(false);
    }
  };

  if (!token) {
    const initialCode = getUrlPairCode();
    return (
      <div className="scroll-area-touch flex h-full flex-col overflow-y-auto bg-[#F7F8FA]">
        <div className="shrink-0 bg-blue-600 px-4 py-2.5 text-center text-xs font-medium text-white">
          {initialCode
            ? `请先登录你的懂事助手账号，登录后即可一键绑定电脑（配对码：${initialCode}）`
            : "请先登录你的懂事助手账号，登录后即可绑定你的电脑"}
        </div>
        <LoginView />
      </div>
    );
  }

  const isExpired =
    pairInfo !== null &&
    (pairInfo.status === "expired" || new Date(pairInfo.expires_at).getTime() < Date.now());
  const isAlreadyBound =
    pairInfo !== null && (pairInfo.status === "approved" || pairInfo.status === "claimed");

  return (
    <div className="scroll-area-touch flex h-full flex-col items-center justify-center overflow-y-auto bg-[#F7F8FA] px-4 py-8">
      <div className="w-full max-w-md rounded-3xl border border-[#E5E7EB] bg-white p-6 shadow-xl shadow-slate-900/5">
        <div className="mb-5 flex items-center justify-between">
          <button
            type="button"
            onClick={() => navigateTo("/")}
            className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium text-[#6B7280] transition hover:bg-slate-100 hover:text-[#111827]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回助手
          </button>
          <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-[#6B7280]">
            当前账号：{displayName || username}
          </span>
        </div>

        <div className="mb-5 text-center">
          <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-50 text-[#2563EB]">
            <Laptop className="h-7 w-7" />
          </div>
          <h1 className="text-lg font-bold text-[#111827]">绑定你的电脑到懂事助手</h1>
          <p className="mt-1 text-xs text-[#6B7280]">
            零公网端口暴露 · 仅限当前账号可控 · 随时一键解绑
          </p>
        </div>

        {approved ? (
          <div className="space-y-4">
            <div className="rounded-2xl border border-emerald-200 bg-emerald-50/80 p-4 text-center">
              <CheckCircle2 className="mx-auto mb-2 h-8 w-8 text-[#10B981]" />
              <div className="text-sm font-bold text-emerald-900">
                绑定成功！「{approved.device_name}」已接入你的账号
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-emerald-800">
                电脑右下角托盘图标将在 2 秒内变为绿色在线状态。
                <br />
                如需让 AI 帮你读取或整理电脑文件夹，请右键托盘图标 →「添加授权目录」手动放行指定目录。
              </p>
            </div>
            <button
              type="button"
              onClick={() => navigateTo("/")}
              className="w-full rounded-2xl bg-[#2563EB] py-3 text-sm font-semibold text-white transition hover:bg-blue-700"
            >
              回到对话助手开始使用
            </button>
          </div>
        ) : (
          <div className="space-y-4">
            {/* 配对码输入框（自动带入 URL 参数，也支持手机手输） */}
            <div className="flex gap-2">
              <input
                value={codeInput}
                onChange={(e) => setCodeInput(e.target.value.toUpperCase())}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    void loadPairInfo(codeInput);
                  }
                }}
                placeholder="输入电脑端显示的 6 位配对码"
                maxLength={12}
                className="flex-1 rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] px-3.5 py-2.5 font-mono text-sm font-semibold tracking-widest text-[#111827] uppercase outline-none focus:border-[#2563EB] focus:bg-white"
              />
              <button
                type="button"
                disabled={loading || !codeInput.trim()}
                onClick={() => void loadPairInfo(codeInput)}
                className="inline-flex items-center gap-1 rounded-2xl bg-[#111827] px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
              >
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Search className="h-4 w-4" />
                )}
                查询
              </button>
            </div>

            {error && (
              <div className="flex items-start gap-2 rounded-2xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {loading && !pairInfo && (
              <div className="flex items-center justify-center py-8 text-xs text-[#6B7280]">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#2563EB]" />
                正在读取电脑信息...
              </div>
            )}

            {pairInfo && (
              <div className="space-y-3.5 rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-4">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-[#111827]">待绑定电脑信息</span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      isExpired
                        ? "bg-rose-100 text-rose-700"
                        : isAlreadyBound
                        ? "bg-emerald-100 text-emerald-700"
                        : "bg-blue-100 text-[#2563EB]"
                    }`}
                  >
                    {isExpired ? "已过期" : isAlreadyBound ? "已完成绑定" : "等待你确认"}
                  </span>
                </div>

                <div className="space-y-1 rounded-xl bg-white p-3 text-xs">
                  <div className="flex justify-between">
                    <span className="text-[#6B7280]">配对短码</span>
                    <span className="font-mono font-bold text-[#111827]">{pairInfo.code}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[#6B7280]">计算机名</span>
                    <span className="font-medium text-[#111827]">
                      {pairInfo.hostname || pairInfo.device_name}
                    </span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="shrink-0 text-[#6B7280]">操作系统</span>
                    <span className="truncate text-right text-[#374151]">
                      {pairInfo.os_info || "Windows"}
                    </span>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs text-[#6B7280]">
                    给这台电脑起个好记的名字（聊天时可直接喊它）
                  </label>
                  <input
                    value={customName}
                    onChange={(e) => setCustomName(e.target.value)}
                    placeholder="例如：书房台式机 / 办公室笔记本"
                    disabled={isExpired || isAlreadyBound}
                    className="w-full rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 text-sm text-[#111827] outline-none focus:border-[#2563EB] disabled:opacity-60"
                  />
                </div>

                <div className="flex items-start gap-2 rounded-xl border border-blue-100 bg-blue-50/70 p-2.5 text-[11px] leading-relaxed text-blue-900">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#2563EB]" />
                  <span>
                    安全说明：确认绑定后，AI 默认仅能查看设备状态与唤起向日葵；涉及文件读写时，只能操作你在电脑端手动授权的文件夹，且修改/删除必须经你二次点确认。
                  </span>
                </div>

                <button
                  type="button"
                  disabled={approving || isExpired || isAlreadyBound}
                  onClick={() => void handleApprove()}
                  className="flex w-full items-center justify-center gap-2 rounded-2xl bg-[#2563EB] py-3 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
                >
                  {approving && <Loader2 className="h-4 w-4 animate-spin" />}
                  {isExpired
                    ? "配对码已过期，请在电脑端重新点击「重新配对」"
                    : isAlreadyBound
                    ? "该配对码已使用"
                    : "确认绑定这台电脑"}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}