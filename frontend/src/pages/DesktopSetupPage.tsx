import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Bell,
  CheckCircle2,
  Github,
  Loader2,
  Monitor,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  exchangePairingCode,
  fetchDeviceProbe,
  fetchUserProfile,
  upsertIntegration,
} from "../api/chat";
import { LoginView } from "../components/LoginView";
import { useAppStore } from "../store/useAppStore";
import type { UserProfileSettings } from "../types";
import { navigateTo } from "./navigation";

export function DesktopSetupPage() {
  const token = useAppStore((s) => s.token);
  const setAuth = useAppStore((s) => s.setAuth);

  const [exchanging, setExchanging] = useState(false);
  const [pairError, setPairError] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfileSettings | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  const [ghRepo, setGhRepo] = useState("");
  const [ghToken, setGhToken] = useState("");
  const [notionToken, setNotionToken] = useState("");
  const [deviceName, setDeviceName] = useState("实验室 4090 台式机");
  const [deviceUrl, setDeviceUrl] = useState("");
  const [deviceAlias, setDeviceAlias] = useState("");
  const [deviceToken, setDeviceToken] = useState("");
  const [feishuWebhook, setFeishuWebhook] = useState("");
  const [busyProvider, setBusyProvider] = useState<string | null>(null);
  const [probeResult, setProbeResult] = useState<string | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    if (!code) return;

    setExchanging(true);
    setPairError(null);
    exchangePairingCode(code)
      .then((res) => {
        setAuth(res.access_token, res.username, res.role, res.display_name);
        window.history.replaceState({}, "", "/setup/desktop");
      })
      .catch((err) => {
        setPairError(err instanceof Error ? err.message : "配对链接无效或已过期");
      })
      .finally(() => setExchanging(false));
  }, [setAuth]);

  const loadProfile = async () => {
    try {
      const p = await fetchUserProfile();
      setProfile(p);
      const gh = p.integrations.find((i) => i.provider === "github");
      const dev = p.integrations.find((i) => i.provider === "device_probe");
      setGhRepo(String(gh?.config?.repo ?? ""));
      setDeviceName(String(dev?.config?.device_name ?? "实验室 4090 台式机"));
      setDeviceUrl(String(dev?.config?.mcp_url ?? ""));
      setDeviceAlias(String(dev?.config?.default_log_alias ?? ""));
    } catch {
      // ignore if token expired
    }
  };

  useEffect(() => {
    if (token) void loadProfile();
  }, [token]);

  if (exchanging) {
    return (
      <div className="flex min-h-full items-center justify-center bg-[#EEF0F4]">
        <div className="flex items-center gap-2 rounded-2xl bg-white px-6 py-4 text-sm text-[#111827] shadow-sm">
          <Loader2 className="h-4 w-4 animate-spin text-[#2563EB]" />
          正在安全核验电脑端一次性配对链接...
        </div>
      </div>
    );
  }

  if (!token) {
    return (
      <div className="flex min-h-full flex-col bg-[#EEF0F4]">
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
      setSavedNotice(`已加密保存「${label}」配置（AES-256-GCM）`);
    } catch (err) {
      alert(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusyProvider(null);
    }
  };

  const handleTestProbe = async () => {
    setProbeResult("检测中...");
    try {
      const res = await fetchDeviceProbe(deviceAlias || undefined);
      setProbeResult(`连接成功：${res.gpu_summary}`);
    } catch (err) {
      setProbeResult(`检测失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const getMask = (provider: string) =>
    profile?.integrations.find((i) => i.provider === provider)?.secret_mask ?? null;

  return (
    <div className="min-h-full bg-[#F7F8FA] px-4 py-8">
      <div className="mx-auto max-w-4xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#E5E7EB] bg-white px-5 py-4 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold text-[#111827]">电脑端宽屏绑定中心</h1>
              <p className="text-xs text-[#6B7280]">
                当前账号：{profile?.display_name || profile?.username} · 所有密钥经 AES-256-GCM 绑定租户加密落库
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
              返回用户端
            </button>
            <button
              type="button"
              onClick={() => navigateTo("/admin")}
              className="rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              管理调试后台
            </button>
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
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <Github className="h-5 w-5" />
              <span>GitHub 代码提交关联</span>
            </div>
            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">默认仓库（owner/repo）</label>
                <input
                  value={ghRepo}
                  onChange={(e) => setGhRepo(e.target.value)}
                  placeholder="例如：username/my-project"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  只读 PAT {getMask("github") ? `（已保存：${getMask("github")}）` : ""}
                </label>
                <input
                  type="password"
                  value={ghToken}
                  onChange={(e) => setGhToken(e.target.value)}
                  placeholder="留空保持不变"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <button
                type="button"
                disabled={busyProvider === "github"}
                onClick={() =>
                  saveProvider("github", { repo: ghRepo.trim() }, ghToken, () => setGhToken(""), "GitHub")
                }
                className="w-full rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
              >
                加密保存 GitHub 绑定
              </button>
            </div>
          </section>

          {/* Device Probe */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <Monitor className="h-5 w-5" />
              <span>实验电脑设备巡检绑定</span>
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
                <label className="mb-1 block text-[#6B7280]">专网 MCP 地址（Tailscale / 内网）</label>
                <input
                  value={deviceUrl}
                  onChange={(e) => setDeviceUrl(e.target.value)}
                  placeholder="http://100.x.x.x:8004/mcp"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">默认实验日志别名</label>
                <input
                  value={deviceAlias}
                  onChange={(e) => setDeviceAlias(e.target.value)}
                  placeholder="例如：train_main"
                  className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  设备 Bearer Token {getMask("device_probe") ? `（已保存：${getMask("device_probe")}）` : ""}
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
                      "实验电脑"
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
                  测试只读巡检
                </button>
              </div>
              {probeResult && <p className="text-[11px] text-[#6B7280]">{probeResult}</p>}
            </div>
          </section>

          {/* Notion */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <ShieldCheck className="h-5 w-5 text-indigo-600" />
              <span>Notion 文档只读授权</span>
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
                加密保存 Notion
              </button>
            </div>
          </section>

          {/* Feishu Webhook */}
          <section className="space-y-3 rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-sm">
            <div className="flex items-center gap-2 font-semibold text-[#111827]">
              <Bell className="h-5 w-5 text-emerald-600" />
              <span>飞书机器人提醒兜底</span>
            </div>
            <div className="space-y-2.5 text-xs">
              <div>
                <label className="mb-1 block text-[#6B7280]">
                  Webhook URL {getMask("feishu") ? `（已保存：${getMask("feishu")}）` : ""}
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
                  saveProvider("feishu", {}, feishuWebhook, () => setFeishuWebhook(""), "飞书 Webhook")
                }
                className="w-full rounded-xl bg-[#2563EB] py-2 text-xs font-medium text-white disabled:opacity-50"
              >
                加密保存提醒通道
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
