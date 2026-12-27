import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Compass,
  Download,
  ExternalLink,
  MoreVertical,
  PlusSquare,
  Share,
  Smartphone,
  Sparkles,
  X,
} from "lucide-react";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

interface PwaInstallGuideModalProps {
  open: boolean;
  onClose: () => void;
}

type PlatformTab = "ios" | "android";

function detectDefaultPlatform(): PlatformTab {
  if (typeof navigator === "undefined") return "ios";
  const ua = navigator.userAgent.toLowerCase();
  if (/android/.test(ua)) return "android";
  return "ios";
}

function isStandalonePwa(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator as Navigator & { standalone?: boolean };
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    Boolean(nav.standalone)
  );
}

function isInAppBrowser(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent.toLowerCase();
  return /micromessenger|qq\/|weibo|dingtalk|lark/.test(ua);
}

export function PwaInstallGuideModal({ open, onClose }: PwaInstallGuideModalProps) {
  const [tab, setTab] = useState<PlatformTab>(detectDefaultPlatform);
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [installing, setInstalling] = useState(false);
  const [installedHint, setInstalledHint] = useState<string | null>(null);

  useEffect(() => {
    const handlePrompt = (e: Event) => {
      e.preventDefault();
      setDeferredPrompt(e as BeforeInstallPromptEvent);
    };
    window.addEventListener("beforeinstallprompt", handlePrompt);
    return () => window.removeEventListener("beforeinstallprompt", handlePrompt);
  }, []);

  useEffect(() => {
    if (open) {
      setTab(detectDefaultPlatform());
      setInstalledHint(null);
    }
  }, [open]);

  if (!open) return null;

  const alreadyInstalled = isStandalonePwa();
  const inAppBrowser = isInAppBrowser();

  const handleNativeInstall = async () => {
    if (!deferredPrompt) return;
    setInstalling(true);
    try {
      await deferredPrompt.prompt();
      const choice = await deferredPrompt.userChoice;
      if (choice.outcome === "accepted") {
        setInstalledHint("已添加到手机桌面！回到主屏幕即可像独立 App 一样打开。");
        setDeferredPrompt(null);
      }
    } finally {
      setInstalling(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex items-end justify-center bg-slate-900/40 backdrop-blur-[2px] sm:items-center sm:p-4"
      onClick={onClose}
    >
      <div
        className="animate-chat-in flex max-h-[86vh] w-full max-w-md flex-col rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 头部标题 */}
        <div className="mb-3.5 flex items-start justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-[#2563EB] to-[#4F46E5] text-white shadow-sm shadow-blue-500/20">
              <Smartphone className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-[#0F172A]">添加到手机桌面指南</h3>
              <p className="mt-0.5 text-[11px] text-[#64748B]">
                装到主屏幕后可全屏打开，像原生 App 一样顺手
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full p-1.5 text-[#64748B] transition hover:bg-slate-100 hover:text-[#0F172A]"
            title="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 已安装提示 */}
        {alreadyInstalled && (
          <div className="mb-3 flex items-center gap-2 rounded-2xl border border-emerald-200 bg-emerald-50/80 px-3.5 py-2.5 text-xs font-medium text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10B981]" />
            <span>你现在已经是以 App 模式打开啦，直接使用即可！</span>
          </div>
        )}

        {/* 微信/QQ 内置浏览器提醒 */}
        {inAppBrowser && !alreadyInstalled && (
          <div className="mb-3 flex items-start gap-2 rounded-2xl border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-[11px] leading-relaxed text-amber-900">
            <ExternalLink className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <span>
              检测到你当前在微信 / QQ 等应用内打开。请先点击右上角 <strong>「···」</strong>，选择
              <strong>「在浏览器中打开」</strong>（iPhone 选 Safari），再按下面步骤操作哦。
            </span>
          </div>
        )}

        {/* 平台切换标签 */}
        <div className="mb-3.5 grid grid-cols-2 rounded-2xl bg-slate-100/90 p-1 text-xs font-semibold">
          <button
            type="button"
            onClick={() => setTab("ios")}
            className={`rounded-xl py-2 transition ${
              tab === "ios"
                ? "bg-white text-[#0F172A] shadow-sm"
                : "text-[#64748B] hover:text-[#0F172A]"
            }`}
          >
            iPhone / iPad（iOS）
          </button>
          <button
            type="button"
            onClick={() => setTab("android")}
            className={`rounded-xl py-2 transition ${
              tab === "android"
                ? "bg-white text-[#0F172A] shadow-sm"
                : "text-[#64748B] hover:text-[#0F172A]"
            }`}
          >
            安卓手机（Android）
          </button>
        </div>

        {/* 步骤详情 */}
        <div className="flex-1 space-y-2.5 overflow-y-auto pr-0.5 text-xs">
          {tab === "ios" ? (
            <>
              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-[#2563EB]">
                  <Compass className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 1 步：用 Safari 打开本页面</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    苹果系统仅支持在自带的 <strong>Safari 浏览器</strong>中添加到主屏幕（Chrome 或微信内看不到该选项）。
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-[#2563EB]">
                  <Share className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 2 步：点击底部的「分享」图标</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    就是底部工具栏正中间那个<strong>方框加向上箭头</strong>的按钮。
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-[#2563EB]">
                  <PlusSquare className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 3 步：选择「添加到主屏幕」</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    在弹出的菜单中往下滑，找到<strong>「添加到主屏幕」</strong>，再点右上角<strong>「添加」</strong>即可。
                  </p>
                </div>
              </div>

              <div className="rounded-2xl border border-blue-100 bg-blue-50/70 p-3 text-[11px] leading-relaxed text-blue-900">
                <span className="font-semibold">小贴士：</span>
                添加到主屏幕后，从桌面图标打开即可享受无地址栏全屏体验，还可以前往底栏「我的 → 手机系统日历与通知提醒」开启系统通知。
              </div>
            </>
          ) : (
            <>
              {deferredPrompt && (
                <button
                  type="button"
                  disabled={installing}
                  onClick={() => void handleNativeInstall()}
                  className="flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-[#2563EB] to-[#4F46E5] py-3 text-xs font-semibold text-white shadow-sm transition hover:brightness-110 disabled:opacity-55"
                >
                  <Download className="h-4 w-4" />
                  <span>{installing ? "正在唤起安装..." : "一键安装到手机桌面"}</span>
                </button>
              )}

              {installedHint && (
                <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-[11px] text-emerald-800">
                  {installedHint}
                </div>
              )}

              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-[#10B981]">
                  <Compass className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 1 步：用浏览器打开本页面</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    推荐使用 <strong>Chrome</strong> 或 <strong>Edge</strong>，华为、小米、OPPO、vivo 自带浏览器也同样支持。
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-[#10B981]">
                  <MoreVertical className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 2 步：打开浏览器菜单</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    点击浏览器右上角或底部的 <strong>「⋮」 / 「≡」菜单图标</strong>。
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3 rounded-2xl border border-slate-200/80 bg-[#F8FAFC] p-3.5">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-[#10B981]">
                  <PlusSquare className="h-4 w-4" />
                </div>
                <div>
                  <div className="font-semibold text-[#0F172A]">第 3 步：点击「安装应用」或「添加到主屏幕」</div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#64748B]">
                    不同浏览器文案略有区别（常见为<strong>「安装应用」</strong> / <strong>「添加到主屏幕」</strong> / <strong>「添加快捷方式」</strong>），确认即可在桌面看到图标。
                  </p>
                </div>
              </div>

              <div className="rounded-2xl border border-emerald-100 bg-emerald-50/70 p-3 text-[11px] leading-relaxed text-emerald-900">
                <span className="font-semibold">小贴士：</span>
                国产安卓手机如发现添加按钮无效，可在手机「设置 → 应用管理 → 浏览器权限」中允许该浏览器<strong>「创建桌面快捷方式」</strong>。
              </div>
            </>
          )}
        </div>

        {/* 底部确认按钮 */}
        <button
          type="button"
          onClick={onClose}
          className="mt-4 flex w-full items-center justify-center gap-1.5 rounded-2xl bg-[#0F172A] py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 active:scale-[0.99]"
        >
          <Sparkles className="h-4 w-4 text-blue-300" />
          <span>我知道了</span>
        </button>
      </div>
    </div>
  );
}
