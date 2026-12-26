import { useState } from "react";
import {
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  ExternalLink,
  Github,
  Link2,
  Loader2,
  LogOut,
  Monitor,
  Pencil,
  SlidersHorizontal,
  Smartphone,
  Terminal,
  X,
} from "lucide-react";
import {
  createDesktopPairingCode,
  startGithubOAuth,
  upsertIntegration,
} from "../../api/chat";
import type {
  EventRecord,
  GithubOAuthStartResponse,
  PairingCodeResponse,
  UserProfileSettings,
} from "../../types";
import { navigateTo } from "../navigation";

interface UserProfileTabProps {
  profile: UserProfileSettings | null;
  events: EventRecord[];
  oauthNotice: string | null;
  onDismissOauthNotice: () => void;
  onRefreshProfile: () => void;
  onSavePreferences: (payload: {
    display_name: string;
    daily_capacity_minutes: number;
    nightly_rollover_hour: number;
    nightly_rollover_minute: number;
  }) => Promise<void>;
  onLaunchSunlogin: () => void;
  onOpenReflection: (ev: EventRecord) => void;
  onLogout: () => void;
}

export function UserProfileTab({
  profile,
  events,
  oauthNotice,
  onDismissOauthNotice,
  onRefreshProfile,
  onSavePreferences,
  onLaunchSunlogin,
  onOpenReflection,
  onLogout,
}: UserProfileTabProps) {
  const [showPrefModal, setShowPrefModal] = useState(false);
  const [showGithubModal, setShowGithubModal] = useState(false);
  const [showPairModal, setShowPairModal] = useState(false);
  const [showLedgerModal, setShowLedgerModal] = useState(false);

  const [displayName, setDisplayName] = useState("");
  const [capacityHours, setCapacityHours] = useState(8);
  const [rolloverTime, setRolloverTime] = useState("21:30");
  const [saving, setSaving] = useState(false);

  const [ghRepo, setGhRepo] = useState("");
  const [ghToken, setGhToken] = useState("");
  const [ghOAuthLoading, setGhOAuthLoading] = useState(false);
  const [ghOAuthInfo, setGhOAuthInfo] = useState<GithubOAuthStartResponse | null>(null);
  const [showManualGhToken, setShowManualGhToken] = useState(false);

  const [pairing, setPairing] = useState<PairingCodeResponse | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const ghInt = profile?.integrations.find((i) => i.provider === "github");
  const devInt = profile?.integrations.find((i) => i.provider === "device_probe");
  const ghLogin = String(ghInt?.config?.github_login ?? "").trim();

  const openPrefEditor = () => {
    setDisplayName(profile?.display_name || profile?.username || "");
    setCapacityHours(Math.round(((profile?.daily_capacity_minutes ?? 480) / 60) * 10) / 10);
    const hh = String(profile?.nightly_rollover_hour ?? 21).padStart(2, "0");
    const mm = String(profile?.nightly_rollover_minute ?? 30).padStart(2, "0");
    setRolloverTime(`${hh}:${mm}`);
    setShowPrefModal(true);
  };

  const handleOpenGithub = async () => {
    setGhRepo(String(ghInt?.config?.repo ?? ""));
    setGhToken("");
    setShowManualGhToken(false);
    setShowGithubModal(true);
    setGhOAuthLoading(true);
    try {
      const info = await startGithubOAuth();
      setGhOAuthInfo(info);
    } catch {
      setGhOAuthInfo(null);
    } finally {
      setGhOAuthLoading(false);
    }
  };

  const handleSavePrefs = async () => {
    const [hhStr, mmStr] = rolloverTime.split(":");
    setSaving(true);
    try {
      await onSavePreferences({
        display_name: displayName.trim() || profile?.username || "个人工作空间",
        daily_capacity_minutes: Math.max(60, Math.min(960, Math.round(capacityHours * 60))),
        nightly_rollover_hour: Math.max(0, Math.min(23, Number(hhStr) || 21)),
        nightly_rollover_minute: Math.max(0, Math.min(59, Number(mmStr) || 30)),
      });
      setShowPrefModal(false);
    } finally {
      setSaving(false);
    }
  };

  const handleSaveGithub = async () => {
    setSaving(true);
    try {
      const prevConfig = (ghInt?.config ?? {}) as Record<string, unknown>;
      await upsertIntegration("github", {
        config: { ...prevConfig, repo: ghRepo.trim() },
        secret: ghToken.trim() || undefined,
        is_enabled: true,
      });
      setGhToken("");
      setShowGithubModal(false);
      onRefreshProfile();
    } catch (err) {
      alert(err instanceof Error ? err.message : "保存 GitHub 绑定失败");
    } finally {
      setSaving(false);
    }
  };

  const handleOpenPair = async () => {
    setShowPairModal(true);
    try {
      const codeRes = await createDesktopPairingCode();
      setPairing(codeRes);
    } catch (err) {
      alert(err instanceof Error ? err.message : "生成配对链接失败");
    }
  };

  const copyText = async (key: string, text: string) => {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const rolloverLabel = `${String(profile?.nightly_rollover_hour ?? 21).padStart(2, "0")}:${String(
    profile?.nightly_rollover_minute ?? 30
  ).padStart(2, "0")}`;
  const fullPairUrl = pairing ? `${window.location.origin}${pairing.setup_path}` : "";
  const fullIcsUrl = profile ? `${window.location.origin}${profile.ics_path}` : "";

  return (
    <div className="flex h-full flex-col bg-[#F7F8FA]">
      <main className="flex-1 space-y-5 overflow-y-auto px-4 pb-6 pt-5">
        {oauthNotice && (
          <div className="flex items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10B981]" />
              <span>{oauthNotice}</span>
            </div>
            <button type="button" onClick={onDismissOauthNotice} className="text-emerald-700">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* 顶部空间名片 */}
        <section className="flex items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 items-center justify-center rounded-full bg-gradient-to-br from-blue-500 to-indigo-500 text-lg font-bold text-white shadow-sm">
              {(profile?.display_name || profile?.username || "我").slice(0, 1).toUpperCase()}
            </div>
            <div>
              <h1 className="text-base font-bold text-[#111827]">
                {profile?.display_name || "个人工作空间"}
              </h1>
              <p className="mt-0.5 text-xs text-[#6B7280]">
                每日专注上限 {((profile?.daily_capacity_minutes ?? 480) / 60).toFixed(1)} 小时 · 晚间{" "}
                {rolloverLabel} 结转
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={openPrefEditor}
            className="rounded-full p-2 text-[#6B7280] transition hover:bg-slate-100"
            title="编辑偏好"
          >
            <Pencil className="h-4 w-4" />
          </button>
        </section>

        {/* 分组 1：设备与数据源绑定 */}
        <section>
          <h2 className="mb-2 px-1 text-xs font-medium text-[#6B7280]">设备与数据源绑定</h2>
          <div className="divide-y divide-[#F1F5F9] overflow-hidden rounded-2xl border border-[#E5E7EB] bg-white shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
            <button
              type="button"
              onClick={handleOpenGithub}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Github className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">GitHub 代码关联</div>
                  <div className="text-[11px] text-[#6B7280]">
                    {ghInt?.configured
                      ? ghLogin
                        ? `已授权 @${ghLogin}${ghInt.config?.repo ? ` · ${String(ghInt.config.repo)}` : ""}`
                        : `已绑定 ${String(ghInt.config?.repo || "默认仓库")}`
                      : "点击跳转 GitHub 授权，自动同步提交与周报"}
                  </div>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-0.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  ghInt?.configured
                    ? "bg-emerald-50 text-[#10B981]"
                    : "bg-slate-100 text-[#6B7280]"
                }`}
              >
                {ghInt?.configured ? "已连接" : "去授权"}
                <ChevronRight className="h-3 w-3" />
              </span>
            </button>

            <button
              type="button"
              onClick={handleOpenPair}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Monitor className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">实验电脑设备绑定</div>
                  <div className="text-[11px] text-[#6B7280]">
                    {devInt?.configured
                      ? `${String(devInt.config?.device_name || "已绑定设备")} · 已配置`
                      : "三步完成绑定，随时查显卡与训练日志"}
                  </div>
                </div>
              </div>
              <span className="inline-flex items-center gap-0.5 rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-[#2563EB]">
                {devInt?.configured ? "管理设备" : "去绑定"}
                <ChevronRight className="h-3 w-3" />
              </span>
            </button>

            <button
              type="button"
              onClick={() => fullIcsUrl && copyText("ics", fullIcsUrl)}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Calendar className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">手机系统日历订阅</div>
                  <div className="text-[11px] text-[#6B7280]">提前 10 分钟原生提醒</div>
                </div>
              </div>
              <span className="inline-flex items-center gap-1 text-xs text-[#6B7280]">
                {copiedKey === "ics" ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-[#10B981]" />
                    已复制
                  </>
                ) : (
                  <>
                    复制链接
                    <ChevronRight className="h-3.5 w-3.5" />
                  </>
                )}
              </span>
            </button>
          </div>
        </section>

        {/* 分组 2：个人偏好与记录 */}
        <section>
          <h2 className="mb-2 px-1 text-xs font-medium text-[#6B7280]">个人偏好与记录</h2>
          <div className="divide-y divide-[#F1F5F9] overflow-hidden rounded-2xl border border-[#E5E7EB] bg-white shadow-[0_2px_10px_rgba(15,23,42,0.03)]">
            <button
              type="button"
              onClick={openPrefEditor}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Clock className="h-4.5 w-4.5" />
                </div>
                <span className="text-sm font-medium text-[#111827]">个人容量与提醒偏好</span>
              </div>
              <span className="inline-flex items-center gap-0.5 text-xs text-[#6B7280]">
                {Math.round((profile?.daily_capacity_minutes ?? 480) / 60)}h/天 · {rolloverLabel}
                <ChevronRight className="h-3.5 w-3.5" />
              </span>
            </button>

            <button
              type="button"
              onClick={() => setShowLedgerModal(true)}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <BookOpen className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">全部日程与复盘记录</div>
                  <div className="text-[11px] text-[#6B7280]">共 {events.length} 条记录，可随时补充复盘</div>
                </div>
              </div>
              <ChevronRight className="h-4 w-4 text-[#6B7280]" />
            </button>

            <button
              type="button"
              onClick={onLaunchSunlogin}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Smartphone className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">快捷远程协助</div>
                  <div className="text-[11px] text-[#6B7280]">一键打开实验电脑向日葵</div>
                </div>
              </div>
              <ChevronRight className="h-4 w-4 text-[#6B7280]" />
            </button>
          </div>
        </section>

        {/* 底部管理与退出 */}
        <section className="space-y-2.5">
          <button
            type="button"
            onClick={() => navigateTo("/admin")}
            className="flex w-full items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white px-4 py-3.5 text-left shadow-[0_2px_10px_rgba(15,23,42,0.03)] transition hover:bg-slate-50"
          >
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                <SlidersHorizontal className="h-4.5 w-4.5" />
              </div>
              <div>
                <div className="text-sm font-medium text-[#111827]">开发者管理与调试后台</div>
                <div className="text-[11px] text-[#6B7280]">查看完整追踪日志与系统调试面板</div>
              </div>
            </div>
            <ChevronRight className="h-4 w-4 text-[#6B7280]" />
          </button>

          <button
            type="button"
            onClick={onLogout}
            className="flex w-full items-center justify-center gap-1.5 rounded-2xl border border-[#E5E7EB] bg-white py-3 text-sm font-medium text-[#F43F5E] transition hover:bg-rose-50"
          >
            <LogOut className="h-4 w-4" />
            退出当前账号
          </button>
        </section>
      </main>

      {/* 偏好编辑弹窗 */}
      {showPrefModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowPrefModal(false)}
        >
          <div
            className="w-full max-w-sm rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">个人偏好设置</h3>
              <button type="button" onClick={() => setShowPrefModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">显示昵称</label>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">每日专注上限（小时）</label>
                <input
                  type="number"
                  min={1}
                  max={16}
                  step={0.5}
                  value={capacityHours}
                  onChange={(e) => setCapacityHours(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">晚间未完成结转时间</label>
                <input
                  type="time"
                  value={rolloverTime}
                  onChange={(e) => setRolloverTime(e.target.value)}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
            </div>
            <button
              type="button"
              disabled={saving}
              onClick={handleSavePrefs}
              className="mt-4 w-full rounded-xl bg-[#2563EB] py-2.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {saving ? "保存中..." : "保存偏好"}
            </button>
          </div>
        </div>
      )}

      {/* GitHub 授权弹窗（支持一键跳转官方授权 + 手动 Token 备用） */}
      {showGithubModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowGithubModal(false)}
        >
          <div
            className="max-h-[85vh] w-full max-w-sm overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">GitHub 代码关联</h3>
              <button type="button" onClick={() => setShowGithubModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>

            {ghOAuthLoading ? (
              <div className="flex items-center justify-center py-6 text-xs text-[#6B7280]">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-[#2563EB]" />
                正在准备 GitHub 授权信息...
              </div>
            ) : ghOAuthInfo?.oauth_configured && ghOAuthInfo.authorize_url ? (
              <div className="mb-4 rounded-2xl border border-slate-200 bg-[#F7F8FA] p-3.5">
                <p className="text-xs leading-relaxed text-[#374151]">
                  {ghLogin
                    ? `当前已授权账号 @${ghLogin}，如需切换账号可重新授权。`
                    : "点击下方按钮将跳转至 GitHub 官方页面完成一键授权，授权后自动返回。"}
                </p>
                <a
                  href={ghOAuthInfo.authorize_url}
                  className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-[#111827] py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800"
                >
                  <Github className="h-4 w-4" />
                  <span>{ghLogin ? "重新前往 GitHub 授权" : "前往 GitHub 一键授权"}</span>
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>
            ) : (
              <div className="mb-4 rounded-2xl border border-amber-200 bg-amber-50/70 p-3 text-[11px] leading-relaxed text-amber-900">
                <div className="font-semibold">尚未开启 GitHub 一键跳转授权</div>
                <p className="mt-1">
                  在 GitHub → Settings → Developer settings → OAuth Apps 新建应用，把回调地址填为下方链接，再把 Client ID 和 Secret 写入后端 `.env` 即可启用跳转授权：
                </p>
                {ghOAuthInfo?.callback_url && (
                  <button
                    type="button"
                    onClick={() => copyText("gh_cb", ghOAuthInfo.callback_url)}
                    className="mt-2 flex w-full items-center justify-between gap-2 rounded-lg bg-white px-2.5 py-1.5 font-mono text-[10px] text-slate-700"
                  >
                    <span className="truncate">{ghOAuthInfo.callback_url}</span>
                    {copiedKey === "gh_cb" ? (
                      <Check className="h-3.5 w-3.5 shrink-0 text-[#10B981]" />
                    ) : (
                      <Copy className="h-3.5 w-3.5 shrink-0 text-[#6B7280]" />
                    )}
                  </button>
                )}
              </div>
            )}

            <div className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">默认追踪仓库（owner/repo）</label>
                <input
                  value={ghRepo}
                  onChange={(e) => setGhRepo(e.target.value)}
                  placeholder="例如：yourname/research-repo"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>

              <div>
                <button
                  type="button"
                  onClick={() => setShowManualGhToken((v) => !v)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2563EB]"
                >
                  <span>备用方式：手动填写个人访问令牌</span>
                  <ChevronDown
                    className={`h-3.5 w-3.5 transition-transform ${
                      showManualGhToken ? "rotate-180" : ""
                    }`}
                  />
                </button>
                {showManualGhToken && (
                  <div className="mt-2">
                    <input
                      type="password"
                      value={ghToken}
                      onChange={(e) => setGhToken(e.target.value)}
                      placeholder={ghInt?.has_secret ? "留空保持当前授权不变" : "粘贴 ghp_..."}
                      className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                    />
                    <p className="mt-1 text-[10px] text-[#9CA3AF]">
                      令牌将加密安全保存，不会明文回显。
                    </p>
                  </div>
                )}
              </div>
            </div>

            <button
              type="button"
              disabled={saving}
              onClick={handleSaveGithub}
              className="mt-4 w-full rounded-xl bg-[#2563EB] py-2.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {saving ? "保存中..." : "保存仓库与配置"}
            </button>
          </div>
        </div>
      )}

      {/* 实验电脑绑定三步向导弹窗 */}
      {showPairModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowPairModal(false)}
        >
          <div
            className="max-h-[85vh] w-full max-w-sm overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">如何绑定实验电脑</h3>
              <button type="button" onClick={() => setShowPairModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              {/* 第 1 步 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#2563EB] text-[11px] text-white">
                    1
                  </span>
                  <span>在实验电脑启动设备服务</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                  在要监控的电脑终端里运行下方命令（日志路径在电脑的 `backend/.env` 中配置）：
                </p>
                <div className="mt-2 flex items-center justify-between rounded-xl bg-slate-900 px-3 py-2 font-mono text-[11px] text-emerald-300">
                  <span className="inline-flex items-center gap-1.5">
                    <Terminal className="h-3.5 w-3.5" />
                    make mcp-device
                  </span>
                  <button
                    type="button"
                    onClick={() => copyText("cmd_device", "make mcp-device")}
                    className="rounded bg-white/10 px-2 py-0.5 text-[10px] text-white"
                  >
                    {copiedKey === "cmd_device" ? "已复制" : "复制"}
                  </button>
                </div>
              </div>

              {/* 第 2 步 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#2563EB] text-[11px] text-white">
                    2
                  </span>
                  <span>确认电脑的访问地址</span>
                </div>
                <ul className="mt-1.5 space-y-1 text-[11px] text-[#6B7280]">
                  <li>• 同一台电脑：`http://127.0.0.1:8004/mcp`</li>
                  <li>• 同一 Wi-Fi / 局域网：`http://电脑局域网IP:8004/mcp`</li>
                  <li>• 跨网络远程（推荐 Tailscale）：`http://100.x.x.x:8004/mcp`</li>
                </ul>
              </div>

              {/* 第 3 步 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <span className="flex h-5 w-5 items-center justify-center rounded-full bg-[#2563EB] text-[11px] text-white">
                    3
                  </span>
                  <span>在电脑浏览器打开配对链接填入并测试</span>
                </div>
                <p className="mt-1.5 text-[11px] text-[#6B7280]">
                  下方是一次性免密配对链接（15 分钟有效），发到电脑打开填写更方便：
                </p>
                <div className="mt-2 flex items-center gap-2 rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 text-[11px] text-[#111827]">
                  <Link2 className="h-3.5 w-3.5 shrink-0 text-[#2563EB]" />
                  <span className="truncate font-mono">{fullPairUrl || "生成中..."}</span>
                </div>
              </div>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={!fullPairUrl}
                onClick={() => copyText("pair", fullPairUrl)}
                className="flex items-center justify-center gap-1 rounded-xl bg-[#2563EB] py-2.5 text-xs font-medium text-white disabled:opacity-50"
              >
                {copiedKey === "pair" ? (
                  <Check className="h-3.5 w-3.5" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
                {copiedKey === "pair" ? "已复制链接" : "复制发到电脑"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowPairModal(false);
                  navigateTo("/setup/desktop");
                }}
                className="rounded-xl border border-[#E5E7EB] bg-white py-2.5 text-xs font-medium text-[#111827]"
              >
                本机直接去绑定
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 历史记录与复盘简易抽屉 */}
      {showLedgerModal && (
        <div
          className="fixed inset-0 z-30 flex items-end justify-center bg-slate-900/35"
          onClick={() => setShowLedgerModal(false)}
        >
          <div
            className="flex max-h-[80vh] w-full max-w-[460px] flex-col rounded-t-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">全部日程与复盘</h3>
              <button type="button" onClick={() => setShowLedgerModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>
            <div className="flex-1 space-y-2.5 overflow-y-auto">
              {events.length === 0 ? (
                <p className="py-10 text-center text-xs text-[#6B7280]">暂无记录</p>
              ) : (
                events.map((ev) => (
                  <div
                    key={ev.id}
                    className="flex items-center justify-between rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] px-3.5 py-3 text-xs"
                  >
                    <div className="min-w-0 flex-1 pr-2">
                      <div className="truncate font-semibold text-[#111827]">{ev.title}</div>
                      <div className="mt-0.5 text-[11px] text-[#6B7280]">
                        {ev.status === "done"
                          ? "已完成"
                          : ev.status === "cancelled"
                          ? "已取消"
                          : "进行中"}
                        {ev.actual_minutes ? ` · 实际耗时 ${ev.actual_minutes} 分钟` : ""}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setShowLedgerModal(false);
                        onOpenReflection(ev);
                      }}
                      className="shrink-0 rounded-full border border-[#E5E7EB] bg-white px-3 py-1 font-medium text-[#2563EB]"
                    >
                      复盘
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}