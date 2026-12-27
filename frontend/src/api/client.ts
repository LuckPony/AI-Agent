import { useAppStore } from "../store/useAppStore";
import { apiUrl } from "./config";

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = useAppStore.getState().token;
  const headers = new Headers(init.headers);

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(apiUrl(input), { ...init, headers });

  if (response.status === 401) {
    useAppStore.getState().clearAuth();
    throw new Error("登录状态已失效，请重新登录。");
  }

  return response;
}