import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

export type ToastTone = "info" | "success" | "warning" | "error";

export interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
}

export function useToast(defaultDurationMs = 3600) {
  const [toast, setToast] = useState<ToastItem | null>(null);
  const timerRef = useRef<number | null>(null);
  const seqRef = useRef(0);

  const dismissToast = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
    setToast(null);
  }, []);

  const showToast = useCallback(
    (message: string, tone: ToastTone = "info", durationMs = defaultDurationMs) => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      seqRef.current += 1;
      setToast({ id: seqRef.current, message, tone });
      timerRef.current = window.setTimeout(() => {
        timerRef.current = null;
        setToast(null);
      }, durationMs);
    },
    [defaultDurationMs]
  );

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  return { toast, showToast, dismissToast };
}

interface ToastViewportProps {
  toast: ToastItem | null;
  onDismiss: () => void;
}

export function ToastViewport({ toast, onDismiss }: ToastViewportProps) {
  if (!toast) return null;

  const toneClass: Record<ToastTone, string> = {
    info: "border-slate-200 bg-slate-900/92 text-white",
    success: "border-emerald-200/40 bg-emerald-700/95 text-white",
    warning: "border-amber-200/40 bg-amber-600/95 text-white",
    error: "border-rose-200/40 bg-rose-600/95 text-white",
  };

  const Icon =
    toast.tone === "success"
      ? CheckCircle2
      : toast.tone === "warning" || toast.tone === "error"
      ? AlertCircle
      : Info;

  return (
    <div className="pointer-events-none fixed inset-x-0 top-14 z-50 flex justify-center px-4">
      <div
        role="status"
        className={`animate-chat-in pointer-events-auto flex max-w-[420px] items-start gap-2 rounded-2xl border px-3.5 py-2.5 text-xs font-medium shadow-xl backdrop-blur-md ${toneClass[toast.tone]}`}
      >
        <Icon className="mt-0.5 h-4 w-4 shrink-0" />
        <span className="whitespace-pre-wrap break-words leading-relaxed">{toast.message}</span>
        <button
          type="button"
          onClick={onDismiss}
          className="ml-1 shrink-0 rounded-full p-0.5 opacity-80 transition hover:opacity-100"
          aria-label="关闭提示"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
