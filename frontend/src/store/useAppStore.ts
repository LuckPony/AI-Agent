import { create } from "zustand";
import type { ChatMessage } from "../types";

const TOKEN_STORAGE_KEY = "chief_of_staff_token";
const USER_STORAGE_KEY = "chief_of_staff_username";
const ROLE_STORAGE_KEY = "chief_of_staff_role";
const DISPLAY_NAME_STORAGE_KEY = "chief_of_staff_display_name";

const ADMIN_TOKEN_STORAGE_KEY = "chief_of_staff_admin_token";
const ADMIN_USER_STORAGE_KEY = "chief_of_staff_admin_username";
const ADMIN_DISPLAY_NAME_STORAGE_KEY = "chief_of_staff_admin_display_name";

const WELCOME_MESSAGE: ChatMessage = {
  id: "welcome",
  role: "assistant",
  content:
    "你好，我是你的 AI 首席幕僚。\n直接发送文字、语音或截图告诉我你的安排，也可以随时问我今天的日程或实验进度。",
};

interface AppState {
  token: string | null;
  username: string | null;
  role: string | null;
  displayName: string | null;
  adminToken: string | null;
  adminUsername: string | null;
  adminDisplayName: string | null;
  messages: ChatMessage[];
  adminMessages: ChatMessage[];
  showEventsDrawer: boolean;
  showDebugDrawer: boolean;
  notifConnected: boolean;
  adminNotifConnected: boolean;

  setAuth: (token: string, username: string, role?: string, displayName?: string) => void;
  clearAuth: () => void;
  setAdminAuth: (token: string, username: string, displayName?: string) => void;
  clearAdminAuth: () => void;
  addMessage: (message: ChatMessage) => void;
  updateMessage: (id: string, updater: (prev: ChatMessage) => ChatMessage) => void;
  addAdminMessage: (message: ChatMessage) => void;
  updateAdminMessage: (id: string, updater: (prev: ChatMessage) => ChatMessage) => void;
  setShowEventsDrawer: (show: boolean) => void;
  setShowDebugDrawer: (show: boolean) => void;
  setNotifConnected: (connected: boolean) => void;
  setAdminNotifConnected: (connected: boolean) => void;
}

export const useAppStore = create<AppState>((set) => ({
  token: localStorage.getItem(TOKEN_STORAGE_KEY),
  username: localStorage.getItem(USER_STORAGE_KEY),
  role: localStorage.getItem(ROLE_STORAGE_KEY),
  displayName: localStorage.getItem(DISPLAY_NAME_STORAGE_KEY),
  adminToken: localStorage.getItem(ADMIN_TOKEN_STORAGE_KEY),
  adminUsername: localStorage.getItem(ADMIN_USER_STORAGE_KEY),
  adminDisplayName: localStorage.getItem(ADMIN_DISPLAY_NAME_STORAGE_KEY),
  messages: [WELCOME_MESSAGE],
  adminMessages: [WELCOME_MESSAGE],
  showEventsDrawer: false,
  showDebugDrawer: false,
  notifConnected: false,
  adminNotifConnected: false,

  setAuth: (token, username, role = "user", displayName = username) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
    localStorage.setItem(USER_STORAGE_KEY, username);
    localStorage.setItem(ROLE_STORAGE_KEY, role);
    localStorage.setItem(DISPLAY_NAME_STORAGE_KEY, displayName);
    set({
      token,
      username,
      role,
      displayName,
      notifConnected: false,
      messages: [WELCOME_MESSAGE],
    });
  },

  clearAuth: () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    localStorage.removeItem(USER_STORAGE_KEY);
    localStorage.removeItem(ROLE_STORAGE_KEY);
    localStorage.removeItem(DISPLAY_NAME_STORAGE_KEY);
    set({
      token: null,
      username: null,
      role: null,
      displayName: null,
      notifConnected: false,
      messages: [WELCOME_MESSAGE],
    });
  },

  setAdminAuth: (token, username, displayName = username) => {
    localStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, token);
    localStorage.setItem(ADMIN_USER_STORAGE_KEY, username);
    localStorage.setItem(ADMIN_DISPLAY_NAME_STORAGE_KEY, displayName);
    set({
      adminToken: token,
      adminUsername: username,
      adminDisplayName: displayName,
      adminNotifConnected: false,
      showEventsDrawer: false,
      showDebugDrawer: false,
      adminMessages: [WELCOME_MESSAGE],
    });
  },

  clearAdminAuth: () => {
    localStorage.removeItem(ADMIN_TOKEN_STORAGE_KEY);
    localStorage.removeItem(ADMIN_USER_STORAGE_KEY);
    localStorage.removeItem(ADMIN_DISPLAY_NAME_STORAGE_KEY);
    set({
      adminToken: null,
      adminUsername: null,
      adminDisplayName: null,
      adminNotifConnected: false,
      showEventsDrawer: false,
      showDebugDrawer: false,
      adminMessages: [WELCOME_MESSAGE],
    });
  },

  addMessage: (message) =>
    set((state) => ({ messages: [...state.messages, message] })),

  updateMessage: (id, updater) =>
    set((state) => ({
      messages: state.messages.map((m) => (m.id === id ? updater(m) : m)),
    })),

  addAdminMessage: (message) =>
    set((state) => ({ adminMessages: [...state.adminMessages, message] })),

  updateAdminMessage: (id, updater) =>
    set((state) => ({
      adminMessages: state.adminMessages.map((m) => (m.id === id ? updater(m) : m)),
    })),

  setShowEventsDrawer: (show) => set({ showEventsDrawer: show }),
  setShowDebugDrawer: (show) => set({ showDebugDrawer: show }),
  setNotifConnected: (connected) => set({ notifConnected: connected }),
  setAdminNotifConnected: (connected) => set({ adminNotifConnected: connected }),
}));
