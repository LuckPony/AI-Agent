import { Fragment } from "react";

interface RichTextProps {
  text: string;
  className?: string;
}

function renderInline(line: string) {
  const tokenRegex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  const parts = line.split(tokenRegex);

  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-[#111827]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <span
          key={idx}
          className="mx-0.5 inline-block rounded-md bg-blue-50 px-1.5 py-0.5 font-mono text-[12px] font-semibold text-[#2563EB]"
        >
          {part.slice(1, -1)}
        </span>
      );
    }
    return <Fragment key={idx}>{part}</Fragment>;
  });
}

export function RichText({ text, className = "" }: RichTextProps) {
  const lines = text.split(/\r?\n/);

  return (
    <div className={`space-y-1.5 break-words leading-relaxed ${className}`}>
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) {
          return <div key={idx} className="h-1" />;
        }

        if (/^#{1,3}\s+/.test(line)) {
          const title = line.replace(/^#{1,3}\s+/, "");
          return (
            <div key={idx} className="font-semibold text-[#111827]">
              {renderInline(title)}
            </div>
          );
        }

        if (/^[-•*]\s+/.test(line)) {
          const body = line.replace(/^[-•*]\s+/, "");
          return (
            <div key={idx} className="flex items-start gap-2 pl-0.5">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-[#9CA3AF]" />
              <div className="min-w-0 flex-1">{renderInline(body)}</div>
            </div>
          );
        }

        return <div key={idx}>{renderInline(line)}</div>;
      })}
    </div>
  );
}