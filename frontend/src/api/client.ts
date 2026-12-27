import type { QueryClient } from "@tanstack/react-query";
import { useAppStore } from "../store/useAppStore";
import { apiUrl } from "./config";

let registeredQueryClient: QueryClient | null = null;

export function registerQueryClient(client: QueryClient): void {
  registeredQueryClient = client;
}

function isAdminPortalPath(): boolean {
  return typeof window !== "undefined" && window.location.pathname.startsWith("/admin");
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const adminPortal = isAdminPortalPath();
  const state = useAppStore.getState();
  const token = adminPortal ? state.adminToken : state.token;
  const headers = new Headers(init.headers);

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(apiUrl(input), { ...init, headers });

  if (response.status === 401) {
    registeredQueryClient?.clear();
    if (adminPortal) {
      useAppStore.getState().clearAdminAuth();
    } else {
      useAppStore.getState().clearAuth();
    }
    throw new Error("登录状态已失效，请重新登录。");
  }

  return response;
}

export async function adminApiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = useAppStore.getState().adminToken;
  const headers = new Headers(init.headers);

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(apiUrl(input), { ...init, headers });

  if (response.status === 401) {
    registeredQueryClient?.clear();
    useAppStore.getState().clearAdminAuth();
    throw new Error("管理员登录状态已失效，请重新登录。");
  }

  return response;
}