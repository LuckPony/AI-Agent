import { apiFetch } from "./client";
import { formatFriendlyHttpError } from "./chat";

export interface UserDeviceItem {
  id: string;
  device_name: string;
  hostname: string;
  os_info: string;
  is_online: boolean;
  capabilities: string[];
  allowed_dirs: string[];
  last_seen_at: string | null;
  created_at: string;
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