const rawApiBase = String(import.meta.env.VITE_API_BASE_URL ?? "").trim();

/** 后端 API 根地址（为空表示走当前站点的同源 /api 反代；非空表示直连独立后端子域名） */
export const API_BASE_URL = rawApiBase.replace(/\/+$/, "");

/** 将 /api/... 相对路径拼接为实际请求地址 */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return API_BASE_URL ? `${API_BASE_URL}${normalized}` : normalized;
}

/** 构造可供外部应用（如手机系统日历、下载链接）访问的完整公网 HTTPS/HTTP 地址 */
export function buildPublicApiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (API_BASE_URL) {
    return `${API_BASE_URL}${normalized}`;
  }
  return `${window.location.origin}${normalized}`;
}

/** 将 .ics 订阅地址转换为 webcal:// 协议（iPhone Safari / macOS 点击直接弹系统日历订阅框） */
export function buildWebcalUrl(icsPath: string): string {
  const fullHttpUrl = buildPublicApiUrl(icsPath);
  return fullHttpUrl.replace(/^https?:\/\//i, "webcal://");
}

/** 从 profile.ics_path 中提取用户的专属日历 token */
export function extractIcsToken(icsPath: string | null | undefined): string {
  if (!icsPath) return "";
  try {
    const u = new URL(icsPath, window.location.origin);
    return u.searchParams.get("token") || "";
  } catch {
    return "";
  }
}

/** 构造单条日程的即时导入 .ics 链接（点击即写入手机系统日历并激活 10 分钟原生闹钟） */
export function buildSingleEventIcsUrl(eventId: string, token: string): string {
  return buildPublicApiUrl(`/api/calendar/event/${encodeURIComponent(eventId)}.ics?token=${encodeURIComponent(token)}`);
}