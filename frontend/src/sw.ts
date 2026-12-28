/// <reference lib="webworker" />
import { clientsClaim } from "workbox-core";
import { cleanupOutdatedCaches, precacheAndRoute } from "workbox-precaching";
import { NavigationRoute, registerRoute } from "workbox-routing";
import { createHandlerBoundToURL } from "workbox-precaching";

declare let self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: Array<{ url: string; revision: string | null }>;
};

clientsClaim();
cleanupOutdatedCaches();
precacheAndRoute(self.__WB_MANIFEST);

// SPA 导航回退（排除 API 与版本清单）
try {
  const navHandler = createHandlerBoundToURL("/index.html");
  registerRoute(
    new NavigationRoute(navHandler, {
      denylist: [/^\/api\//, /^\/version\.json$/, /^\/chief-of-staff-media\//],
    })
  );
} catch {
  // 开发环境或无 index.html precache 时忽略
}

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    void self.skipWaiting();
  }
});

self.addEventListener("push", (event) => {
  if (!event.data) return;
  let data: {
    title?: string;
    body?: string;
    tag?: string;
    url?: string;
  } = {};
  try {
    data = event.data.json() as typeof data;
  } catch {
    data = { title: "懂事助手提醒", body: event.data.text() };
  }

  const title = data.title || "懂事助手提醒";
  const body = data.body || "你有一条新的日程提醒";
  const url = data.url || "/";
  const options: NotificationOptions & { renotify?: boolean } = {
    body,
    icon: "/icon-192.png",
    badge: "/icon-192.png",
    tag: data.tag || "dongshi-push",
    renotify: true,
    data: { url },
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = String((event.notification.data as { url?: string } | undefined)?.url || "/");
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ("focus" in client) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
