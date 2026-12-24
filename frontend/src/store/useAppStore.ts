import { create } from "zustand";
import type { ChatMessage } from "../types";

const TOKEN_STORAGE_KEY = "chief_of_staff_token";
const USER_STORAGE_KEY = "chief_of_staff_username";

const WELCOME_MESSAGE: ChatMessage = {
  id: "welcome",
  role: "assistant",
  content:
    "你好，我是你的 AI 首席幕僚（V0 工程基线）。\n\n发一段文字或上传一张通知截图，我将通过 LangGraph + SQLAlchemy Async + MinIO 完成解析与持久化。",
};

interface AppState {
  token: string | null;
  username: string | null;
  messages: ChatMessage[];
  showEventsDrawer: boolean;
  notifConnected: boolean;

  setAuth: (token: string, username: string) => void;
  clearAuth: () => void;
  addMessage: (message: ChatMessage) => void;
  updateMessage: (id: string, updater: (prev: ChatMessage) => ChatMessage) => void;
  setShowEventsDrawer: (show: boolean) => void;
  setNotifConnected: (connected: boolean) => void;
}

export const useAppStore = create<AppState>((set) => ({
  token: localStorage.getItem(TOKEN_STORAGE_KEY),
  username: localStorage.getItem(USER_STORAGE_KEY),
  messages: [WELCOME_MESSAGE],
  showEventsDrawer: false,
  notifConnected: false,

  setAuth: (token, username) => {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
    localStorage.setItem(USER_STORAGE_KEY, username);
    set({ token, username });
  },

  clearAuth: () => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    localStorage.removeItem(USER_STORAGE_KEY);
    set({
      token: null,
      username: null,
      notifConnected: false,
      showEventsDrawer: false,
      messages: [WELCOME_MESSAGE],
    });
  },

  addMessage: (message) =>
    set((state) => ({ messages: [...state.messages, message] })),

  updateMessage: (id, updater) =>
    set((state) => ({
      messages: state.messages.map((m) => (m.id === id ? updater(m) : m)),
    })),

  setShowEventsDrawer: (show) => set({ showEventsDrawer: show }),
  setNotifConnected: (connected) => set({ notifConnected: connected }),
}));