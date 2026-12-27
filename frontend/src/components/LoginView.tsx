import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CalendarClock,
  Check,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mic,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  User,
  UserPlus,
} from "lucide-react";
import { fetchCaptcha, login, register } from "../api/chat";
import { useAppStore } from "../store/useAppStore";

const USERNAME_RE = /^[a-zA-Z0-9_.-]+$/;

function checkPasswordRules(pw: string) {
  const hasLength = pw.length >= 8 && pw.length <= 64;
  const noSpaces = pw.length > 0 && !/\s/.test(pw);
  const hasLetterAndDigit = /[A-Za-z]/.test(pw) && /\d/.test(pw);
  const score =
    (hasLength ? 1 : 0) +
    (noSpaces ? 1 : 0) +
    (hasLetterAndDigit ? 1 : 0) +
    (pw.length >= 12 || /[^A-Za-z0-9\s]/.test(pw) ? 1 : 0);

  return {
    hasLength,
    noSpaces,
    hasLetterAndDigit,
    allValid: hasLength && noSpaces && hasLetterAndDigit,
    strength: score >= 4 ? "强" : score >= 3 ? "中" : "弱",
    strengthColor:
      score >= 4 ? "bg-emerald-500" : score >= 3 ? "bg-amber-500" : "bg-rose-500",
    strengthWidth: score >= 4 ? "w-full" : score >= 3 ? "w-2/3" : pw ? "w-1/3" : "w-0",
  };
}

export function LoginView() {
  const setAuth = useAppStore((s) => s.setAuth);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [captchaId, setCaptchaId] = useState("");
  const [captchaImg, setCaptchaImg] = useState("");
  const [captchaCode, setCaptchaCode] = useState("");
  const [captchaLoading, setCaptchaLoading] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const rules = checkPasswordRules(password);

  const loadCaptcha = useCallback(async () => {
    setCaptchaLoading(true);
    try {
      const data = await fetchCaptcha();
      setCaptchaId(data.captcha_id);
      setCaptchaImg(data.image_data_url);
      setCaptchaCode("");
    } catch (err) {
      setCaptchaId("");
      setCaptchaImg("");
      setError(err instanceof Error ? err.message : "图形验证码加载失败，请点击重试");
    } finally {
      setCaptchaLoading(false);
    }
  }, []);

  useEffect(() => {
    if (mode === "register") {
      void loadCaptcha();
    }
  }, [mode, loadCaptcha]);

  const switchMode = (next: "login" | "register") => {
    setMode(next);
    setError(null);
    setPassword("");
    setConfirmPassword("");
    setCaptchaCode("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const trimmedUser = username.trim();
    if (!trimmedUser) {
      setError("请输入用户名。");
      return;
    }

    if (mode === "register") {
      if (trimmedUser.length < 3 || trimmedUser.length > 32 || !USERNAME_RE.test(trimmedUser)) {
        setError("用户名需为 3~32 位，仅支持字母、数字、下划线、点或短横线。");
        return;
      }
      if (!rules.allValid) {
        setError("请确保密码为 8~64 位、不含空格，且同时包含英文字母和数字。");
        return;
      }
      if (password !== confirmPassword) {
        setError("两次输入的密码不一致，请核对后重试。");
        return;
      }
      if (!captchaId || captchaCode.trim().length < 4) {
        setError("请输入右侧 4 位图形验证码。");
        return;
      }
    } else if (!password.trim()) {
      setError("请输入密码。");
      return;
    }

    setLoading(true);
    try {
      const data =
        mode === "login"
          ? await login(trimmedUser, password)
          : await register(
              trimmedUser,
              password,
              displayName.trim(),
              captchaId,
              captchaCode.trim()
            );
      setAuth(data.access_token, data.username, data.role, data.display_name);
    } catch (err) {
      setError(err instanceof Error ? err.message : mode === "login" ? "登录失败" : "注册失败");
      if (mode === "register") {
        void loadCaptcha();
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative flex min-h-full items-center justify-center overflow-hidden bg-gradient-to-br from-[#EFF4FF] via-[#F6F8FC] to-[#EEF2FF] px-4 py-8">
      {/* 柔和氛围光晕与微点阵背景 */}
      <div
        className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-blue-300/25 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -bottom-24 -right-24 h-96 w-96 rounded-full bg-indigo-300/25 blur-3xl"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage: "radial-gradient(#CBD5E1 1px, transparent 1px)",
          backgroundSize: "24px 24px",
        }}
        aria-hidden="true"
      />

      <div className="relative z-10 grid w-full max-w-[920px] grid-cols-1 overflow-hidden rounded-[28px] border border-white/80 bg-white/80 shadow-[0_24px_70px_-20px_rgba(30,58,138,0.18)] backdrop-blur-xl lg:grid-cols-[1.08fr_1fr]">
        {/* 左侧品牌视觉与核心能力展示（桌面端显示） */}
        <section className="relative hidden flex-col justify-between overflow-hidden bg-gradient-to-br from-[#1E3A8A] via-[#2563EB] to-[#4F46E5] p-10 text-white lg:flex">
          <div
            className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-white/10 blur-2xl"
            aria-hidden="true"
          />
          <div
            className="pointer-events-none absolute -bottom-20 -left-10 h-60 w-60 rounded-full bg-indigo-300/20 blur-2xl"
            aria-hidden="true"
          />

          <div className="relative">
            <div className="inline-flex items-center gap-2.5 rounded-2xl bg-white/15 px-3.5 py-2 backdrop-blur-md">
              <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-white text-[#2563EB] shadow-sm">
                <Sparkles className="h-4.5 w-4.5" />
              </div>
              <span className="text-sm font-semibold tracking-wide">AI 首席幕僚</span>
            </div>

            <h2 className="mt-8 text-[28px] font-bold leading-snug tracking-tight">
              让日程、复盘与科研进度
              <br />
              都在一句话里井然有序
            </h2>
            <p className="mt-3 max-w-sm text-sm leading-relaxed text-blue-100/90">
              专为高效个人打造的跨设备智能助手，支持手机 PWA、原生系统日历订阅与 GitHub 自动周报。
            </p>
          </div>

          <div className="relative mt-10 space-y-3">
            <div className="flex items-start gap-3 rounded-2xl border border-white/15 bg-white/10 p-3.5 backdrop-blur-sm">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/20">
                <Mic className="h-4.5 w-4.5 text-white" />
              </div>
              <div>
                <div className="text-sm font-semibold">自然语音与截图速记</div>
                <div className="mt-0.5 text-xs text-blue-100/85">
                  按住说话自动识别建单，智能查冲突、护重要日程
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-2xl border border-white/15 bg-white/10 p-3.5 backdrop-blur-sm">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/20">
                <CalendarClock className="h-4.5 w-4.5 text-white" />
              </div>
              <div>
                <div className="text-sm font-semibold">日 / 周 / 月全景与原生提醒</div>
                <div className="mt-0.5 text-xs text-blue-100/85">
                  一键订阅 iPhone / Android 系统日历，提前 10 分钟响铃
                </div>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-2xl border border-white/15 bg-white/10 p-3.5 backdrop-blur-sm">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/20">
                <ShieldCheck className="h-4.5 w-4.5 text-white" />
              </div>
              <div>
                <div className="text-sm font-semibold">多租户加密与数据隔离</div>
                <div className="mt-0.5 text-xs text-blue-100/85">
                  每位用户拥有独立日程空间，第三方凭据全程加密保管
                </div>
              </div>
            </div>
          </div>

          <div className="relative mt-8 flex items-center gap-2 text-[11px] text-blue-100/80">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            <span>HTTPS 全链路加密 · 支持手机端添加到主屏幕</span>
          </div>
        </section>

        {/* 右侧登录 / 注册表单区 */}
        <section className="flex flex-col justify-center bg-white/95 px-6 py-8 sm:px-9 sm:py-10">
          {/* 移动端品牌头 */}
          <div className="mb-6 flex flex-col items-center text-center lg:items-start lg:text-left">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white shadow-lg shadow-blue-500/25 lg:hidden">
              <Sparkles className="h-6 w-6" />
            </div>
            <h1 className="text-[22px] font-bold tracking-tight text-slate-900">
              {mode === "login" ? "欢迎回来" : "创建你的专属空间"}
            </h1>
            <p className="mt-1 text-xs text-slate-500">
              {mode === "login"
                ? "登录 AI 首席幕僚，继续管理今日安排"
                : "完成图形验证与强密码设置，开启独立工作空间"}
            </p>
          </div>

          {/* 精致分段切换条 */}
          <div className="mb-5 grid grid-cols-2 rounded-2xl bg-slate-100/90 p-1 text-xs font-semibold">
            <button
              type="button"
              onClick={() => switchMode("login")}
              className={`rounded-xl py-2 transition ${
                mode === "login"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              登录账号
            </button>
            <button
              type="button"
              onClick={() => switchMode("register")}
              className={`rounded-xl py-2 transition ${
                mode === "register"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-500 hover:text-slate-700"
              }`}
            >
              注册新空间
            </button>
          </div>

          <form onSubmit={handleSubmit} noValidate className="space-y-3.5">
            {/* 用户名 */}
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-600">用户名</label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  autoComplete="username"
                  placeholder={mode === "login" ? "请输入用户名" : "3~32 位字母 / 数字 / 下划线"}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-4 focus:ring-blue-500/10"
                />
              </div>
            </div>

            {/* 显示昵称（仅注册） */}
            {mode === "register" && (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-600">
                  显示昵称 <span className="text-slate-400">（可选）</span>
                </label>
                <div className="relative">
                  <Sparkles className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={displayName}
                    onChange={(e) => setDisplayName(e.target.value)}
                    placeholder="例如：林同学的日程空间"
                    maxLength={64}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-4 focus:ring-blue-500/10"
                  />
                </div>
              </div>
            )}

            {/* 密码 */}
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-600">密码</label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  placeholder={mode === "login" ? "请输入密码" : "8~64 位，须含英文字母与数字"}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/70 py-2.5 pl-10 pr-10 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-4 focus:ring-blue-500/10"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 transition hover:text-slate-600"
                  title={showPassword ? "隐藏密码" : "显示密码"}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>

              {/* 实时密码强度与规则勾选（仅注册） */}
              {mode === "register" && (
                <div className="mt-2 space-y-1.5">
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-200/80">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${rules.strengthColor} ${rules.strengthWidth}`}
                      />
                    </div>
                    <span className="w-6 text-right text-[11px] font-medium text-slate-500">
                      {password ? rules.strength : ""}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
                    {[
                      { ok: rules.hasLength, label: "8~64 位" },
                      { ok: rules.noSpaces, label: "不含空格" },
                      { ok: rules.hasLetterAndDigit, label: "含字母与数字" },
                    ].map((item) => (
                      <span
                        key={item.label}
                        className={`inline-flex items-center gap-1 transition ${
                          item.ok ? "font-medium text-emerald-600" : "text-slate-400"
                        }`}
                      >
                        <Check className="h-3 w-3" />
                        {item.label}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* 确认密码（仅注册） */}
            {mode === "register" && (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-600">确认密码</label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type={showPassword ? "text" : "password"}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    autoComplete="new-password"
                    placeholder="请再次输入密码"
                    className={`w-full rounded-xl border bg-slate-50/70 py-2.5 pl-10 pr-3.5 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:bg-white focus:ring-4 ${
                      confirmPassword && confirmPassword !== password
                        ? "border-rose-300 focus:border-rose-400 focus:ring-rose-500/10"
                        : "border-slate-200 focus:border-blue-500 focus:ring-blue-500/10"
                    }`}
                  />
                </div>
                {confirmPassword && confirmPassword !== password && (
                  <p className="mt-1 text-[11px] text-rose-600">两次输入的密码不一致</p>
                )}
              </div>
            )}

            {/* 图形验证码（仅注册） */}
            {mode === "register" && (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-600">
                  图形验证码
                </label>
                <div className="flex items-center gap-2.5">
                  <input
                    type="text"
                    value={captchaCode}
                    onChange={(e) =>
                      setCaptchaCode(e.target.value.replace(/\s/g, "").toUpperCase().slice(0, 6))
                    }
                    placeholder="输入右侧字符"
                    autoComplete="off"
                    className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 font-mono text-sm tracking-widest text-slate-900 outline-none transition placeholder:font-sans placeholder:tracking-normal placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:ring-4 focus:ring-blue-500/10"
                  />
                  <button
                    type="button"
                    onClick={() => void loadCaptcha()}
                    disabled={captchaLoading}
                    title="点击刷新验证码"
                    className="group relative flex h-[44px] w-[128px] shrink-0 items-center justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-50 transition hover:border-blue-300"
                  >
                    {captchaLoading ? (
                      <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
                    ) : captchaImg ? (
                      <>
                        <img
                          src={captchaImg}
                          alt="图形验证码"
                          className="h-full w-full object-cover"
                        />
                        <span className="absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-white/80 text-slate-500 opacity-0 shadow-sm transition group-hover:opacity-100">
                          <RefreshCw className="h-3 w-3" />
                        </span>
                      </>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                        <RefreshCw className="h-3 w-3" />
                        点击重试
                      </span>
                    )}
                  </button>
                </div>
              </div>
            )}

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 py-3 text-sm font-semibold text-white shadow-lg shadow-blue-500/25 transition hover:from-blue-700 hover:to-indigo-700 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : mode === "login" ? (
                <Lock className="h-4 w-4" />
              ) : (
                <UserPlus className="h-4 w-4" />
              )}
              <span>{mode === "login" ? "进入工作空间" : "安全创建并进入"}</span>
            </button>
          </form>

          <p className="mt-5 text-center text-[11px] text-slate-400">
            {mode === "login" ? (
              <>
                还没有账号？{" "}
                <button
                  type="button"
                  onClick={() => switchMode("register")}
                  className="font-medium text-blue-600 hover:underline"
                >
                  免费注册专属空间
                </button>
              </>
            ) : (
              <>
                已有账号？{" "}
                <button
                  type="button"
                  onClick={() => switchMode("login")}
                  className="font-medium text-blue-600 hover:underline"
                >
                  返回登录
                </button>
              </>
            )}
          </p>
        </section>
      </div>
    </div>
  );
}
