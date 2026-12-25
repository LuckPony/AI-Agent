import { useState } from "react";
import { Check, Copy, ShieldCheck } from "lucide-react";

interface DraftCopyBoxProps {
  audience: string;
  draftText: string;
}

export function DraftCopyBox({ audience, draftText }: DraftCopyBoxProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(draftText);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3 text-xs text-slate-800">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 font-semibold text-emerald-900">
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
          建议沟通文案草稿（发给：{audience}）
        </span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-white px-2 py-1 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100"
        >
          {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          {copied ? "已复制" : "一键复制"}
        </button>
      </div>
      <p className="whitespace-pre-wrap rounded-lg bg-white/90 p-2.5 leading-relaxed text-slate-700">
        {draftText}
      </p>
      <div className="mt-1.5 text-[10px] text-emerald-800/80">
        安全边界：系统只生成建议草稿，绝不自动代发任何外部消息。
      </div>
    </div>
  );
}