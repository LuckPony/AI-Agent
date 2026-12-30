import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Bell,
  BellRing,
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  CloudSun,
  Copy,
  Download,
  ExternalLink,
  Github,
  KeyRound,
  Loader2,
  LogOut,
  MapPin,
  Mic,
  Monitor,
  Pencil,
  Search,
  SlidersHorizontal,
  Smartphone,
  Unlink,
  Wind,
  X,
} from "lucide-react";
import {
  deleteIntegration,
  fetchWeatherPreview,
  searchWeatherCity,
  sendWeatherTestPush,
  startGithubOAuth,
  upsertIntegration,
} from "../../api/chat";
import { fetchMyDevices, type UserDeviceItem } from "../../api/devices";
import { buildPublicApiUrl, buildWebcalUrl } from "../../api/config";
import { MyDevicesModal } from "../../components/MyDevicesModal";
import {
  ensureWebPushSubscribed,
  getWebPushBindingStatus,
  sendServerPushTestDetailed,
  type WebPushBindingStatus,
} from "../../lib/webPush";
import type {
  EventRecord,
  GithubOAuthStartResponse,
  UserProfileSettings,
  WeatherCityCandidate,
  WeatherPreviewResponse,
} from "../../types";
import { navigateTo } from "../navigation";

const GITHUB_PAT_CREATE_URL =
  "https://github.com/settings/tokens/new?scopes=repo,read:user&description=AI-Chief-of-Staff";

type NotifPermState = NotificationPermission | "unsupported";

function getInitialNotifPermission(): NotifPermState {
  if (typeof window === "undefined" || !("Notification" in window)) {
    return "unsupported";
  }
  return Notification.permission;
}

interface UserProfileTabProps {
  profile: UserProfileSettings | null;
  events: EventRecord[];
  oauthNotice: { type: "success" | "warning" | "error"; text: string } | null;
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
  const [showCalendarModal, setShowCalendarModal] = useState(false);
  const [showWeatherModal, setShowWeatherModal] = useState(false);
  const [showPairModal, setShowPairModal] = useState(false);
  const [showLedgerModal, setShowLedgerModal] = useState(false);

  const [weatherEnabled, setWeatherEnabled] = useState(true);
  const [weatherCityQuery, setWeatherCityQuery] = useState("");
  const [weatherCityName, setWeatherCityName] = useState("");
  const [weatherLat, setWeatherLat] = useState<number | null>(null);
  const [weatherLon, setWeatherLon] = useState<number | null>(null);
  const [weatherCandidates, setWeatherCandidates] = useState<WeatherCityCandidate[]>([]);
  const [weatherPreview, setWeatherPreview] = useState<WeatherPreviewResponse | null>(null);
  const [weatherBusy, setWeatherBusy] = useState(false);
  const [weatherHint, setWeatherHint] = useState<string | null>(null);
  const [ghHint, setGhHint] = useState<string | null>(null);

  const [displayName, setDisplayName] = useState("");
  const [capacityHours, setCapacityHours] = useState(8);
  const [rolloverTime, setRolloverTime] = useState("21:30");
  const [saving, setSaving] = useState(false);

  const [ghRepo, setGhRepo] = useState("");
  const [ghToken, setGhToken] = useState("");
  const [ghOAuthLoading, setGhOAuthLoading] = useState(false);
  const [ghOAuthInfo, setGhOAuthInfo] = useState<GithubOAuthStartResponse | null>(null);
  const [showManualGhToken, setShowManualGhToken] = useState(false);
  const [showAdminOAuthGuide, setShowAdminOAuthGuide] = useState(false);
  const [unbindingGh, setUnbindingGh] = useState(false);
  const [confirmUnbindGh, setConfirmUnbindGh] = useState(false);

  const [notifPermission, setNotifPermission] = useState<NotifPermState>(
    getInitialNotifPermission
  );
  const [pushStatus, setPushStatus] = useState<WebPushBindingStatus>("unsubscribed");
  const [notifHint, setNotifHint] = useState<string | null>(null);

    const [myDevices, setMyDevices] = useState<UserDeviceItem[]>([]);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const refreshDevices = useCallback(async () => {
    try {
      const list = await fetchMyDevices();
      setMyDevices(list);
    } catch {
      // ignore transient network errors on passive status badge
    }
  }, []);

  useEffect(() => {
    void refreshDevices();
  }, [refreshDevices]);

  const ghInt = profile?.integrations.find((i) => i.provider === "github");
  const feishuInt = profile?.integrations.find((i) => i.provider === "feishu");
  const weatherInt = profile?.integrations.find((i) => i.provider === "weather");
  const weatherSavedCity = String(weatherInt?.config?.city_name ?? "").trim();
  const ghLogin = String(ghInt?.config?.github_login ?? "").trim();
  const isAdmin = profile?.role === "admin";
  const onlineDeviceCount = myDevices.filter((d) => d.is_online).length;

  const openPrefEditor = () => {
    setDisplayName(profile?.display_name || profile?.username || "");
    setCapacityHours(Math.round(((profile?.daily_capacity_minutes ?? 480) / 60) * 10) / 10);
    const hh = String(profile?.nightly_rollover_hour ?? 21).padStart(2, "0");
    const mm = String(profile?.nightly_rollover_minute ?? 30).padStart(2, "0");
    setRolloverTime(`${hh}:${mm}`);
    setShowPrefModal(true);
  };

  const handleOpenWeather = () => {
    const cfg = (weatherInt?.config ?? {}) as Record<string, unknown>;
    const savedCity = String(cfg.city_name ?? "").trim();
    const savedLat = typeof cfg.latitude === "number" ? cfg.latitude : Number(cfg.latitude);
    const savedLon = typeof cfg.longitude === "number" ? cfg.longitude : Number(cfg.longitude);
    const hasCoords = Number.isFinite(savedLat) && Number.isFinite(savedLon) && weatherInt?.configured;
    setWeatherEnabled(weatherInt?.configured ? Boolean(weatherInt.is_enabled) : true);
    setWeatherCityName(savedCity);
    setWeatherCityQuery(savedCity);
    setWeatherLat(hasCoords ? savedLat : null);
    setWeatherLon(hasCoords ? savedLon : null);
    setWeatherCandidates([]);
    setWeatherHint(null);
    setWeatherPreview(null);
    setShowWeatherModal(true);
    if (hasCoords) {
      void fetchWeatherPreview({ lat: savedLat, lon: savedLon, city: savedCity })
        .then(setWeatherPreview)
        .catch(() => null);
    }
  };

  const handleLocateWeather = () => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setWeatherHint("当前浏览器不支持定位，请直接搜索城市名称。");
      return;
    }
    setWeatherBusy(true);
    setWeatherHint("正在请求位置权限...");
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(4));
        const lon = Number(pos.coords.longitude.toFixed(4));
        const label = weatherCityName.trim() || "当前定位";
        setWeatherLat(lat);
        setWeatherLon(lon);
        setWeatherCityName(label);
        setWeatherCandidates([]);
        try {
          const preview = await fetchWeatherPreview({ lat, lon, city: label });
          setWeatherPreview(preview);
          setWeatherHint("已获取位置与实时天气，点击「保存并开启提醒」即可生效。");
        } catch (err) {
          setWeatherHint(err instanceof Error ? err.message : "获取实时天气失败");
        } finally {
          setWeatherBusy(false);
        }
      },
      (err) => {
        setWeatherBusy(false);
        if (err.code === err.PERMISSION_DENIED) {
          setWeatherHint("未允许定位权限，可直接在下方搜索城市名称，同样精准推送天气。");
        } else {
          setWeatherHint("定位超时或失败，可直接在下方搜索城市名称。");
        }
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 }
    );
  };

  const handleSearchWeatherCity = async () => {
    const q = weatherCityQuery.trim();
    if (!q) {
      setWeatherHint("请输入城市名，例如：上海、杭州、北京");
      return;
    }
    setWeatherBusy(true);
    setWeatherHint(null);
    try {
      const list = await searchWeatherCity(q);
      setWeatherCandidates(list);
      if (list.length === 0) {
        setWeatherHint("未找到匹配城市，请尝试输入完整城市中文或拼音。");
      }
    } catch (err) {
      setWeatherHint(err instanceof Error ? err.message : "搜索城市失败");
    } finally {
      setWeatherBusy(false);
    }
  };

  const handlePickWeatherCity = async (item: WeatherCityCandidate) => {
    setWeatherCityName(item.name);
    setWeatherCityQuery(item.name);
    setWeatherLat(item.latitude);
    setWeatherLon(item.longitude);
    setWeatherCandidates([]);
    setWeatherBusy(true);
    setWeatherHint(null);
    try {
      const preview = await fetchWeatherPreview({
        lat: item.latitude,
        lon: item.longitude,
        city: item.name,
      });
      setWeatherPreview(preview);
    } catch (err) {
      setWeatherHint(err instanceof Error ? err.message : "拉取天气预览失败");
    } finally {
      setWeatherBusy(false);
    }
  };

  const handleSaveWeather = async () => {
    if (weatherLat === null || weatherLon === null) {
      setWeatherHint("请先点击「定位当前位置」或搜索并选中一个城市。");
      return;
    }
    setWeatherBusy(true);
    setWeatherHint(null);
    try {
      await upsertIntegration("weather", {
        config: {
          city_name: weatherCityName.trim() || "当前位置",
          latitude: weatherLat,
          longitude: weatherLon,
          timezone: "Asia/Shanghai",
          morning_hour: 7,
          noon_hour: 12,
          evening_hour: 17,
        },
        is_enabled: weatherEnabled,
      });
      onRefreshProfile();
      setWeatherHint(
        weatherEnabled
          ? "已保存！每天 07:00、12:00、17:00 将为你自动推送天气提醒。"
          : "已保存位置并暂停定时天气提醒。"
      );
    } catch (err) {
      setWeatherHint(err instanceof Error ? err.message : "保存天气设置失败");
    } finally {
      setWeatherBusy(false);
    }
  };

  const handleTestWeatherPush = async () => {
    if (weatherLat === null || weatherLon === null) {
      setWeatherHint("请先保存城市位置后再测试推送。");
      return;
    }
    setWeatherBusy(true);
    setWeatherHint(null);
    try {
      await upsertIntegration("weather", {
        config: {
          city_name: weatherCityName.trim() || "当前位置",
          latitude: weatherLat,
          longitude: weatherLon,
          timezone: "Asia/Shanghai",
          morning_hour: 7,
          noon_hour: 12,
          evening_hour: 17,
        },
        is_enabled: weatherEnabled,
      });
      onRefreshProfile();
      const res = await sendWeatherTestPush();
      setWeatherHint(
        res.delivered_web_push
          ? "已通过真实后台推送发出当前天气通知！可以锁屏查看。"
          : "已生成天气提醒并在应用内下发；若要锁屏收到，请先在「手机系统日历与通知提醒」里开启系统通知。"
      );
    } catch (err) {
      setWeatherHint(err instanceof Error ? err.message : "发送测试天气通知失败");
    } finally {
      setWeatherBusy(false);
    }
  };

  const handleOpenGithub = async () => {
    setGhRepo(String(ghInt?.config?.repo ?? ""));
    setGhToken("");
    setGhHint(null);
    setShowManualGhToken(false);
    setShowAdminOAuthGuide(false);
    setConfirmUnbindGh(false);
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

  const handleUnbindGithub = async () => {
    setUnbindingGh(true);
    try {
      await deleteIntegration("github");
      setConfirmUnbindGh(false);
      setShowGithubModal(false);
      onRefreshProfile();
    } catch (err) {
      setGhHint(err instanceof Error ? err.message : "解除绑定失败");
    } finally {
      setUnbindingGh(false);
    }
  };

  const handleSavePrefs = async () => {
    const [hhStr, mmStr] = rolloverTime.split(":");
    const parsedHour = Number.parseInt(hhStr ?? "", 10);
    const parsedMinute = Number.parseInt(mmStr ?? "", 10);
    setSaving(true);
    try {
      await onSavePreferences({
        display_name: displayName.trim() || profile?.username || "个人工作空间",
        daily_capacity_minutes: Math.max(60, Math.min(960, Math.round(capacityHours * 60))),
        nightly_rollover_hour: Math.max(
          0,
          Math.min(23, Number.isNaN(parsedHour) ? 21 : parsedHour)
        ),
        nightly_rollover_minute: Math.max(
          0,
          Math.min(59, Number.isNaN(parsedMinute) ? 30 : parsedMinute)
        ),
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
      setGhHint(err instanceof Error ? err.message : "保存 GitHub 绑定失败");
    } finally {
      setSaving(false);
    }
  };

  const handleOpenPair = () => {
    setShowPairModal(true);
  };

  const handleRequestNotifPermission = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) {
      setNotifPermission("unsupported");
      setNotifHint("当前浏览器暂不支持网页通知，iPhone 请先通过「分享 → 添加到主屏幕」打开。");
      return;
    }
    try {
      const res = await Notification.requestPermission();
      setNotifPermission(res);
      if (res === "granted") {
        const pushOk = await ensureWebPushSubscribed();
        setPushStatus(pushOk ? "active" : "needs_resync");
        setNotifHint(
          pushOk
            ? "已开启系统通知并绑定后台锁屏推送！以后即使关闭网页或锁屏也会准时提醒。"
            : "已开启通知权限，但后台推送订阅未成功（请确认通过 HTTPS 打开且已添加到主屏幕）。"
        );
      } else if (res === "denied") {
        setPushStatus("denied");
        setNotifHint("通知权限已被拒绝，如需开启请前往手机「设置 → 懂事助手 → 通知」中允许。");
      }
    } catch {
      setNotifHint("未能弹出通知授权框，请确认当前是通过 HTTPS 域名访问。");
    }
  };

  const handleSendTestNotif = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) return;
    if (Notification.permission !== "granted") {
      await handleRequestNotifPermission();
      return;
    }
    try {
      const subscribed = await ensureWebPushSubscribed();
      setPushStatus(subscribed ? "active" : "needs_resync");
      if (subscribed) {
        const report = await sendServerPushTestDetailed();
        if (report.sent_count > 0) {
          const cleanupNote =
            report.pruned_count > 0
              ? `（已顺带清理 ${report.pruned_count} 个历史失效订阅）`
              : "";
          setNotifHint(
            `已通过真实后台推送向 ${report.sent_count} 台设备发出验证通知${cleanupNote}！现在可以锁屏验证是否弹出。`
          );
          return;
        }
        if (report.subscription_count === 0) {
          setNotifHint("服务端暂未收到当前设备的推送订阅，请退出重登或重新从主屏幕打开后再点一次。");
          return;
        }
        if (report.failed_count > 0) {
          setNotifHint(
            `后台推送投递失败（共 ${report.subscription_count} 个订阅，已清理 ${report.pruned_count} 个失效订阅），请再点一次「发一条测试通知」自动重绑。`
          );
          return;
        }
      }
      const reg = await navigator.serviceWorker?.getRegistration();
      if (reg) {
        await reg.showNotification("懂事助手 · 本地测试提醒", {
          body: "前台通知正常！但后台推送通道暂未就绪，请检查 HTTPS 或重新打开 App。",
          icon: "/icon-192.png",
          tag: "chief-of-staff-test",
        });
      } else {
        new Notification("懂事助手 · 本地测试提醒", {
          body: "前台通知正常！重要日程开始前 10 分钟将会提醒你。",
        });
      }
      setNotifHint("已发送本地测试通知；若锁屏收不到，请绑定下方「飞书机器人」或使用「加入手机日历」。");
    } catch {
      setNotifHint("测试通知发送失败，请检查系统是否开启了勿扰模式。");
    }
  };

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      setNotifHint("当前环境不支持自动复制，请长按手动复制。");
    }
  };

  const rolloverLabel = `${String(profile?.nightly_rollover_hour ?? 21).padStart(2, "0")}:${String(
    profile?.nightly_rollover_minute ?? 30
  ).padStart(2, "0")}`;
  const fullIcsUrl = profile ? buildPublicApiUrl(profile.ics_path) : "";
  const webcalUrl = profile ? buildWebcalUrl(profile.ics_path) : "";

  return (
    <div className="flex h-full flex-col bg-[#F7F8FA]">
      <main className="scroll-area-touch flex-1 space-y-5 overflow-y-auto px-4 pb-6 pt-4">
        {oauthNotice && (
          <div
            className={`flex items-center justify-between gap-2 rounded-2xl border px-4 py-3 text-xs font-medium ${
              oauthNotice.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : oauthNotice.type === "warning"
                ? "border-amber-200 bg-amber-50 text-amber-800"
                : "border-rose-200 bg-rose-50 text-rose-700"
            }`}
          >
            <div className="flex items-center gap-2">
              {oauthNotice.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10B981]" />
              ) : (
                <AlertCircle
                  className={`h-4 w-4 shrink-0 ${
                    oauthNotice.type === "warning" ? "text-amber-500" : "text-rose-500"
                  }`}
                />
              )}
              <span>{oauthNotice.text}</span>
            </div>
            <button type="button" onClick={onDismissOauthNotice} className="opacity-70 hover:opacity-100">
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
                      : "关联后自动汇总本周代码提交与周报"}
                  </div>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  ghInt?.configured
                    ? "bg-emerald-50 text-[#10B981]"
                    : "bg-slate-100 text-[#6B7280]"
                }`}
              >
                {ghInt?.configured ? (
                  <>
                    <CheckCircle2 className="h-3 w-3" />
                    已绑定
                  </>
                ) : (
                  <>
                    去绑定
                    <ChevronRight className="h-3 w-3" />
                  </>
                )}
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
                  <div className="text-sm font-medium text-[#111827]">我的电脑与远程设备</div>
                  <div className="text-[11px] text-[#6B7280]">
                    {myDevices.length > 0
                      ? `${onlineDeviceCount} 台在线 / 共 ${myDevices.length} 台 · 支持查状态、开向日葵与文件协助`
                      : "运行桌面客户端 2 步绑定，随时查状态、开向日葵与操作文件"}
                  </div>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-0.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  onlineDeviceCount > 0
                    ? "bg-emerald-50 text-[#10B981]"
                    : "bg-blue-50 text-[#2563EB]"
                }`}
              >
                {onlineDeviceCount > 0 ? `${onlineDeviceCount} 台在线` : myDevices.length > 0 ? "管理设备" : "去绑定"}
                <ChevronRight className="h-3 w-3" />
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setNotifPermission(getInitialNotifPermission());
                setNotifHint(null);
                setShowCalendarModal(true);
                void getWebPushBindingStatus().then(async (st) => {
                  if (st === "needs_resync") {
                    const ok = await ensureWebPushSubscribed();
                    setPushStatus(ok ? "active" : "needs_resync");
                    if (ok) {
                      setNotifHint("已自动为你同步最新后台推送密钥，无需手动重新绑定。");
                    }
                  } else {
                    setPushStatus(st);
                  }
                });
              }}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-100 text-[#111827]">
                  <Calendar className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">手机系统日历与通知提醒</div>
                  <div className="text-[11px] text-[#6B7280]">
                    系统日历提前 10 分钟响铃 + 锁屏推送设置
                  </div>
                </div>
              </div>
              <span className="inline-flex items-center gap-0.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-[#6B7280]">
                设置
                <ChevronRight className="h-3 w-3" />
              </span>
            </button>

            <button
              type="button"
              onClick={handleOpenWeather}
              className="flex w-full items-center justify-between px-4 py-3.5 text-left transition hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 text-sky-600">
                  <CloudSun className="h-4.5 w-4.5" />
                </div>
                <div>
                  <div className="text-sm font-medium text-[#111827]">每日天气与定时提醒</div>
                  <div className="text-[11px] text-[#6B7280]">
                    {weatherInt?.configured && weatherInt.is_enabled
                      ? `已订阅 ${weatherSavedCity || "当前位置"} · 每天 07:00 / 12:00 / 17:00`
                      : "每天 7 / 12 / 17 点推送晴雨、风速与温度"}
                  </div>
                </div>
              </div>
              <span
                className={`inline-flex items-center gap-0.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                  weatherInt?.configured && weatherInt.is_enabled
                    ? "bg-emerald-50 text-[#10B981]"
                    : "bg-sky-50 text-sky-600"
                }`}
              >
                {weatherInt?.configured && weatherInt.is_enabled ? "已开启" : "去设置"}
                <ChevronRight className="h-3 w-3" />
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
                  <div className="text-[11px] text-[#6B7280]">一键打开对端电脑向日葵</div>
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
                <div className="text-[11px] text-[#6B7280]">进入开发者模式与人员管理（需单独验证管理员账号）</div>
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

      {/* 手机系统日历订阅与通知提醒弹窗 */}
      {showCalendarModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowCalendarModal(false)}
        >
          <div
            className="max-h-[85vh] w-full max-w-sm overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#111827]">手机日历与通知提醒</h3>
              <button type="button" onClick={() => setShowCalendarModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>

            <div className="space-y-3.5 text-xs">
              {/* 通道 1：系统日历订阅（提前 10 分钟原生闹钟提醒） */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3.5">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <Calendar className="h-4 w-4 text-[#2563EB]" />
                  <span>1. 订阅到手机系统日历（推荐）</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                  订阅后，每次对话新增或修改的日程都会自动同步到手机原生「日历」App，并提前 10 分钟原生响铃，即使关闭网页也会准时提醒。
                </p>

                <a
                  href={webcalUrl}
                  className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#2563EB] py-2.5 text-xs font-semibold text-white transition hover:bg-blue-700"
                >
                  <Calendar className="h-3.5 w-3.5" />
                  <span>iPhone / Mac 一键订阅日历</span>
                </a>

                <div className="mt-2 grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    disabled={!fullIcsUrl}
                    onClick={() => fullIcsUrl && copyText("ics_modal", fullIcsUrl)}
                    className="flex items-center justify-center gap-1 rounded-xl border border-[#E5E7EB] bg-white py-2 text-[11px] font-medium text-[#111827]"
                  >
                    {copiedKey === "ics_modal" ? (
                      <Check className="h-3.5 w-3.5 text-[#10B981]" />
                    ) : (
                      <Copy className="h-3.5 w-3.5 text-[#6B7280]" />
                    )}
                    {copiedKey === "ics_modal" ? "已复制地址" : "复制订阅地址"}
                  </button>
                  <a
                    href={fullIcsUrl}
                    download="dongshi-assistant.ics"
                    className="flex items-center justify-center gap-1 rounded-xl border border-[#E5E7EB] bg-white py-2 text-[11px] font-medium text-[#111827]"
                  >
                    <Download className="h-3.5 w-3.5 text-[#6B7280]" />
                    下载 .ics 导入
                  </a>
                </div>
                <p className="mt-2 text-[10px] leading-relaxed text-[#9CA3AF]">
                  iPhone 提醒必看：订阅后请打开「设置 → 日历 → 账户 → 已订阅的日历 → 懂事助手日程」，关闭「移除提醒」开关；若希望立刻生效不等待刷新，可直接点对话日程卡上的「加入手机日历」。安卓手机复制地址后在日历 App「添加订阅日历」粘贴即可。
                </p>
              </div>

              {/* 通道 2：PWA 系统通知 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 font-semibold text-[#111827]">
                    <BellRing className="h-4 w-4 text-[#10B981]" />
                    <span>2. 浏览器 / PWA 系统通知</span>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      notifPermission === "granted" && pushStatus === "active"
                        ? "bg-emerald-50 text-[#10B981]"
                        : notifPermission === "granted" && pushStatus === "needs_resync"
                        ? "bg-amber-50 text-amber-700"
                        : notifPermission === "denied"
                        ? "bg-rose-50 text-[#F43F5E]"
                        : "bg-slate-200/80 text-[#6B7280]"
                    }`}
                  >
                    {notifPermission === "granted"
                      ? pushStatus === "active"
                        ? "已开启·后台就绪"
                        : "已开启·待同步"
                      : notifPermission === "denied"
                      ? "已关闭"
                      : notifPermission === "unsupported"
                      ? "需添加到主屏幕"
                      : "未开启"}
                  </span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                  开启后，会前提醒与晚间未完成提示会直接以系统横幅弹出。iPhone 用户需先通过 Safari「分享 → 添加到主屏幕」后打开再开启。
                </p>

                <div className="mt-2.5 flex gap-2">
                  {notifPermission === "granted" ? (
                    <button
                      type="button"
                      onClick={handleSendTestNotif}
                      className="flex-1 rounded-xl border border-emerald-200 bg-emerald-50 py-2 text-[11px] font-semibold text-emerald-700"
                    >
                      发一条测试通知
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={handleRequestNotifPermission}
                      className="flex-1 rounded-xl bg-[#111827] py-2 text-[11px] font-semibold text-white"
                    >
                      开启系统通知权限
                    </button>
                  )}
                </div>
                {notifHint && <p className="mt-2 text-[11px] text-[#2563EB]">{notifHint}</p>}
              </div>

              {/* 通道 3：飞书强提醒兜底 */}
              <div className="flex items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white px-3.5 py-3">
                <div className="flex items-center gap-2.5">
                  <Bell className="h-4 w-4 text-amber-500" />
                  <div>
                    <div className="font-semibold text-[#111827]">3. 飞书机器人强提醒兜底</div>
                    <div className="text-[10px] text-[#6B7280]">
                      {feishuInt?.configured ? "已配置飞书推送通道" : "防手机杀后台漏提醒，推荐绑定"}
                    </div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setShowCalendarModal(false);
                    navigateTo("/setup/desktop");
                  }}
                  className="rounded-full bg-blue-50 px-3 py-1 text-[11px] font-medium text-[#2563EB]"
                >
                  {feishuInt?.configured ? "修改" : "去配置"}
                </button>
              </div>
              {/* 通道 4：语音麦克风永久免重复授权指引 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-white p-3.5">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <Mic className="h-4 w-4 text-[#2563EB]" />
                  <span>4. 语音麦克风一次授权说明</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                  在单次语音会话内，助手已自动复用麦克风不再反复弹窗；若希望跨天重开也永久免询问，请在浏览器中修改一次：
                  <br />• <strong>iPhone</strong>：在 Safari 打开本站点 → 点地址栏左侧「AA/设置」→「网站设置」→「麦克风」→ 选<strong>允许</strong>。
                  <br />• <strong>安卓</strong>：点地址栏左侧图标 →「权限」→「麦克风」→ 选<strong>允许</strong>。
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 每日天气与定时提醒弹窗 */}
      {showWeatherModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowWeatherModal(false)}
        >
          <div
            className="max-h-[85vh] w-full max-w-sm overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CloudSun className="h-5 w-5 text-sky-500" />
                <h3 className="text-base font-bold text-[#111827]">每日天气与定时提醒</h3>
              </div>
              <button type="button" onClick={() => setShowWeatherModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <p className="leading-relaxed text-[#6B7280]">
                每天 <strong>07:00、12:00、17:00</strong> 自动检查并推送：晴雨阴状况、风速与风力等级、最高/最低温及当前温度（无需付费 API 密钥）。
              </p>

              <button
                type="button"
                disabled={weatherBusy}
                onClick={handleLocateWeather}
                className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-sky-600 py-2.5 text-xs font-semibold text-white transition hover:bg-sky-700 disabled:opacity-50"
              >
                <MapPin className="h-4 w-4" />
                <span>授权定位获取当前位置</span>
              </button>

              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3">
                <label className="mb-1.5 block text-[11px] font-medium text-[#6B7280]">
                  或直接搜索城市（免定位权限）
                </label>
                <div className="flex gap-2">
                  <input
                    value={weatherCityQuery}
                    onChange={(e) => setWeatherCityQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void handleSearchWeatherCity();
                      }
                    }}
                    placeholder="例如：上海 / 杭州 / 北京"
                    className="min-w-0 flex-1 rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 text-xs outline-none focus:border-sky-500"
                  />
                  <button
                    type="button"
                    disabled={weatherBusy}
                    onClick={() => void handleSearchWeatherCity()}
                    className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-[#111827] px-3 py-2 text-xs font-medium text-white disabled:opacity-50"
                  >
                    <Search className="h-3.5 w-3.5" />
                    搜索
                  </button>
                </div>
                {weatherCandidates.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {weatherCandidates.map((item) => (
                      <button
                        key={`${item.name}-${item.latitude}-${item.longitude}`}
                        type="button"
                        onClick={() => void handlePickWeatherCity(item)}
                        className="rounded-full border border-sky-200 bg-white px-2.5 py-1 text-[11px] text-sky-700 transition hover:bg-sky-50"
                      >
                        {item.name}
                        {item.region ? ` · ${item.region.split(" · ")[0]}` : ""}
                      </button>
                    ))}
                  </div>
                )}
                {weatherLat !== null && weatherLon !== null && (
                  <div className="mt-2 text-[11px] text-[#6B7280]">
                    已选：<strong className="text-[#111827]">{weatherCityName || "当前位置"}</strong>（{weatherLat.toFixed(2)}, {weatherLon.toFixed(2)}）
                  </div>
                )}
              </div>

              {weatherPreview && (
                <div className="rounded-2xl border border-sky-100 bg-gradient-to-br from-sky-50/90 to-blue-50/60 p-3.5">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[11px] text-sky-700">{weatherPreview.city_name} · 实时预览</div>
                      <div className="mt-0.5 text-lg font-bold text-[#0F172A]">
                        {weatherPreview.icon} {weatherPreview.current_temp_c.toFixed(1)}°C
                        <span className="ml-2 text-xs font-medium text-slate-600">
                          今天{weatherPreview.daily_label}
                        </span>
                      </div>
                    </div>
                    <div className="text-right text-[11px] text-slate-600">
                      <div>最高 {weatherPreview.temp_max_c.toFixed(1)}°C</div>
                      <div>最低 {weatherPreview.temp_min_c.toFixed(1)}°C</div>
                    </div>
                  </div>
                  <div className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-700">
                    <Wind className="h-3.5 w-3.5 text-sky-600" />
                    <span>
                      风速 {weatherPreview.wind_speed_ms.toFixed(1)} m/s（{weatherPreview.wind_level}）
                    </span>
                    {weatherPreview.precipitation_prob_max > 0 && (
                      <span className="ml-auto text-sky-700">
                        降水概率 {weatherPreview.precipitation_prob_max}%
                      </span>
                    )}
                  </div>
                </div>
              )}

              <label className="flex items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white px-3.5 py-2.5">
                <span className="font-medium text-[#111827]">启用 07:00 / 12:00 / 17:00 推送</span>
                <input
                  type="checkbox"
                  checked={weatherEnabled}
                  onChange={(e) => setWeatherEnabled(e.target.checked)}
                  className="h-4 w-4 accent-[#2563EB]"
                />
              </label>

              {weatherHint && (
                <p className="rounded-xl bg-sky-50 px-3 py-2 text-[11px] text-sky-800">
                  {weatherHint}
                </p>
              )}

              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  disabled={weatherBusy}
                  onClick={() => void handleSaveWeather()}
                  className="rounded-xl bg-[#2563EB] py-2.5 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {weatherBusy ? "处理中..." : "保存并开启提醒"}
                </button>
                <button
                  type="button"
                  disabled={weatherBusy || weatherLat === null}
                  onClick={() => void handleTestWeatherPush()}
                  className="rounded-xl border border-emerald-200 bg-emerald-50 py-2.5 text-xs font-semibold text-emerald-700 disabled:opacity-50"
                >
                  发一条测试通知
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* GitHub 关联弹窗（面向普通用户的零困惑引导） */}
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
                正在加载授权状态...
              </div>
            ) : ghInt?.configured ? (
              <div className="mb-4 rounded-2xl border border-emerald-200 bg-emerald-50/80 p-3.5 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-semibold text-emerald-900">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10B981]" />
                    <span>已绑定 GitHub</span>
                  </div>
                  <span className="rounded-full bg-white px-2 py-0.5 text-[10px] font-medium text-emerald-700">
                    {ghInt.config?.auth_mode === "oauth" ? "OAuth 授权" : "访问令牌"}
                  </span>
                </div>
                <p className="mt-1.5 text-[11px] text-emerald-800">
                  {ghLogin
                    ? `当前账号：@${ghLogin}`
                    : ghInt.secret_mask
                    ? `已安全保存令牌：${ghInt.secret_mask}`
                    : "已关联默认仓库"}
                </p>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {confirmUnbindGh ? (
                    <>
                      <button
                        type="button"
                        disabled={unbindingGh}
                        onClick={() => void handleUnbindGithub()}
                        className="inline-flex items-center gap-1 rounded-xl bg-rose-600 px-3 py-1.5 text-[11px] font-semibold text-white disabled:opacity-50"
                      >
                        {unbindingGh && <Loader2 className="h-3 w-3 animate-spin" />}
                        确认解除绑定
                      </button>
                      <button
                        type="button"
                        disabled={unbindingGh}
                        onClick={() => setConfirmUnbindGh(false)}
                        className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-[11px] text-slate-600"
                      >
                        取消
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => setConfirmUnbindGh(true)}
                        className="inline-flex items-center gap-1 rounded-xl border border-rose-200 bg-white px-3 py-1.5 text-[11px] font-medium text-rose-600 hover:bg-rose-50"
                      >
                        <Unlink className="h-3.5 w-3.5" />
                        解除绑定
                      </button>
                      {ghOAuthInfo?.oauth_configured && ghOAuthInfo.authorize_url && (
                        <a
                          href={ghOAuthInfo.authorize_url}
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 underline-offset-2 hover:underline"
                        >
                          重新授权 / 切换账号
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </>
                  )}
                </div>
              </div>
            ) : ghOAuthInfo?.oauth_configured && ghOAuthInfo.authorize_url ? (
              <div className="mb-4 rounded-2xl border border-slate-200 bg-[#F7F8FA] p-3.5">
                <p className="text-xs leading-relaxed text-[#374151]">
                  点击下方按钮将前往 GitHub 官方页面完成授权，授权成功后会自动返回本页面并显示「已绑定」。
                </p>
                <a
                  href={ghOAuthInfo.authorize_url}
                  className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-[#111827] py-2.5 text-xs font-semibold text-white transition hover:bg-slate-800"
                >
                  <Github className="h-4 w-4" />
                  <span>前往 GitHub 一键授权</span>
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </div>
            ) : (
              <div className="mb-4 rounded-2xl border border-blue-100 bg-blue-50/70 p-3.5 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-[#111827]">
                  <KeyRound className="h-4 w-4 text-[#2563EB]" />
                  <span>两步快速关联你的 GitHub</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#374151]">
                  1. 点击下方按钮前往 GitHub（权限已为你自动勾好），拉到页面底部点绿色「Generate token」并复制；
                  <br />
                  2. 把复制的令牌粘贴到下方输入框即可完成绑定。
                </p>
                <a
                  href={GITHUB_PAT_CREATE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2.5 flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#111827] py-2 text-xs font-semibold text-white transition hover:bg-slate-800"
                >
                  <Github className="h-3.5 w-3.5" />
                  <span>去 GitHub 生成只读令牌</span>
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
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

              {ghOAuthInfo?.oauth_configured ? (
                <div>
                  <button
                    type="button"
                    onClick={() => setShowManualGhToken((v) => !v)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#2563EB]"
                  >
                    <span>备用方式：手动粘贴个人访问令牌</span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 transition-transform ${
                        showManualGhToken ? "rotate-180" : ""
                      }`}
                    />
                  </button>
                  {showManualGhToken && (
                    <input
                      type="password"
                      value={ghToken}
                      onChange={(e) => setGhToken(e.target.value)}
                      placeholder={ghInt?.has_secret ? "留空保持当前授权不变" : "粘贴 ghp_..."}
                      className="mt-2 w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                    />
                  )}
                </div>
              ) : (
                <div>
                  <label className="mb-1 block text-[#6B7280]">
                    个人访问令牌 {ghInt?.secret_mask ? `（已保存：${ghInt.secret_mask}）` : ""}
                  </label>
                  <input
                    type="password"
                    value={ghToken}
                    onChange={(e) => setGhToken(e.target.value)}
                    placeholder={ghInt?.has_secret ? "留空保持当前令牌不变" : "粘贴刚生成的 ghp_..."}
                    className="w-full rounded-xl border border-[#E5E7EB] bg-[#F7F8FA] px-3 py-2 text-sm outline-none focus:border-[#2563EB]"
                  />
                </div>
              )}

              {isAdmin && !ghOAuthInfo?.oauth_configured && ghOAuthInfo?.callback_url && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 text-[11px] text-amber-900">
                  <button
                    type="button"
                    onClick={() => setShowAdminOAuthGuide((v) => !v)}
                    className="flex w-full items-center justify-between font-semibold"
                  >
                    <span>管理员提示：开启全站一键 OAuth 登录</span>
                    <ChevronDown
                      className={`h-3.5 w-3.5 transition-transform ${
                        showAdminOAuthGuide ? "rotate-180" : ""
                      }`}
                    />
                  </button>
                  {showAdminOAuthGuide && (
                    <div className="mt-2 space-y-1.5 text-[10px] leading-relaxed">
                      <p>
                        在 GitHub OAuth Apps 中将回调地址设为下方链接，并把 Client ID / Secret 写入后端服务器 `.env` 后重启后端即可：
                      </p>
                      <button
                        type="button"
                        onClick={() => copyText("gh_cb", ghOAuthInfo.callback_url)}
                        className="flex w-full items-center justify-between gap-2 rounded-lg bg-white px-2 py-1.5 font-mono text-[10px] text-slate-700"
                      >
                        <span className="truncate">{ghOAuthInfo.callback_url}</span>
                        {copiedKey === "gh_cb" ? (
                          <Check className="h-3.5 w-3.5 shrink-0 text-[#10B981]" />
                        ) : (
                          <Copy className="h-3.5 w-3.5 shrink-0 text-[#6B7280]" />
                        )}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>

            {ghHint && (
              <p className="mt-3 rounded-xl bg-rose-50 px-3 py-2 text-[11px] text-rose-700">
                {ghHint}
              </p>
            )}

            <button
              type="button"
              disabled={saving}
              onClick={handleSaveGithub}
              className="mt-4 w-full rounded-xl bg-[#2563EB] py-2.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {saving ? "保存中..." : ghInt?.configured ? "保存仓库设置" : "保存绑定"}
            </button>
          </div>
        </div>
      )}

      {/* 我的电脑与远程设备管理弹窗 */}
      <MyDevicesModal
        open={showPairModal}
        onClose={() => setShowPairModal(false)}
        onChanged={() => void refreshDevices()}
      />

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
              {/* 通道 4：语音麦克风永久免重复授权指引 */}
              <div className="rounded-2xl border border-[#E5E7EB] bg-white p-3.5">
                <div className="flex items-center gap-2 font-semibold text-[#111827]">
                  <Mic className="h-4 w-4 text-[#2563EB]" />
                  <span>4. 语音麦克风一次授权说明</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                  在单次语音会话内，助手已自动复用麦克风不再反复弹窗；若希望跨天重开也永久免询问，请在浏览器中修改一次：
                  <br />• <strong>iPhone</strong>：在 Safari 打开本站点 → 点地址栏左侧「AA/设置」→「网站设置」→「麦克风」→ 选<strong>允许</strong>。
                  <br />• <strong>安卓</strong>：点地址栏左侧图标 →「权限」→「麦克风」→ 选<strong>允许</strong>。
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 每日天气与定时提醒弹窗 */}
      {showWeatherModal && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-slate-900/35 p-4"
          onClick={() => setShowWeatherModal(false)}
        >
          <div
            className="max-h-[85vh] w-full max-w-sm overflow-y-auto rounded-3xl bg-white p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CloudSun className="h-5 w-5 text-sky-500" />
                <h3 className="text-base font-bold text-[#111827]">每日天气与定时提醒</h3>
              </div>
              <button type="button" onClick={() => setShowWeatherModal(false)}>
                <X className="h-4 w-4 text-[#6B7280]" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <p className="leading-relaxed text-[#6B7280]">
                每天 <strong>07:00、12:00、17:00</strong> 自动检查并推送：晴雨阴状况、风速与风力等级、最高/最低温及当前温度（无需付费 API 密钥）。
              </p>

              <button
                type="button"
                disabled={weatherBusy}
                onClick={handleLocateWeather}
                className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-sky-600 py-2.5 text-xs font-semibold text-white transition hover:bg-sky-700 disabled:opacity-50"
              >
                <MapPin className="h-4 w-4" />
                <span>授权定位获取当前位置</span>
              </button>

              <div className="rounded-2xl border border-[#E5E7EB] bg-[#F7F8FA] p-3">
                <label className="mb-1.5 block text-[11px] font-medium text-[#6B7280]">
                  或直接搜索城市（免定位权限）
                </label>
                <div className="flex gap-2">
                  <input
                    value={weatherCityQuery}
                    onChange={(e) => setWeatherCityQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        void handleSearchWeatherCity();
                      }
                    }}
                    placeholder="例如：上海 / 杭州 / 北京"
                    className="min-w-0 flex-1 rounded-xl border border-[#E5E7EB] bg-white px-3 py-2 text-xs outline-none focus:border-sky-500"
                  />
                  <button
                    type="button"
                    disabled={weatherBusy}
                    onClick={() => void handleSearchWeatherCity()}
                    className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-[#111827] px-3 py-2 text-xs font-medium text-white disabled:opacity-50"
                  >
                    <Search className="h-3.5 w-3.5" />
                    搜索
                  </button>
                </div>
                {weatherCandidates.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {weatherCandidates.map((item) => (
                      <button
                        key={`${item.name}-${item.latitude}-${item.longitude}`}
                        type="button"
                        onClick={() => void handlePickWeatherCity(item)}
                        className="rounded-full border border-sky-200 bg-white px-2.5 py-1 text-[11px] text-sky-700 transition hover:bg-sky-50"
                      >
                        {item.name}
                        {item.region ? ` · ${item.region.split(" · ")[0]}` : ""}
                      </button>
                    ))}
                  </div>
                )}
                {weatherLat !== null && weatherLon !== null && (
                  <div className="mt-2 text-[11px] text-[#6B7280]">
                    已选：<strong className="text-[#111827]">{weatherCityName || "当前位置"}</strong>（{weatherLat.toFixed(2)}, {weatherLon.toFixed(2)}）
                  </div>
                )}
              </div>

              {weatherPreview && (
                <div className="rounded-2xl border border-sky-100 bg-gradient-to-br from-sky-50/90 to-blue-50/60 p-3.5">
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="text-[11px] text-sky-700">{weatherPreview.city_name} · 实时预览</div>
                      <div className="mt-0.5 text-lg font-bold text-[#0F172A]">
                        {weatherPreview.icon} {weatherPreview.current_temp_c.toFixed(1)}°C
                        <span className="ml-2 text-xs font-medium text-slate-600">
                          今天{weatherPreview.daily_label}
                        </span>
                      </div>
                    </div>
                    <div className="text-right text-[11px] text-slate-600">
                      <div>最高 {weatherPreview.temp_max_c.toFixed(1)}°C</div>
                      <div>最低 {weatherPreview.temp_min_c.toFixed(1)}°C</div>
                    </div>
                  </div>
                  <div className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-700">
                    <Wind className="h-3.5 w-3.5 text-sky-600" />
                    <span>
                      风速 {weatherPreview.wind_speed_ms.toFixed(1)} m/s（{weatherPreview.wind_level}）
                    </span>
                    {weatherPreview.precipitation_prob_max > 0 && (
                      <span className="ml-auto text-sky-700">
                        降水概率 {weatherPreview.precipitation_prob_max}%
                      </span>
                    )}
                  </div>
                </div>
              )}

              <label className="flex items-center justify-between rounded-2xl border border-[#E5E7EB] bg-white px-3.5 py-2.5">
                <span className="font-medium text-[#111827]">启用 07:00 / 12:00 / 17:00 推送</span>
                <input
                  type="checkbox"
                  checked={weatherEnabled}
                  onChange={(e) => setWeatherEnabled(e.target.checked)}
                  className="h-4 w-4 accent-[#2563EB]"
                />
              </label>

              {weatherHint && (
                <p className="rounded-xl bg-sky-50 px-3 py-2 text-[11px] text-sky-800">
                  {weatherHint}
                </p>
              )}

              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  disabled={weatherBusy}
                  onClick={() => void handleSaveWeather()}
                  className="rounded-xl bg-[#2563EB] py-2.5 text-xs font-semibold text-white disabled:opacity-50"
                >
                  {weatherBusy ? "处理中..." : "保存并开启提醒"}
                </button>
                <button
                  type="button"
                  disabled={weatherBusy || weatherLat === null}
                  onClick={() => void handleTestWeatherPush()}
                  className="rounded-xl border border-emerald-200 bg-emerald-50 py-2.5 text-xs font-semibold text-emerald-700 disabled:opacity-50"
                >
                  发一条测试通知
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}