import { create } from "zustand";
import type { ChatMessage } from "../types";

const TOKEN_STORAGE_KEY = "chief_of_staff_token";
const USER_STORAGE_KEY = "chief_of_staff_username";
const ROLE_STORAGE_KEY = "chief_of_staff_role";
const DISPLAY_NAME_STORAGE_KEY = "chief_of_staff_display_name";

const ADMIN_TOKEN_STORAGE_KEY = "chief_of_staff_admin_token";
const ADMIN_USER_STORAGE_KEY = "chief_of_staff_admin_username";
const ADMIN_DISPLAY_NAME_STORAGE_KEY = "chief_of_staff_admin_display_name";
const CHAT_HISTORY_PREFIX = "dongshi_chat_history_v1:";
const MAX_PERSISTED_MESSAGES = 40;

const WELCOME_MESSAGE: ChatMessage = {
  id: "welcome",
  role: "assistant",
  content:
    "你好，我是你的懂事助手。\n直接发送文字、语音或截图告诉我你的安排，也可以随时问我今天的日程和待办进度。",
};

let persistTimer: number | null = null;

function chatHistoryKey(username: string): string {
  return `${CHAT_HISTORY_PREFIX}${username}`;
}

function sanitizeMessageForStorage(msg: ChatMessage): ChatMessage {
  const next: ChatMessage = {
    ...msg,
    isStreaming: false,
    activeNode: null,
  };
  if (next.imagePreviewUrl?.startsWith("blob:")) {
    delete next.imagePreviewUrl;
  }
  if (next.voiceNote) {
    next.voiceNote = {
      ...next.voiceNote,
      audioUrl: next.voiceNote.audioUrl?.startsWith("blob:")
        ? undefined
        : next.voiceNote.audioUrl,
    };
  }
  const transfer = next.deviceProbe?.transfer;
  if (
    next.deviceProbe &&
    transfer &&
    typeof transfer.image_url === "string" &&
    transfer.image_url.startsWith("data:") &&
    transfer.image_url.length > 4096
  ) {
    const cleanTransfer = { ...transfer };
    delete cleanTransfer.image_url;
    next.deviceProbe = { ...next.deviceProbe, transfer: cleanTransfer };
  }
  return next;
}

function loadSavedMessages(username: string | null): ChatMessage[] {
  if (!username) return [WELCOME_MESSAGE];
  try {
    const raw = localStorage.getItem(chatHistoryKey(username));
    if (!raw) return [WELCOME_MESSAGE];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed) || parsed.length === 0) return [WELCOME_MESSAGE];
    const sanitized = parsed
      .filter((item): item is ChatMessage => Boolean(item && typeof item === "object" && "id" in item && "role" in item))
      .slice(-MAX_PERSISTED_MESSAGES)
      .map((item) => sanitizeMessageForStorage(item));
    return sanitized.length > 0 ? sanitized : [WELCOME_MESSAGE];
  } catch {
    return [WELCOME_MESSAGE];
  }
}

function schedulePersistMessages(username: string | null, messages: ChatMessage[]): void {
  if (!username) return;
  if (persistTimer !== null) {
    window.clearTimeout(persistTimer);
  }
  persistTimer = window.setTimeout(() => {
    persistTimer = null;
    try {
      const payload = messages.slice(-MAX_PERSISTED_MESSAGES).map(sanitizeMessageForStorage);
      localStorage.setItem(chatHistoryKey(username), JSON.stringify(payload));
    } catch {
      // 忽略本地存储空间不足等异常
    }
  }, 350);
}

function clearSavedMessages(username: string | null): void {
  if (persistTimer !== null) {
    window.clearTimeout(persistTimer);
    persistTimer = null;
  }
  if (!username) return;
  try {
    localStorage.removeItem(chatHistoryKey(username));
  } catch {
    // ignore
  }
}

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

const initialUsername = localStorage.getItem(USER_STORAGE_KEY);

export const useAppStore = create<AppState>((set) => ({
  token: localStorage.getItem(TOKEN_STORAGE_KEY),
  username: initialUsername,
  role: localStorage.getItem(ROLE_STORAGE_KEY),
  displayName: localStorage.getItem(DISPLAY_NAME_STORAGE_KEY),
  adminToken: localStorage.getItem(ADMIN_TOKEN_STORAGE_KEY),
  adminUsername: localStorage.getItem(ADMIN_USER_STORAGE_KEY),
  adminDisplayName: localStorage.getItem(ADMIN_DISPLAY_NAME_STORAGE_KEY),
  messages: loadSavedMessages(initialUsername),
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
      messages: loadSavedMessages(username),
    });
  },

  clearAuth: () =>
    set((state) => {
      clearSavedMessages(state.username);
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      localStorage.removeItem(USER_STORAGE_KEY);
      localStorage.removeItem(ROLE_STORAGE_KEY);
      localStorage.removeItem(DISPLAY_NAME_STORAGE_KEY);
      return {
        token: null,
        username: null,
        role: null,
        displayName: null,
        notifConnected: false,
        messages: [WELCOME_MESSAGE],
      };
    }),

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
    set((state) => {
      const next = [...state.messages, message];
      schedulePersistMessages(state.username, next);
      return { messages: next };
    }),

  updateMessage: (id, updater) =>
    set((state) => {
      const next = state.messages.map((m) => (m.id === id ? updater(m) : m));
      schedulePersistMessages(state.username, next);
      return { messages: next };
    }),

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
