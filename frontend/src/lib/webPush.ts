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

function sameByteArray(a: ArrayBuffer | null | undefined, b: Uint8Array): boolean {
  if (!a || a.byteLength !== b.byteLength) return false;
  const viewA = new Uint8Array(a);
  for (let i = 0; i < viewA.length; i += 1) {
    if (viewA[i] !== b[i]) return false;
  }
  return true;
}

export function isPushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

let inFlightSubscribe: Promise<boolean> | null = null;

async function fetchServerVapidKey(): Promise<Uint8Array | null> {
  const keyResp = await apiFetch("/api/notifications/vapid-public-key");
  if (!keyResp.ok) return null;
  const keyData = (await keyResp.json()) as { public_key?: string };
  const publicKey = String(keyData.public_key || "").trim();
  if (!publicKey) return null;
  return urlBase64ToUint8Array(publicKey);
}

async function doEnsureWebPushSubscribed(): Promise<boolean> {
  if (!isPushSupported()) return false;
  if (Notification.permission !== "granted") return false;

  try {
    const serverKey = await fetchServerVapidKey();
    if (!serverKey) return false;

    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();

    // 自动检测服务端 VAPID 公钥是否变化：若不一致则静默重签并重绑，杜绝更新后手动重绑与 400 VapidPkHashMismatch
    if (subscription && !sameByteArray(subscription.options.applicationServerKey, serverKey)) {
      try {
        await subscription.unsubscribe();
      } catch (err) {
        console.warn("Failed to unsubscribe stale Web Push subscription:", err);
      }
      subscription = null;
    }

    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: serverKey,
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

export async function ensureWebPushSubscribed(): Promise<boolean> {
  if (!inFlightSubscribe) {
    inFlightSubscribe = doEnsureWebPushSubscribed().finally(() => {
      inFlightSubscribe = null;
    });
  }
  return inFlightSubscribe;
}

export type WebPushBindingStatus =
  | "active"
  | "needs_resync"
  | "unsubscribed"
  | "denied"
  | "unsupported";

export async function getWebPushBindingStatus(): Promise<WebPushBindingStatus> {
  if (!isPushSupported()) return "unsupported";
  if (Notification.permission === "denied") return "denied";
  if (Notification.permission !== "granted") return "unsubscribed";

  try {
    const serverKey = await fetchServerVapidKey();
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription();
    if (!subscription) return "needs_resync";
    if (serverKey && !sameByteArray(subscription.options.applicationServerKey, serverKey)) {
      return "needs_resync";
    }
    return "active";
  } catch {
    return "needs_resync";
  }
}

export async function sendServerPushTest(): Promise<number> {
  const resp = await apiFetch("/api/notifications/push-test", { method: "POST" });
  if (!resp.ok) return 0;
  const data = (await resp.json()) as { sent_count?: number };
  return Number(data.sent_count || 0);
}
