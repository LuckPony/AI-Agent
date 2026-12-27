import type { DayCapacitySummary } from "../types";

export type MoodKey = "energetic" | "calm" | "tired" | "stressed" | "chill";

export interface MoodOption {
  key: MoodKey;
  label: string;
  emoji: string;
  score: number;
  color: string;
  bg: string;
  tip: string;
}

export const MOOD_OPTIONS: MoodOption[] = [
  {
    key: "energetic",
    label: "元气满满",
    emoji: "✨",
    score: 94,
    color: "#10B981",
    bg: "bg-emerald-50 text-emerald-700 border-emerald-200",
    tip: "状态很棒！趁着精力充沛，先把最关键的一两件大事啃下来。",
  },
  {
    key: "calm",
    label: "平稳专注",
    emoji: "🌿",
    score: 80,
    color: "#2563EB",
    bg: "bg-blue-50 text-blue-700 border-blue-200",
    tip: "节奏稳稳当当，保持每隔一小时起身活动一下就很好。",
  },
  {
    key: "tired",
    label: "有点小累",
    emoji: "☕",
    score: 56,
    color: "#F59E0B",
    bg: "bg-amber-50 text-amber-700 border-amber-200",
    tip: "累了就别硬撑啦，挑一件轻松收尾的小事做完早点歇着。",
  },
  {
    key: "stressed",
    label: "压力山大",
    emoji: "🔥",
    score: 36,
    color: "#F43F5E",
    bg: "bg-rose-50 text-rose-700 border-rose-200",
    tip: "事情挤在一起容易焦虑，可以把不着急的往后挪一挪，一次只盯一件事。",
  },
  {
    key: "chill",
    label: "想放空下",
    emoji: "🌙",
    score: 68,
    color: "#8B5CF6",
    bg: "bg-violet-50 text-violet-700 border-violet-200",
    tip: "允许自己慢半拍，留出一段不被打扰的放空时间也很重要。",
  },
];

export interface DayWellnessPoint {
  date: string;
  weekdayShort: string;
  weekdayLabel: string;
  isToday: boolean;
  loadPct: number;
  scheduledHours: number;
  eventCount: number;
  stressScore: number; // 0-100
  moodScore: number; // 0-100
  moodKey: MoodKey | null;
  status: string;
  dayRaw: DayCapacitySummary;
}

/** 发光环形总分仪表盘 */
export function BalanceRingGauge({
  score,
  label,
}: {
  score: number;
  label: string;
}) {
  const clamped = Math.max(0, Math.min(100, Math.round(score)));
  const r = 42;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - clamped / 100);
  const strokeEnd =
    clamped >= 78 ? "#34D399" : clamped >= 55 ? "#60A5FA" : clamped >= 38 ? "#FBBF24" : "#FB7185";
  const strokeStart =
    clamped >= 78 ? "#06B6D4" : clamped >= 55 ? "#818CF8" : clamped >= 38 ? "#F97316" : "#F43F5E";

  return (
    <div className="relative flex h-28 w-28 shrink-0 items-center justify-center">
      <svg viewBox="0 0 104 104" className="h-full w-full -rotate-90">
        <defs>
          <linearGradient id="balanceGaugeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor={strokeStart} />
            <stop offset="100%" stopColor={strokeEnd} />
          </linearGradient>
          <filter id="gaugeGlow" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="2.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        <circle
          cx="52"
          cy="52"
          r={r}
          fill="none"
          stroke="rgba(255,255,255,0.12)"
          strokeWidth="9"
        />
        <circle
          cx="52"
          cy="52"
          r={r}
          fill="none"
          stroke="url(#balanceGaugeGrad)"
          strokeWidth="9"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
          filter="url(#gaugeGlow)"
          style={{ transition: "stroke-dashoffset 0.7s cubic-bezier(0.22, 1, 0.36, 1)" }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className="font-mono text-2xl font-bold leading-none text-white">{clamped}</span>
        <span className="mt-1 text-[10px] font-medium text-blue-100/80">{label}</span>
      </div>
    </div>
  );
}

function buildSmoothPath(points: Array<{ x: number; y: number }>): string {
  if (points.length === 0) return "";
  if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;
  let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const cx = (p0.x + p1.x) / 2;
    d += ` C ${cx.toFixed(1)} ${p0.y.toFixed(1)}, ${cx.toFixed(1)} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

/** 7 天「压力 × 心情元气」双曲线科技流光面积图（支持点击选日） */
export function StressMoodWaveChart({
  points,
  selectedIdx,
  onSelect,
}: {
  points: DayWellnessPoint[];
  selectedIdx: number;
  onSelect: (idx: number) => void;
}) {
  const width = 340;
  const height = 152;
  const padL = 22;
  const padR = 16;
  const padT = 18;
  const padB = 26;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const count = Math.max(points.length, 1);
  const toX = (i: number) =>
    count === 1 ? padL + innerW / 2 : padL + (i / (count - 1)) * innerW;
  const toY = (val: number) => padT + innerH * (1 - Math.max(0, Math.min(100, val)) / 100);

  const stressCoords = points.map((p, i) => ({ x: toX(i), y: toY(p.stressScore) }));
  const moodCoords = points.map((p, i) => ({ x: toX(i), y: toY(p.moodScore) }));

  const stressLine = buildSmoothPath(stressCoords);
  const moodLine = buildSmoothPath(moodCoords);

  const baseY = padT + innerH;
  const stressArea =
    stressCoords.length > 0
      ? `${stressLine} L ${stressCoords[stressCoords.length - 1].x.toFixed(1)} ${baseY} L ${stressCoords[0].x.toFixed(1)} ${baseY} Z`
      : "";
  const moodArea =
    moodCoords.length > 0
      ? `${moodLine} L ${moodCoords[moodCoords.length - 1].x.toFixed(1)} ${baseY} L ${moodCoords[0].x.toFixed(1)} ${baseY} Z`
      : "";

  const activePoint = points[selectedIdx];
  const activeX = activePoint ? toX(selectedIdx) : 0;

  return (
    <div className="w-full">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible">
        <defs>
          <linearGradient id="stressAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#F43F5E" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#F43F5E" stopOpacity="0.01" />
          </linearGradient>
          <linearGradient id="moodAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#3B82F6" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#06B6D4" stopOpacity="0.01" />
          </linearGradient>
          <linearGradient id="moodStrokeGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#2563EB" />
            <stop offset="100%" stopColor="#06B6D4" />
          </linearGradient>
          <linearGradient id="stressStrokeGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#FB7185" />
            <stop offset="100%" stopColor="#F43F5E" />
          </linearGradient>
        </defs>

        {/* 横向柔和参考网格 */}
        {[25, 50, 75].map((lv) => {
          const y = toY(lv);
          return (
            <line
              key={lv}
              x1={padL}
              y1={y}
              x2={width - padR}
              y2={y}
              stroke="#E2E8F0"
              strokeDasharray="3 4"
              strokeWidth="1"
            />
          );
        })}

        {/* 选中日竖向引导光束 */}
        {activePoint && (
          <line
            x1={activeX}
            y1={padT - 4}
            x2={activeX}
            y2={baseY}
            stroke="#94A3B8"
            strokeDasharray="2 3"
            strokeWidth="1"
          />
        )}

        {/* 面积填充 */}
        {moodArea && <path d={moodArea} fill="url(#moodAreaGrad)" />}
        {stressArea && <path d={stressArea} fill="url(#stressAreaGrad)" />}

        {/* 平滑主曲线 */}
        {moodLine && (
          <path
            d={moodLine}
            fill="none"
            stroke="url(#moodStrokeGrad)"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        )}
        {stressLine && (
          <path
            d={stressLine}
            fill="none"
            stroke="url(#stressStrokeGrad)"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        )}

        {/* 交互节点与底栏星期 */}
        {points.map((p, i) => {
          const x = toX(i);
          const sy = toY(p.stressScore);
          const my = toY(p.moodScore);
          const selected = i === selectedIdx;
          return (
            <g
              key={p.date}
              onClick={() => onSelect(i)}
              className="cursor-pointer"
            >
              {/* 扩大点击热区 */}
              <rect
                x={x - 18}
                y={padT - 8}
                width="36"
                height={innerH + 34}
                fill="transparent"
              />
              {selected && (
                <>
                  <circle cx={x} cy={sy} r="7" fill="#F43F5E" fillOpacity="0.16" />
                  <circle cx={x} cy={my} r="7" fill="#2563EB" fillOpacity="0.16" />
                </>
              )}
              <circle
                cx={x}
                cy={my}
                r={selected ? 4 : 2.8}
                fill="#FFFFFF"
                stroke="#2563EB"
                strokeWidth="2"
              />
              <circle
                cx={x}
                cy={sy}
                r={selected ? 4 : 2.8}
                fill="#FFFFFF"
                stroke="#F43F5E"
                strokeWidth="2"
              />
              <text
                x={x}
                y={height - 6}
                textAnchor="middle"
                className={`text-[10px] ${
                  selected
                    ? "fill-[#0F172A] font-bold"
                    : p.isToday
                    ? "fill-[#2563EB] font-semibold"
                    : "fill-[#64748B]"
                }`}
              >
                {p.isToday ? "今天" : p.weekdayShort}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export interface RadarDimension {
  label: string;
  value: number; // 0-100
  hint: string;
}

/** 五维个人状态科技雷达图 */
export function WellnessRadarChart({ dimensions }: { dimensions: RadarDimension[] }) {
  const cx = 110;
  const cy = 104;
  const radius = 66;
  const n = dimensions.length;

  const angleFor = (i: number) => -Math.PI / 2 + (i * 2 * Math.PI) / n;
  const pointFor = (i: number, ratio: number) => {
    const a = angleFor(i);
    return {
      x: cx + Math.cos(a) * radius * ratio,
      y: cy + Math.sin(a) * radius * ratio,
    };
  };

  const rings = [0.25, 0.5, 0.75, 1];
  const dataPoly = dimensions
    .map((d, i) => {
      const pt = pointFor(i, Math.max(0.12, Math.min(1, d.value / 100)));
      return `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg viewBox="0 0 220 208" className="mx-auto w-full max-w-[230px] overflow-visible">
      <defs>
        <linearGradient id="radarFillGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#3B82F6" stopOpacity="0.35" />
          <stop offset="100%" stopColor="#8B5CF6" stopOpacity="0.22" />
        </linearGradient>
        <linearGradient id="radarStrokeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#2563EB" />
          <stop offset="100%" stopColor="#7C3AED" />
        </linearGradient>
      </defs>

      {/* 五边形参考网格 */}
      {rings.map((r) => {
        const pts = dimensions
          .map((_, i) => {
            const p = pointFor(i, r);
            return `${p.x.toFixed(1)},${p.y.toFixed(1)}`;
          })
          .join(" ");
        return (
          <polygon
            key={r}
            points={pts}
            fill={r === 1 ? "rgba(241,245,249,0.55)" : "none"}
            stroke="#CBD5E1"
            strokeOpacity={r === 1 ? 0.7 : 0.45}
            strokeWidth="1"
          />
        );
      })}

      {/* 放射轴线 */}
      {dimensions.map((_, i) => {
        const outer = pointFor(i, 1);
        return (
          <line
            key={i}
            x1={cx}
            y1={cy}
            x2={outer.x}
            y2={outer.y}
            stroke="#CBD5E1"
            strokeOpacity="0.55"
            strokeWidth="1"
          />
        );
      })}

      {/* 数据多边形 */}
      <polygon
        points={dataPoly}
        fill="url(#radarFillGrad)"
        stroke="url(#radarStrokeGrad)"
        strokeWidth="2.2"
        strokeLinejoin="round"
      />

      {/* 顶点发光点 + 维度标签 */}
      {dimensions.map((d, i) => {
        const pt = pointFor(i, Math.max(0.12, Math.min(1, d.value / 100)));
        const lbl = pointFor(i, 1.24);
        return (
          <g key={d.label}>
            <circle cx={pt.x} cy={pt.y} r="3.5" fill="#FFFFFF" stroke="#4F46E5" strokeWidth="2" />
            <text
              x={lbl.x}
              y={lbl.y}
              textAnchor="middle"
              dominantBaseline="middle"
              className="fill-[#334155] text-[10px] font-semibold"
            >
              {d.label}
            </text>
            <text
              x={lbl.x}
              y={lbl.y + 12}
              textAnchor="middle"
              dominantBaseline="middle"
              className="fill-[#2563EB] font-mono text-[9px] font-bold"
            >
              {Math.round(d.value)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export interface DonutSlice {
  label: string;
  minutes: number;
  count: number;
  color: string;
}

/** 时间分布环形甜甜圈图 */
export function TimeDistributionDonut({
  slices,
  totalHours,
}: {
  slices: DonutSlice[];
  totalHours: string;
}) {
  const total = slices.reduce((acc, s) => acc + s.minutes, 0);
  const r = 38;
  const c = 2 * Math.PI * r;
  let accumulated = 0;

  return (
    <div className="relative flex h-28 w-28 shrink-0 items-center justify-center">
      <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90">
        <circle cx="50" cy="50" r={r} fill="none" stroke="#F1F5F9" strokeWidth="11" />
        {total > 0 &&
          slices.map((s) => {
            if (s.minutes <= 0) return null;
            const frac = s.minutes / total;
            const dash = Math.max(2, frac * c - 2);
            const dashOffset = -accumulated * c;
            accumulated += frac;
            return (
              <circle
                key={s.label}
                cx="50"
                cy="50"
                r={r}
                fill="none"
                stroke={s.color}
                strokeWidth="11"
                strokeLinecap="round"
                strokeDasharray={`${dash} ${c - dash}`}
                strokeDashoffset={dashOffset}
              />
            );
          })}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className="font-mono text-base font-bold leading-none text-[#0F172A]">
          {totalHours}h
        </span>
        <span className="mt-1 text-[10px] text-[#64748B]">总排期</span>
      </div>
    </div>
  );
}
