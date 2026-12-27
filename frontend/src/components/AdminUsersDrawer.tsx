import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  KeyRound,
  Loader2,
  RefreshCw,
  Search,
  Shield,
  User,
  Users,
  X,
} from "lucide-react";
import { fetchAdminUsers, resetAdminUserPassword } from "../api/chat";
import type { AdminUserRecord } from "../types";

interface AdminUsersDrawerProps {
  open: boolean;
  onClose: () => void;
}

function formatCreatedAt(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function AdminUsersDrawer({ open, onClose }: AdminUsersDrawerProps) {
  const [keyword, setKeyword] = useState("");
  const [confirmUserId, setConfirmUserId] = useState<string | null>(null);
  const [resettingId, setResettingId] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ type: "success" | "error"; text: string } | null>(null);

  const {
    data: users = [],
    isFetching,
    error,
    refetch,
  } = useQuery({
    queryKey: ["admin-users"],
    queryFn: fetchAdminUsers,
    enabled: open,
  });

  const filtered = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        u.username.toLowerCase().includes(q) ||
        u.display_name.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q)
    );
  }, [users, keyword]);

  if (!open) return null;

  const handleReset = async (user: AdminUserRecord) => {
    setResettingId(user.id);
    setBanner(null);
    try {
      const res = await resetAdminUserPassword(user.id);
      setBanner({ type: "success", text: res.message });
      setConfirmUserId(null);
    } catch (err) {
      setBanner({
        type: "error",
        text: err instanceof Error ? err.message : "重置密码失败，请稍后重试。",
      });
    } finally {
      setResettingId(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-slate-900/40 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Users className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900">人员管理</h2>
              <p className="text-[11px] text-slate-500">
                共 {users.length} 个注册账号 · 支持一键重置密码为 123456
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void refetch()}
              disabled={isFetching}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 transition hover:bg-slate-50 disabled:opacity-50"
              title="刷新用户列表"
            >
              <RefreshCw className={`h-4 w-4 ${isFetching ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100"
              title="关闭"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="space-y-3 border-b border-slate-100 px-5 py-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜索邮箱、昵称或角色..."
              className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-xs text-slate-900 outline-none transition focus:border-indigo-500 focus:bg-white focus:ring-2 focus:ring-indigo-500/15"
            />
          </div>

          {banner && (
            <div
              className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
                banner.type === "success"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-rose-200 bg-rose-50 text-rose-700"
              }`}
            >
              <div className="flex items-center gap-1.5">
                {banner.type === "success" && (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                )}
                <span>{banner.text}</span>
              </div>
              <button type="button" onClick={() => setBanner(null)}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-5">
          {error ? (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
              {error instanceof Error ? error.message : "无法加载用户列表"}
            </div>
          ) : isFetching && users.length === 0 ? (
            <div className="flex items-center justify-center py-12 text-xs text-slate-500">
              <Loader2 className="mr-2 h-4 w-4 animate-spin text-indigo-600" />
              加载注册用户中...
            </div>
          ) : filtered.length === 0 ? (
            <p className="py-12 text-center text-xs text-slate-400">没有匹配的用户账号</p>
          ) : (
            filtered.map((user) => {
              const isAdminRow = user.role === "admin";
              const confirming = confirmUserId === user.id;
              const busy = resettingId === user.id;

              return (
                <div
                  key={user.id}
                  className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 transition hover:border-slate-300"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <div
                        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-white ${
                          isAdminRow ? "bg-indigo-600" : "bg-blue-500"
                        }`}
                      >
                        {isAdminRow ? (
                          <Shield className="h-4 w-4" />
                        ) : (
                          <User className="h-4 w-4" />
                        )}
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-sm font-semibold text-slate-900">
                            {user.display_name || user.username}
                          </span>
                          <span
                            className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              isAdminRow
                                ? "bg-indigo-100 text-indigo-700"
                                : "bg-emerald-100 text-emerald-700"
                            }`}
                          >
                            {isAdminRow ? "管理员" : "普通用户"}
                          </span>
                        </div>
                        <div className="truncate text-[11px] text-slate-500">
                          {user.username}
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2.5 text-[11px] text-slate-500">
                    <div className="flex items-center gap-3">
                      <span>日程：{user.event_count}</span>
                      <span>绑定：{user.integration_count}</span>
                      <span>注册：{formatCreatedAt(user.created_at)}</span>
                    </div>

                    {isAdminRow ? (
                      <span className="text-[10px] text-slate-400">
                        通过服务端环境变量管理
                      </span>
                    ) : confirming ? (
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleReset(user)}
                          className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-rose-700 disabled:opacity-60"
                        >
                          {busy && <Loader2 className="h-3 w-3 animate-spin" />}
                          确认重置
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => setConfirmUserId(null)}
                          className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-50"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setBanner(null);
                          setConfirmUserId(user.id);
                        }}
                        className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-800 transition hover:bg-amber-100"
                      >
                        <KeyRound className="h-3 w-3" />
                        重置密码为 123456
                      </button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
