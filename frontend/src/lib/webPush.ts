import { apiFetch } from "../api/client";

function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const outputArray = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export function isPushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

export async function ensureWebPushSubscribed(): Promise<boolean> {
  if (!isPushSupported()) return false;
  if (Notification.permission !== "granted") return false;

  try {
    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();

    if (!subscription) {
      const keyResp = await apiFetch("/api/notifications/vapid-public-key");
      if (!keyResp.ok) return false;
      const keyData = (await keyResp.json()) as { public_key?: string };
      const publicKey = String(keyData.public_key || "").trim();
      if (!publicKey) return false;

      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(publicKey),
      });
    }

    const json = subscription.toJSON();
    const endpoint = json.endpoint;
    const p256dh = json.keys?.p256dh;
    const auth = json.keys?.auth;
    if (!endpoint || !p256dh || !auth) return false;

    const saveResp = await apiFetch("/api/notifications/push-subscribe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        endpoint,
        p256dh,
        auth,
        user_agent: navigator.userAgent.slice(0, 280),
      }),
    });
    return saveResp.ok;
  } catch (err) {
    console.warn("Web Push subscription failed:", err);
    return false;
  }
}

export async function sendServerPushTest(): Promise<number> {
  const resp = await apiFetch("/api/notifications/push-test", { method: "POST" });
  if (!resp.ok) return 0;
  const data = (await resp.json()) as { sent_count?: number };
  return Number(data.sent_count || 0);
}
