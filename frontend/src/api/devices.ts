import { apiFetch } from "./client";
import { apiUrl } from "./config";
import { formatFriendlyHttpError } from "./chat";

const DOWNLOADED_VERSION_KEY = "chief_desktop_agent_downloaded_version";

export interface UserDeviceItem {
  id: string;
  device_name: string;
  hostname: string;
  os_info: string;
  is_online: boolean;
  capabilities: string[];
  allowed_dirs: string[];
  agent_version?: string | null;
  last_seen_at: string | null;
  created_at: string;
}

export interface DesktopAgentReleaseInfo {
  available: boolean;
  version: string;
  tag: string;
  filename: string;
  size_bytes: number;
  sha256: string;
  published_at: string | null;
  notes: string;
  source: string;
  download_path: string;
}

export interface DeviceUpdateResult {
  device_id: string;
  device_name: string;
  target_version: string;
  ok: boolean;
  restarting: boolean;
  message: string;
  error?: string | null;
}

export interface DevicePairInfo {
  code: string;
  device_name: string;
  hostname: string;
  os_info: string;
  status: string;
  expires_at: string;
}

export interface DevicePairApproveResult {
  device_id: string;
  device_name: string;
  owner_username: string;
  status: string;
}

export interface DeviceRpcResult {
  device_id: string;
  device_name: string;
  tool: string;
  ok: boolean;
  data: Record<string, unknown>;
  error?: string | null;
  duration_ms: number;
}

async function readDeviceError(res: Response, fallback: string): Promise<string> {
  const text = await res.text().catch(() => "");
  return formatFriendlyHttpError(res.status, text, fallback);
}

export async function fetchMyDevices(): Promise<UserDeviceItem[]> {
  const res = await apiFetch("/api/devices");
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "获取设备列表失败"));
  }
  const data = (await res.json()) as { devices?: UserDeviceItem[] };
  return Array.isArray(data.devices) ? data.devices : [];
}

export async function fetchDevicePairInfo(code: string): Promise<DevicePairInfo> {
  const normalized = code.trim().toUpperCase();
  const res = await apiFetch(`/api/devices/pair/${encodeURIComponent(normalized)}`);
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "未找到该配对码，请检查电脑端提示"));
  }
  return (await res.json()) as DevicePairInfo;
}

export async function approveDevicePair(
  code: string,
  deviceName?: string
): Promise<DevicePairApproveResult> {
  const res = await apiFetch("/api/devices/pair/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      code: code.trim().toUpperCase(),
      device_name: deviceName?.trim() || null,
    }),
  });
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "确认绑定失败，请确认配对码未过期"));
  }
  return (await res.json()) as DevicePairApproveResult;
}

export async function renameMyDevice(
  deviceId: string,
  deviceName: string
): Promise<UserDeviceItem> {
  const res = await apiFetch(`/api/devices/${encodeURIComponent(deviceId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device_name: deviceName.trim() }),
  });
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "修改设备名称失败"));
  }
  return (await res.json()) as UserDeviceItem;
}

export async function revokeMyDevice(deviceId: string): Promise<void> {
  const res = await apiFetch(`/api/devices/${encodeURIComponent(deviceId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "解绑设备失败"));
  }
}

export async function callDeviceRpc(
  deviceId: string,
  tool: string,
  args: Record<string, unknown> = {},
  timeoutSeconds = 20
): Promise<DeviceRpcResult> {
  const res = await apiFetch(`/api/devices/${encodeURIComponent(deviceId)}/rpc`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      tool,
      args,
      timeout_seconds: timeoutSeconds,
    }),
  });
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "向电脑发送指令失败"));
  }
  return (await res.json()) as DeviceRpcResult;
}

export function parseSemver(raw?: string | null): [number, number, number] {
  const cleaned = (raw ?? "").trim().replace(/^desktop-/i, "").replace(/^v/i, "");
  const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(cleaned);
  if (!m) return [0, 0, 0];
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

export function isNewerVersion(latest?: string | null, current?: string | null): boolean {
  const [l1, l2, l3] = parseSemver(latest);
  const [c1, c2, c3] = parseSemver(current);
  if (l1 === 0 && l2 === 0 && l3 === 0) return false;
  if (l1 !== c1) return l1 > c1;
  if (l2 !== c2) return l2 > c2;
  return l3 > c3;
}

export function getRecordedDownloadedVersion(): string | null {
  try {
    return localStorage.getItem(DOWNLOADED_VERSION_KEY);
  } catch {
    return null;
  }
}

export function recordDownloadedVersion(version?: string | null): void {
  const cleaned = (version ?? "").trim();
  if (!cleaned) return;
  try {
    localStorage.setItem(DOWNLOADED_VERSION_KEY, cleaned);
  } catch {
    // ignore storage quota errors
  }
}

export async function fetchLatestDesktopRelease(
  refresh = false
): Promise<DesktopAgentReleaseInfo> {
  const qs = refresh ? "?refresh=true" : "";
  const res = await apiFetch(`/api/devices/agent/latest${qs}`);
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "检测桌面端版本失败"));
  }
  return (await res.json()) as DesktopAgentReleaseInfo;
}

export async function triggerDeviceSelfUpdate(deviceId: string): Promise<DeviceUpdateResult> {
  const res = await apiFetch(`/api/devices/${encodeURIComponent(deviceId)}/update`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await readDeviceError(res, "推送电脑端自动更新失败"));
  }
  return (await res.json()) as DeviceUpdateResult;
}

export function triggerSilentExeDownload(release?: DesktopAgentReleaseInfo | null): void {
  const path = release?.download_path || "/api/devices/agent/download";
  const url = apiUrl(path);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = release?.filename || "chief-agent.exe";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  if (release?.version) {
    recordDownloadedVersion(release.version);
  }
}