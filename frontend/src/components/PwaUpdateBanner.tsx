import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw, Sparkles, X } from "lucide-react";
import { useRegisterSW } from "virtual:pwa-register/react";

const LOCAL_BUILD_ID = typeof __APP_BUILD_ID__ === "string" ? __APP_BUILD_ID__ : "dev";

export function PwaUpdateBanner() {
  const [versionMismatch, setVersionMismatch] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const [updating, setUpdating] = useState(false);
  const swRegRef = useRef<ServiceWorkerRegistration | null>(null);

  const {
    needRefresh: [needRefresh],
    updateServiceWorker,
  } = useRegisterSW({
    onRegisteredSW(_swUrl, registration) {
      swRegRef.current = registration ?? null;
      if (registration) {
        void registration.update().catch(() => {});
      }
    },
  });

  const checkLatestBuild = useCallback(async () => {
    try {
      void swRegRef.current?.update().catch(() => {});
      if (LOCAL_BUILD_ID === "dev" || import.meta.env.DEV) return;
      const resp = await fetch(`/version.json?_t=${Date.now()}`, {
        cache: "no-store",
      });
      if (!resp.ok) return;
      const data = (await resp.json()) as { build_id?: string };
      if (data.build_id && data.build_id !== LOCAL_BUILD_ID) {
        setVersionMismatch(true);
      }
    } catch {
      // 忽略离线或网络抖动
    }
  }, []);

  useEffect(() => {
    void checkLatestBuild();
    const onVisible = () => {
      if (document.visibilityState === "visible") {
        void checkLatestBuild();
      }
    };
    document.addEventListener("visibilitychange", onVisible);
    const timer = window.setInterval(() => void checkLatestBuild(), 5 * 60 * 1000);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.clearInterval(timer);
    };
  }, [checkLatestBuild]);

  const hasUpdate = (needRefresh || versionMismatch) && !dismissed;
  if (!hasUpdate) return null;

  const handleRefreshUpdate = async () => {
    setUpdating(true);
    try {
      if (needRefresh) {
        await updateServiceWorker(true);
      }
      if ("caches" in window) {
        const keys = await window.caches.keys();
        await Promise.all(keys.map((k) => window.caches.delete(k)));
      }
    } catch {
      // 即使 SW 激活失败也执行强刷兜底
    }
    const url = new URL(window.location.href);
    url.searchParams.set("_v", String(Date.now()));
    window.location.replace(url.toString());
  };

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-[calc(3.35rem+max(0.35rem,env(safe-area-inset-bottom,0px)-1.35rem))] z-50 flex justify-center px-3">
      <div className="animate-chat-in pointer-events-auto flex w-full max-w-[436px] items-center gap-3 rounded-2xl border border-blue-200/80 bg-[#0F172A]/95 px-3.5 py-3 text-white shadow-[0_14px_38px_rgba(15,23,42,0.32)] backdrop-blur-xl">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#2563EB] to-[#06B6D4] text-white shadow-sm">
          <Sparkles className="h-4.5 w-4.5" />
        </div>

        <div className="min-w-0 flex-1">
          <div className="text-xs font-semibold text-white">检测到新版本存在</div>
          <div className="mt-0.5 truncate text-[11px] text-slate-300">
            懂事助手已更新，点击刷新即可使用最新功能
          </div>
        </div>

        <button
          type="button"
          disabled={updating}
          onClick={() => void handleRefreshUpdate()}
          className="inline-flex shrink-0 items-center gap-1 rounded-xl bg-gradient-to-r from-[#2563EB] to-[#06B6D4] px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:brightness-110 active:scale-95 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${updating ? "animate-spin" : ""}`} />
          <span>{updating ? "更新中" : "更新"}</span>
        </button>

        {!updating && (
          <button
            type="button"
            onClick={() => setDismissed(true)}
            className="shrink-0 rounded-full p-1 text-slate-400 transition hover:bg-white/10 hover:text-white"
            title="稍后提醒"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );
}
