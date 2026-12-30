import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Bell,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Github,
  Loader2,
  Monitor,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import {
  exchangePairingCode,
  fetchDeviceProbe,
  fetchUserProfile,
  startGithubOAuth,
  upsertIntegration,
} from "../api/chat";
import { LoginView } from "../components/LoginView";
import { useAppStore } from "../store/useAppStore";
import type { GithubOAuthStartResponse, UserProfileSettings } from "../types";
import { navigateTo } from "./navigation";

const GITHUB_PAT_CREATE_URL =
  "https://github.com/settings/tokens/new?scopes=repo,read:user&description=AI-Chief-of-Staff";

const consumedPairCodes = new Set<string>();

export function DesktopSetupPage() {
  const queryClient = useQueryClient();
  const token = useAppStore((s) => s.token);
  const username = useAppStore((s) => s.username);
  const setAuth = useAppStore((s) => s.setAuth);

  const [exchanging, setExchanging] = useState(false);
  const [pairError, setPairError] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfileSettings | null>(null);
  const [ghOAuth, setGhOAuth] = useState<GithubOAuthStartResponse | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [copiedCmd, setCopiedCmd] = useState(false);

  const [ghRepo, setGhRepo] = useState("");
  const [ghToken, setGhToken] = useState("");
  const [notionToken, setNotionToken] = useState("");
  const [deviceName, setDeviceName] = useState("我的常用电脑");
  const [deviceUrl, setDeviceUrl] = useState("");
  const [deviceAlias, setDeviceAlias] = useState("");
  const [deviceToken, setDeviceToken] = useState("");
  const [feishuWebhook, setFeishuWebhook] = useState("");
  const [busyProvider, setBusyProvider] = useState<string | null>(null);
  const [probeResult, setProbeResult] = useState<string | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    if (!code || consumedPairCodes.has(code)) return;
    consumedPairCodes.add(code);

    setExchanging(true);
    setPairError(null);
    exchangePairingCode(code)
      .then((res) => {
        queryClient.clear();
        setAuth(res.access_token, res.username, res.role, res.display_name);
        window.history.replaceState({}, "", "/setup/desktop");
      })
      .catch((err) => {
        setPairError(err instanceof Error ? err.message : "配对链接无效或已过期");
      })
      .finally(() => setExchanging(false));
  }, [setAuth, queryClient]);

  const loadProfile = async () => {
    try {
      const [p, oauth] = await Promise.all([
        fetchUserProfile(),
        startGithubOAuth().catch(() => null),
      ]);
      setProfile(p);
      setGhOAuth(oauth);
      const gh = p.integrations.find((i) => i.provider === "github");
      const dev = p.integrations.find((i) => i.provider === "device_probe");
      setGhRepo(String(gh?.config?.repo ?? ""));
      setDeviceName(String(dev?.config?.device_name ?? "我的常用电脑"));
      setDeviceUrl(String(dev?.config?.mcp_url ?? ""));
      setDeviceAlias(String(dev?.config?.default_log_alias ?? ""));
    } catch {
      // ignore if token expired
    }
  };

  useEffect(() => {
    setProfile(null);
    setGhOAuth(null);
    setSavedNotice(null);
    setProbeResult(null);
    setGhRepo("");
    setGhToken("");
    setNotionToken("");
    setDeviceName("我的常用电脑");
    setDeviceUrl("");
    setDeviceAlias("");
    setDeviceToken("");
    setFeishuWebhook("");
    if (token) void loadProfile();
  }, [token, username]);

  if (exchanging) {
    return (
      <div className="flex h-full items-center justify-center overflow-y-auto bg-[#EEF0F4]">
        <div className="flex items-center gap-2 rounded-2xl bg-white px-6 py-4 text-sm text-[#111827] shadow-sm">
          <Loader2 className="h-4 w-4 animate-spin text-[#2563EB]" />
          正在核验电脑端一次性配对链接...
        </div>
      </div>
    );
  }

  if (!token) {
    return (
      <div className="scroll-area-touch flex h-full flex-col overflow-y-auto bg-[#EEF0F4]">
        {pairError && (
          <div className="mx-auto mt-6 max-w-sm rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
            {pairError}
          </div>
        )}
        <LoginView />
      </div>
    );
  }

  const saveProvider = async (
    provider: string,
    config: Record<string, unknown>,
    secret: string,
    clearInput: () => void,
    label: string
  ) => {
    setBusyProvider(provider);
    setSavedNotice(null);
    try {
      await upsertIntegration(provider, {
        config,
        secret: secret.trim() || undefined,
        is_enabled: true,
      });
      clearInput();
      await loadProfile();
      setSavedNotice(`已安全保存「${label}」绑定配置`);
    } catch (err) {
      setSavedNotice(`保存失败：${err instanceof Error ? err.message : "请稍后再试"}`);
    } finally {
      setBusyProvider(null);
    }
  };

  const handleTestProbe = async () => {
    setProbeResult("正在通过专网连接对端电脑...");
    try {
      const res = await fetchDeviceProbe(deviceAlias || undefined);
      setProbeResult(`连接成功：${res.gpu_summary}`);
    } catch (err) {
      setProbeResult(`连接失败：${err instanceof Error ? err.message : "请检查 Tailscale 与服务状态"}`);
    }
  };

  const handleCopyCmd = async () => {
    await navigator.clipboard.writeText("make mcp-device");
    setCopiedCmd(true);
    setTimeout(() => setCopiedCmd(false), 1800);
  };

  const getMask = (provider: string) =>
    profile?.integrations.find((i) => i.provider === provider)?.secret_mask ?? null;

  const ghLogin = String(
    profile?.integrations.find((i) => i.provider === "github")?.config?.github_login ?? ""
  ).trim();

  return (
    <div className="scroll-area-touch h-full overflow-y-auto bg-[#F7F8FA] px-4 py-8">
      <div className="mx-auto max-w-4xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E5E7EB] bg-white px-5 py-4 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold text-[#111827]">电脑端设备与账号绑定中心</h1>
              <p className="text-xs text-[#6B7280]">
                当前账号：{profile?.display_name || profile?.username} · 所有授权信息仅属于当前账号并加密保存
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => navigateTo("/")}
              className="inline-flex items-center gap-1 rounded-xl border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#111827] hover:bg-slate-50"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              返回主页
            </button>
            {profile?.role === "admin" && (
              <button
                type="button"
                onClick={() => navigateTo("/admin")}
                className="rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                管理调试后台
              </button>
            )}
          </div>
        </header>

        {savedNotice && (
          <div className="flex items-center gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-800">
            <CheckCircle2 className="h-4 w-4" />
            {savedNotice}
          </div>
        )}

        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          {/* GitHub */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-semibold text-[#111827]">
                <Github className="h-5 w-5" />
                <span>GitHub 代码提交关联</span>
              </div>
              {ghLogin && (
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-[#10B981]">
                  @{ghLogin}
                </span>
              )}
            </div>

            {ghOAuth?.oauth_configured && ghOAuth.authorize_url ? (
              <a
                href={ghOAuth.authorize_url}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#111827] py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800"
              >
                <Github className="h-4 w-4" />
                <span>{ghLogin ? "重新前往 GitHub 授权" : "前往 GitHub 一键授权"}</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            ) : (
              <a
                href={GITHUB_PAT_CREATE_URL}
                target="_blank"
                rel="noreferrer"
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#111827] py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800"
              >
                <Github className="h-4 w-4" />
                <span>去 GitHub 生成只读令牌（已预勾权限）</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            )}

            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">默认追踪仓库（owner/repo）</label>
                <input
                  value={ghRepo}
                  onChange={(e) => setGhRepo(e.target.value)}
                  placeholder="例如：username/my-project"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  个人访问令牌 {getMask("github") ? `（已保存：${getMask("github")}）` : ""}
                </label>
                <input
                  type="password"
                  value={ghToken}
                  onChange={(e) => setGhToken(e.target.value)}
                  placeholder={ghOAuth?.oauth_configured ? "已一键授权可留空" : "粘贴 ghp_..."}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <button
                type="button"
                disabled={busyProvider === "github"}
                onClick={() =>
                  saveProvider(
                    "github",
                    {
                      ...(profile?.integrations.find((i) => i.provider === "github")?.config ?? {}),
                      repo: ghRepo.trim(),
                    },
                    ghToken,
                    () => setGhToken(""),
                    "GitHub"
                  )
                }
                className="w-full rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
              >
                保存 GitHub 配置
              </button>
            </div>
          </section>

          {/* Device Probe */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <Monitor className="h-5 w-5" />
              <span>对端电脑设备绑定</span>
            </div>

            <div className="rounded-xl border border-blue-100 bg-blue-50/70 p-3 text-[11px] leading-relaxed text-slate-700">
              <div className="font-semibold text-[#111827]">云端跨网绑定步骤：</div>
              <p className="mt-1">
                1. 确保对端电脑与后端云服务器已登录同一 Tailscale 账号，查看对端电脑的 `100.x.x.x` 专网 IP；
              </p>
              <p className="mt-1">2. 在对端电脑终端运行下方命令启动只读监控服务：</p>
              <div className="mt-1 flex items-center justify-between rounded-lg bg-slate-900 px-2.5 py-1.5 font-mono text-[11px] text-emerald-300">
                <span className="inline-flex items-center gap-1.5">
                  <Terminal className="h-3.5 w-3.5" />
                  make mcp-device
                </span>
                <button
                  type="button"
                  onClick={handleCopyCmd}
                  className="inline-flex items-center gap-1 rounded bg-white/10 px-2 py-0.5 text-[10px] text-white"
                >
                  {copiedCmd ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                  {copiedCmd ? "已复制" : "复制"}
                </button>
              </div>
              <p className="mt-1.5">
                3. 在下方填入 `http://100.x.x.x:8004/mcp` 与对端电脑的访问口令（`MCP_AUTH_TOKEN`），保存后点「测试连接」。
              </p>
            </div>

            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">设备备注名</label>
                <input
                  value={deviceName}
                  onChange={(e) => setDeviceName(e.target.value)}
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">对端电脑专网服务地址</label>
                <input
                  value={deviceUrl}
                  onChange={(e) => setDeviceUrl(e.target.value)}
                  placeholder="http://100.x.x.x:8004/mcp"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">默认设备日志别名（可选）</label>
                <input
                  value={deviceAlias}
                  onChange={(e) => setDeviceAlias(e.target.value)}
                  placeholder="对应对端电脑 .env 中 DEVICE_EXPERIMENT_LOGS 的别名，如 app_main"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  设备访问口令 {getMask("device_probe") ? `（已保存：${getMask("device_probe")}）` : ""}
                </label>
                <input
                  type="password"
                  value={deviceToken}
                  onChange={(e) => setDeviceToken(e.target.value)}
                  placeholder="留空保持不变"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={busyProvider === "device_probe"}
                  onClick={() =>
                    saveProvider(
                      "device_probe",
                      {
                        device_name: deviceName.trim(),
                        mcp_url: deviceUrl.trim(),
                        default_log_alias: deviceAlias.trim(),
                      },
                      deviceToken,
                      () => setDeviceToken(""),
                      "对端电脑"
                    )
                  }
                  className="rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
                >
                  保存设备配置
                </button>
                <button
                  type="button"
                  onClick={handleTestProbe}
                  className="rounded-xl border border-[#E5E7EB] bg-white py-2 text-xs font-medium text-[#111827]"
                >
                  测试连接
                </button>
              </div>
              {probeResult && <p className="text-[11px] text-[#374151]">{probeResult}</p>}
            </div>
          </section>

          {/* Notion */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <ShieldCheck className="h-5 w-5 text-indigo-600" />
              <span>Notion 文档只读关联</span>
            </div>
            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  Integration Token {getMask("notion") ? `（已保存：${getMask("notion")}）` : ""}
                </label>
                <input
                  type="password"
                  value={notionToken}
                  onChange={(e) => setNotionToken(e.target.value)}
                  placeholder="secret_..."
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <button
                type="button"
                disabled={busyProvider === "notion"}
                onClick={() =>
                  saveProvider("notion", {}, notionToken, () => setNotionToken(""), "Notion")
                }
                className="w-full rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
              >
                保存 Notion 关联
              </button>
            </div>
          </section>

          {/* Feishu Webhook */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <Bell className="h-5 w-5 text-emerald-600" />
              <span>飞书机器人强提醒兜底</span>
            </div>
            <p className="text-[11px] leading-relaxed text-[#6B7280]">
              在飞书群里添加「自定义机器人」并复制 Webhook 地址填入此处，即可在日程开始前 10 分钟和晚间结转时收到 100% 必达推送。
            </p>
            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  Webhook 地址 {getMask("feishu") ? `（已保存：${getMask("feishu")}）` : ""}
                </label>
                <input
                  type="password"
                  value={feishuWebhook}
                  onChange={(e) => setFeishuWebhook(e.target.value)}
                  placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <button
                type="button"
                disabled={busyProvider === "feishu"}
                onClick={() =>
                  saveProvider("feishu", {}, feishuWebhook, () => setFeishuWebhook(""), "飞书推送")
                }
                className="w-full rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
              >
                保存提醒通道
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}