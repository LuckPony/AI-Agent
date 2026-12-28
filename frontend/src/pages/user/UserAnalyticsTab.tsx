import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Check,
  ChevronRight,
  Clock,
  Copy,
  FileText,
  Flame,
  Heart,
  Lightbulb,
  Loader2,
  Moon,
  Radar,
  RefreshCw,
  Sparkles,
  Sun,
  Sunrise,
  X,
} from "lucide-react";
import {
  BalanceRingGauge,
  MOOD_OPTIONS,
  StressMoodWaveChart,
  TimeDistributionDonut,
  WellnessRadarChart,
  type DayWellnessPoint,
  type DonutSlice,
  type MoodKey,
  type RadarDimension,
} from "../../components/AnalyticsVisuals";
import type {
  CapacityTradeoffProposal,
  EventRecord,
  SmartInsightItem,
  WeeklyAnalyticsResponse,
  WeeklyReportResponse,
} from "../../types";

type AnalyticsViewMode = "overview" | "wellness" | "rhythm" | "report";
type ChartStyleMode = "wave" | "bar";

interface UserAnalyticsTabProps {
  username?: string | null;
  events?: EventRecord[];
  analytics: WeeklyAnalyticsResponse | null;
  report: WeeklyReportResponse | null;
  weekOffset: number;
  loadingReport: boolean;
  applyingPlanA: boolean;
  onChangeWeek: (offset: number) => void;
  onGenerateReport: () => void;
  onApplyPlanA: (proposal: CapacityTradeoffProposal) => void;
}

function getLocalDateKey(d = new Date()): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function loadUserMoodMap(username?: string | null): Record<string, MoodKey> {
  if (!username) return {};
  try {
    const raw = localStorage.getItem(`chief_mood_log_${username}`);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, MoodKey>;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function saveUserMoodMap(username: string | null | undefined, map: Record<string, MoodKey>): void {
  if (!username) return;
  try {
    localStorage.setItem(`chief_mood_log_${username}`, JSON.stringify(map));
  } catch {
    // ignore storage errors
  }
}

function friendlyPressureBadge(score: number): { label: string; cls: string; dot: string } {
  if (score >= 78) {
    return { label: "有点紧绷", cls: "bg-rose-50 text-rose-600 border-rose-200", dot: "bg-rose-500" };
  }
  if (score >= 52) {
    return { label: "充实忙碌", cls: "bg-amber-50 text-amber-700 border-amber-200", dot: "bg-amber-500" };
  }
  return { label: "轻松从容", cls: "bg-emerald-50 text-emerald-700 border-emerald-200", dot: "bg-emerald-500" };
}

function insightToneStyle(tone: string): { card: string; badge: string; dot: string; label: string } {
  if (tone === "warning") {
    return {
      card: "border-rose-200/80 bg-rose-50/60",
      badge: "bg-rose-100 text-rose-700",
      dot: "bg-rose-500",
      label: "减负提醒",
    };
  }
  if (tone === "positive") {
    return {
      card: "border-emerald-200/80 bg-emerald-50/60",
      badge: "bg-emerald-100 text-emerald-700",
      dot: "bg-emerald-500",
      label: "做得不错",
    };
  }
  return {
    card: "border-blue-100 bg-blue-50/55",
    badge: "bg-blue-100/90 text-[#2563EB]",
    dot: "bg-[#2563EB]",
    label: "节奏建议",
  };
}

export function UserAnalyticsTab({
  username,
  events = [],
  analytics,
  report,
  weekOffset,
  loadingReport,
  applyingPlanA,
  onChangeWeek,
  onGenerateReport,
  onApplyPlanA,
}: UserAnalyticsTabProps) {
  const [viewMode, setViewMode] = useState<AnalyticsViewMode>("overview");
  const [chartStyle, setChartStyle] = useState<ChartStyleMode>("wave");
  const [selectedDayIdx, setSelectedDayIdx] = useState<number>(0);
  const [moodMap, setMoodMap] = useState<Record<string, MoodKey>>(() => loadUserMoodMap(username));
  const [showReportModal, setShowReportModal] = useState(false);
  const [copied, setCopied] = useState(false);

  const todayKey = getLocalDateKey();
  const wb = analytics?.wellbeing ?? null;

  useEffect(() => {
    setMoodMap(loadUserMoodMap(username));
  }, [username]);

  const days = analytics?.days ?? [];

  // 默认选中今天（或最忙的一天）
  useEffect(() => {
    if (days.length === 0) return;
    const todayIdx = days.findIndex((d) => d.is_today);
    if (todayIdx >= 0) {
      setSelectedDayIdx(todayIdx);
      return;
    }
    let busiest = 0;
    days.forEach((d, idx) => {
      if (d.load_ratio > days[busiest].load_ratio) busiest = idx;
    });
    setSelectedDayIdx(busiest);
  }, [days]);

  const weekDateSet = useMemo(() => new Set(days.map((d) => d.date)), [days]);

  const weekEvents = useMemo(() => {
    if (weekDateSet.size === 0) return events;
    return events.filter((ev) => {
      if (!ev.start_time) return false;
      const dk = ev.start_time.slice(0, 10);
      return weekDateSet.has(dk);
    });
  }, [events, weekDateSet]);

  const dayEventsMap = useMemo(() => {
    const map: Record<string, EventRecord[]> = {};
    for (const ev of weekEvents) {
      if (!ev.start_time) continue;
      const dk = ev.start_time.slice(0, 10);
      if (!map[dk]) map[dk] = [];
      map[dk].push(ev);
    }
    return map;
  }, [weekEvents]);

  // 7 天「压力 × 情绪元气」序列：优先使用后端真实压力/情绪分，叠加用户当日心情打卡
  const wellnessPoints: DayWellnessPoint[] = useMemo(() => {
    return days.map((day, idx) => {
      const loadPct = Math.round(day.load_ratio * 100);
      const dayEvs = dayEventsMap[day.date] ?? [];
      const highCount =
        typeof day.high_priority_count === "number"
          ? day.high_priority_count
          : dayEvs.filter((e) => e.authority_level === "high" || e.is_hard_ddl).length;
      const doneCount =
        typeof day.completed_count === "number"
          ? day.completed_count
          : dayEvs.filter((e) => e.status === "done").length;

      let stressScore: number;
      if (typeof day.stress_score === "number" && (day.stress_score > 0 || day.event_count === 0)) {
        stressScore = Math.max(0, Math.min(100, Math.round(day.stress_score)));
      } else {
        const prevBusy = idx > 0 && days[idx - 1].load_ratio >= 0.85 ? 8 : 0;
        const rawStress = Math.round(
          Math.min(100, loadPct * 0.72 + highCount * 11 + (day.event_count >= 4 ? 8 : 0) + prevBusy)
        );
        stressScore = day.event_count === 0 ? 12 : Math.max(16, rawStress);
      }

      // 情绪/元气指数：若用户当天已做心情打卡则优先融入，否则取后端 wellbeing 情绪分
      const userMoodKey = moodMap[day.date] ?? null;
      const userMoodObj = MOOD_OPTIONS.find((m) => m.key === userMoodKey);
      let moodScore: number;
      if (userMoodObj) {
        moodScore = userMoodObj.score;
      } else if (typeof day.mood_score === "number") {
        moodScore = Math.max(0, Math.min(100, Math.round(day.mood_score)));
      } else {
        const completionBonus = dayEvs.length > 0 ? Math.round((doneCount / dayEvs.length) * 14) : 4;
        const overloadPenalty = loadPct > 100 ? Math.round((loadPct - 100) * 0.65) : 0;
        const baseMood = loadPct === 0 ? 78 : loadPct <= 80 ? 84 : 74;
        moodScore = Math.max(28, Math.min(96, baseMood + completionBonus - overloadPenalty));
      }

      return {
        date: day.date,
        weekdayShort: day.weekday_label.replace("周", ""),
        weekdayLabel: day.weekday_label,
        isToday: day.is_today,
        loadPct,
        scheduledHours: Math.round((day.scheduled_minutes / 60) * 10) / 10,
        eventCount: day.event_count,
        stressScore,
        moodScore,
        moodKey: userMoodKey,
        status: day.status,
        dayRaw: day,
      };
    });
  }, [days, dayEventsMap, moodMap]);

  const totalScheduledMinutes = useMemo(
    () => days.reduce((acc, d) => acc + d.scheduled_minutes, 0),
    [days]
  );
  const totalHoursStr = (totalScheduledMinutes / 60).toFixed(1);

  const fallbackCompletedInWeek = useMemo(
    () => weekEvents.filter((e) => e.status === "done").length,
    [weekEvents]
  );
  const completedInWeek = wb?.completed_count ?? fallbackCompletedInWeek;
  const totalWeekEvents = wb?.total_week_events ?? weekEvents.length;
  const completionRate =
    wb !== null
      ? Math.round(wb.completion_rate * 100)
      : totalWeekEvents > 0
      ? Math.round((completedInWeek / totalWeekEvents) * 100)
      : 0;

  const avgStress = useMemo(() => {
    if (wb) return Math.round(wb.overall_stress_score);
    if (wellnessPoints.length === 0) return 24;
    return Math.round(
      wellnessPoints.reduce((acc, p) => acc + p.stressScore, 0) / wellnessPoints.length
    );
  }, [wb, wellnessPoints]);

  const todayMoodKey = moodMap[todayKey] ?? null;
  const todayMoodObj = MOOD_OPTIONS.find((m) => m.key === todayMoodKey) ?? null;

  const avgMood = useMemo(() => {
    if (todayMoodObj && wellnessPoints.some((p) => p.isToday)) {
      return Math.round(
        wellnessPoints.reduce((acc, p) => acc + p.moodScore, 0) / wellnessPoints.length
      );
    }
    if (wb) return Math.round(wb.overall_mood_score);
    if (wellnessPoints.length === 0) return 80;
    return Math.round(
      wellnessPoints.reduce((acc, p) => acc + p.moodScore, 0) / wellnessPoints.length
    );
  }, [wb, wellnessPoints, todayMoodObj]);

  const cal = analytics?.duration_calibration;
  const biasPct = cal ? Math.round(cal.avg_bias_ratio * 100) : 0;
  const overloadedDay = days.find((d) => d.overload_proposal !== null) ?? null;

  // 综合「本周元气平衡分」（优先采用后端 wellness_score）
  const balanceScore = useMemo(() => {
    if (wb) {
      if (!todayMoodObj) return Math.round(wb.wellness_score);
      const moodDelta = Math.round((avgMood - wb.overall_mood_score) * 0.23);
      return Math.max(25, Math.min(99, Math.round(wb.wellness_score + moodDelta)));
    }
    const overloadPenalty = (analytics?.overloaded_days_count ?? 0) * 12;
    const accuracyBonus = cal && cal.sample_count > 0 ? Math.max(0, 12 - Math.abs(biasPct) * 0.25) : 8;
    const raw = avgMood * 0.58 + (100 - avgStress) * 0.34 + accuracyBonus - overloadPenalty;
    return Math.max(25, Math.min(98, Math.round(raw)));
  }, [wb, todayMoodObj, avgMood, analytics?.overloaded_days_count, avgStress, biasPct, cal]);

  const balanceWord =
    balanceScore >= 80
      ? "松弛在线"
      : balanceScore >= 64
      ? "平稳充实"
      : balanceScore >= 48
      ? "有点偏忙"
      : "需要减负";

  const heroFriendlySummary = useMemo(() => {
    if (wb?.headline_summary) return wb.headline_summary;
    if (overloadedDay?.overload_proposal) {
      return `${overloadedDay.weekday_label}排得有点满（多出约 ${overloadedDay.overload_proposal.overtime_hours} 小时），建议把不着急的事往后挪一挪，别把自己逼太紧。`;
    }
    if (avgStress >= 68) {
      return "这周节奏偏紧凑，记得每天午后留出 15 分钟彻底离开屏幕喘口气。";
    }
    if (totalWeekEvents === 0) {
      return "这周目前还很清爽，有新计划随时在聊天里告诉我，我来帮你把控节奏。";
    }
    return "这周安排张弛有度，既有推进重点也有呼吸空间，保持这个舒服的节奏就很好。";
  }, [wb, overloadedDay, avgStress, totalWeekEvents]);

  // 五维个人状态雷达数据（优先采用后端 radar）
  const radarDimensions: RadarDimension[] = useMemo(() => {
    if (wb && wb.radar.length > 0) {
      return wb.radar.map((item) => ({
        label: item.label,
        value: item.score,
        hint: item.hint,
      }));
    }
    const energyHeadroom = Math.max(20, Math.min(98, 100 - Math.round(avgStress * 0.75)));
    const execution =
      totalWeekEvents > 0 ? Math.max(35, Math.min(98, 35 + Math.round(completionRate * 0.63))) : 72;
    const timeAccuracy =
      cal && cal.sample_count > 0 ? Math.max(28, Math.min(96, 94 - Math.abs(biasPct))) : 75;
    const highRatio =
      weekEvents.length > 0
        ? weekEvents.filter((e) => e.authority_level === "high" || e.is_hard_ddl).length / weekEvents.length
        : 0.3;
    const focusScore = Math.max(38, Math.min(96, Math.round(62 + Math.min(highRatio, 0.5) * 68)));
    const loadVariance =
      wellnessPoints.length > 1
        ? wellnessPoints.reduce((acc, p) => acc + Math.abs(p.loadPct - 55), 0) / wellnessPoints.length
        : 15;
    const steadiness = Math.max(30, Math.min(96, Math.round(95 - loadVariance * 0.65)));

    return [
      { label: "精力余量", value: energyHeadroom, hint: "压力越轻余量越足" },
      { label: "完成推进", value: execution, hint: "本周事项完成度" },
      { label: "时间准头", value: timeAccuracy, hint: "计划与实际耗时吻合度" },
      { label: "重点聚焦", value: focusScore, hint: "花在关键大事上的精力" },
      { label: "节奏平稳", value: steadiness, hint: "每天忙闲是否均匀" },
    ];
  }, [wb, avgStress, biasPct, cal, completionRate, totalWeekEvents, weekEvents, wellnessPoints]);

  // 时间分布甜甜圈（优先采用后端 category_breakdown）
  const donutSlices: DonutSlice[] = useMemo(() => {
    if (wb && wb.category_breakdown.length > 0) {
      return wb.category_breakdown.map((item) => ({
        label: item.label,
        minutes: item.minutes,
        count: item.count,
        color: item.color,
      }));
    }
    let highMin = 0;
    let highCnt = 0;
    let medMin = 0;
    let medCnt = 0;
    let lowMin = 0;
    let lowCnt = 0;
    for (const ev of weekEvents) {
      const m = ev.estimated_minutes || 60;
      if (ev.authority_level === "high" || ev.is_hard_ddl) {
        highMin += m;
        highCnt += 1;
      } else if (ev.authority_level === "low") {
        lowMin += m;
        lowCnt += 1;
      } else {
        medMin += m;
        medCnt += 1;
      }
    }
    return [
      { label: "重点大事", minutes: highMin, count: highCnt, color: "#F43F5E" },
      { label: "日常推进", minutes: medMin, count: medCnt, color: "#2563EB" },
      { label: "轻松杂事", minutes: lowMin, count: lowCnt, color: "#10B981" },
    ];
  }, [wb, weekEvents]);

  const donutTotalHours = useMemo(() => {
    const mins = donutSlices.reduce((acc, s) => acc + s.minutes, 0);
    return mins > 0 ? (mins / 60).toFixed(1) : totalHoursStr;
  }, [donutSlices, totalHoursStr]);

  // 黄金专注时段分布（优先采用后端 time_slots）
  const timeOfDayStats = useMemo(() => {
    if (wb && wb.time_slots.length > 0) {
      const metaFor = (key: string) => {
        if (key === "morning") return { icon: Sunrise, bar: "from-amber-400 to-orange-400" };
        if (key === "afternoon") return { icon: Sun, bar: "from-blue-500 to-cyan-400" };
        return { icon: Moon, bar: "from-indigo-500 to-violet-500" };
      };
      const items = wb.time_slots.map((slot) => {
        const meta = metaFor(slot.key);
        return {
          label: slot.label,
          count: slot.count,
          pct: Math.round(slot.ratio * 100),
          icon: meta.icon,
          bar: meta.bar,
        };
      });
      const total = wb.time_slots.reduce((acc, s) => acc + s.count, 0);
      return {
        items,
        peak: wb.peak_time_slot || "上午",
        total,
      };
    }

    let morning = 0;
    let afternoon = 0;
    let evening = 0;
    for (const ev of weekEvents) {
      if (!ev.start_time) continue;
      const h = new Date(ev.start_time).getHours();
      if (Number.isNaN(h)) continue;
      if (h < 12) morning += 1;
      else if (h < 18) afternoon += 1;
      else evening += 1;
    }
    const maxCnt = Math.max(morning, afternoon, evening, 1);
    const peak =
      morning >= afternoon && morning >= evening
        ? "上午"
        : afternoon >= evening
        ? "下午"
        : "晚上";
    return {
      items: [
        { label: "上午（06~12点）", count: morning, pct: Math.round((morning / maxCnt) * 100), icon: Sunrise, bar: "from-amber-400 to-orange-400" },
        { label: "下午（12~18点）", count: afternoon, pct: Math.round((afternoon / maxCnt) * 100), icon: Sun, bar: "from-blue-500 to-cyan-400" },
        { label: "晚上（18点以后）", count: evening, pct: Math.round((evening / maxCnt) * 100), icon: Moon, bar: "from-indigo-500 to-violet-500" },
      ],
      peak,
      total: morning + afternoon + evening,
    };
  }, [wb, weekEvents]);

  // 贴心生活化洞察列表（优先采用后端 smart_insights）
  const smartInsights: SmartInsightItem[] = useMemo(() => {
    if (wb && wb.smart_insights.length > 0) return wb.smart_insights;
    return [
      {
        tone: (analytics?.overloaded_days_count ?? 0) > 0 ? "warning" : "positive",
        title: (analytics?.overloaded_days_count ?? 0) > 0 ? "这周有几天排太满啦" : "整体节奏挺舒服",
        detail: heroFriendlySummary,
      },
    ];
  }, [wb, analytics?.overloaded_days_count, heroFriendlySummary]);

  const activePoint = wellnessPoints[selectedDayIdx] ?? wellnessPoints[0] ?? null;

  const handleSelectTodayMood = (key: MoodKey) => {
    const next = { ...moodMap, [todayKey]: key };
    setMoodMap(next);
    saveUserMoodMap(username, next);
  };

  const handleCopy = async () => {
    if (!report) return;
    try {
      await navigator.clipboard.writeText(report.report_markdown);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      alert("当前环境不支持自动复制，请长按手动复制。");
    }
  };

  const maxDur = Math.max(cal?.avg_estimated_minutes ?? 60, cal?.avg_actual_minutes ?? 60, 1);
  const friendlyPacingCopy = useMemo(() => {
    if (!cal || cal.sample_count === 0) {
      return "每次做完一件事顺手点一下「复盘」记下真实用时，过几天我就能摸清你的做事节奏啦。";
    }
    if (biasPct > 15) {
      return `你做事比计划平均多花约 ${biasPct}% 的时间，不是效率低，只是事情往往比想的更细碎——以后排日程建议多留一点缓冲，会轻松很多。`;
    }
    if (biasPct < -10) {
      return `你执行力很强！实际完成比预计还快了约 ${Math.abs(biasPct)}%，可以放心把留白时间用来休息或攻克难题。`;
    }
    return "你对时间的掌控非常准！计划和实际耗时几乎严丝合缝，继续保持这份从容。";
  }, [cal, biasPct]);

  const pressureBadge = friendlyPressureBadge(avgStress);
  const heroMoodLabel = todayMoodObj
    ? `${todayMoodObj.emoji} ${todayMoodObj.label}`
    : wb?.mood_weather
    ? `${wb.mood_emoji || "🌿"} ${wb.mood_weather}`
    : avgMood >= 75
    ? "🌿 挺稳的"
    : "☕ 偏累";

  const viewTabs: Array<{ key: AnalyticsViewMode; label: string; icon: typeof Sparkles }> = [
    { key: "overview", label: "综合总览", icon: Sparkles },
    { key: "wellness", label: "压力与情绪", icon: Heart },
    { key: "rhythm", label: "时间节奏", icon: Clock },
    { key: "report", label: "本周总结", icon: FileText },
  ];

  return (
    <div className="flex h-full flex-col bg-gradient-to-b from-[#F4F7FC] via-[#F7F8FA] to-[#F2F5FA]">
      {/* 顶栏：标题 + 周次切换（自动避开 iOS 灵动岛与状态栏） */}
      <header className="pt-safe-top shrink-0 border-b border-slate-200/70 bg-white/92 backdrop-blur-xl">
        <div className="flex items-center justify-between px-4 py-2.5">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#0F172A] to-[#2563EB] text-white shadow-sm">
            <Activity className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-[16px] font-bold tracking-tight text-[#0F172A]">智能洞察</h1>
            <p className="text-[10px] text-[#64748B]">
              {analytics ? `${analytics.week_start.slice(5)} ~ ${analytics.week_end.slice(5)}` : "读取本周数据中..."}
            </p>
          </div>
        </div>

        <div className="flex items-center rounded-full border border-slate-200/90 bg-slate-100/80 p-0.5 text-[11px] font-medium">
          {[
            { val: -1, label: "上周" },
            { val: 0, label: "本周" },
            { val: 1, label: "下周" },
          ].map((opt) => (
            <button
              key={opt.val}
              type="button"
              onClick={() => onChangeWeek(opt.val)}
              className={`rounded-full px-2.5 py-1 transition ${
                weekOffset === opt.val
                  ? "bg-white text-[#2563EB] shadow-sm"
                  : "text-[#64748B] hover:text-[#0F172A]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
        </div>
      </header>

      {/* 多视角细分导航条（选择面更丰富） */}
      <div className="shrink-0 border-b border-slate-200/60 bg-white/75 px-4 py-2 backdrop-blur-md">
        <div className="no-scrollbar flex items-center gap-1.5 overflow-x-auto">
          {viewTabs.map(({ key, label, icon: Icon }) => {
            const active = viewMode === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setViewMode(key)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition-all ${
                  active
                    ? "bg-[#0F172A] text-white shadow-sm"
                    : "bg-slate-100/90 text-[#475569] hover:bg-slate-200/70"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{label}</span>
              </button>
            );
          })}
        </div>
      </div>

      <main className="scroll-area-touch flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {/* ================= 视角 1：综合总览 ================= */}
        {viewMode === "overview" && (
          <>
            {/* 深色极光 AI 元气仪表盘 */}
            <section className="animate-chat-in relative overflow-hidden rounded-3xl bg-gradient-to-br from-[#0F172A] via-[#1E293B] to-[#1D4ED8] p-4 text-white shadow-[0_14px_34px_rgba(15,23,42,0.18)]">
              <div className="pointer-events-none absolute -right-12 -top-12 h-36 w-36 rounded-full bg-cyan-400/20 blur-3xl" />
              <div className="pointer-events-none absolute -bottom-12 left-8 h-32 w-32 rounded-full bg-indigo-400/20 blur-3xl" />

              <div className="relative flex items-center gap-4">
                <BalanceRingGauge score={balanceScore} label={balanceWord} />
                <div className="min-w-0 flex-1">
                  <div className="inline-flex items-center gap-1 rounded-full bg-white/10 px-2.5 py-0.5 text-[10px] font-medium text-blue-100 backdrop-blur-sm">
                    <Sparkles className="h-3 w-3 text-cyan-300" />
                    <span>AI 本周状态体检{wb?.stress_level ? ` · 压力${wb.stress_level}` : ""}</span>
                  </div>
                  <p className="mt-2 text-xs leading-relaxed text-slate-100/95">
                    {heroFriendlySummary}
                  </p>
                </div>
              </div>

              <div className="relative mt-4 grid grid-cols-3 gap-2">
                <div className="rounded-2xl bg-white/10 px-3 py-2 backdrop-blur-sm">
                  <div className="text-[10px] text-blue-100/75">本周共忙</div>
                  <div className="mt-0.5 font-mono text-sm font-bold text-white">
                    {totalHoursStr} 小时
                  </div>
                </div>
                <div className="rounded-2xl bg-white/10 px-3 py-2 backdrop-blur-sm">
                  <div className="text-[10px] text-blue-100/75">已完成</div>
                  <div className="mt-0.5 font-mono text-sm font-bold text-emerald-300">
                    {completedInWeek}/{totalWeekEvents} 项
                  </div>
                </div>
                <div className="rounded-2xl bg-white/10 px-3 py-2 backdrop-blur-sm">
                  <div className="text-[10px] text-blue-100/75">整体心情</div>
                  <div className="mt-0.5 truncate text-xs font-bold text-cyan-200">
                    {heroMoodLabel}
                  </div>
                </div>
              </div>
            </section>

            {/* 7天「压力 × 心情元气」交互图表（支持曲线/柱状切换 + 点选每天看解读） */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-[15px] font-bold text-[#0F172A]">这周忙不忙 · 压力与元气</h2>
                  <p className="mt-0.5 text-[11px] text-[#64748B]">
                    点任意一天查看明细，红线看压力，蓝线看元气
                  </p>
                </div>
                <div className="flex items-center rounded-full bg-slate-100 p-0.5 text-[10px] font-medium">
                  <button
                    type="button"
                    onClick={() => setChartStyle("wave")}
                    className={`rounded-full px-2 py-1 transition ${
                      chartStyle === "wave" ? "bg-white text-[#2563EB] shadow-sm" : "text-[#64748B]"
                    }`}
                  >
                    曲线
                  </button>
                  <button
                    type="button"
                    onClick={() => setChartStyle("bar")}
                    className={`rounded-full px-2 py-1 transition ${
                      chartStyle === "bar" ? "bg-white text-[#2563EB] shadow-sm" : "text-[#64748B]"
                    }`}
                  >
                    柱图
                  </button>
                </div>
              </div>

              <div className="mt-3">
                {chartStyle === "wave" ? (
                  <StressMoodWaveChart
                    points={wellnessPoints}
                    selectedIdx={selectedDayIdx}
                    onSelect={setSelectedDayIdx}
                  />
                ) : (
                  <div className="grid h-36 grid-cols-7 items-end gap-2 pt-3">
                    {wellnessPoints.map((pt, idx) => {
                      const selected = idx === selectedDayIdx;
                      const heightPct = Math.max(12, Math.min(100, Math.round((pt.loadPct / 125) * 100)));
                      const barGrad =
                        pt.status === "overloaded"
                          ? "from-rose-500 to-pink-400"
                          : pt.status === "warning"
                          ? "from-amber-400 to-orange-400"
                          : "from-[#2563EB] to-cyan-400";
                      return (
                        <button
                          key={pt.date}
                          type="button"
                          onClick={() => setSelectedDayIdx(idx)}
                          className="flex h-full flex-col items-center justify-end gap-1.5"
                        >
                          <span
                            className={`font-mono text-[10px] font-semibold ${
                              selected ? "text-[#0F172A]" : "text-[#94A3B8]"
                            }`}
                          >
                            {pt.scheduledHours}h
                          </span>
                          <div
                            className={`w-full max-w-[26px] rounded-xl bg-gradient-to-t transition-all duration-300 ${barGrad} ${
                              selected ? "ring-2 ring-blue-500/40 ring-offset-1" : "opacity-80 hover:opacity-100"
                            }`}
                            style={{ height: `${heightPct}%` }}
                          />
                          <span
                            className={`text-[10px] ${
                              selected
                                ? "font-bold text-[#0F172A]"
                                : pt.isToday
                                ? "font-semibold text-[#2563EB]"
                                : "text-[#64748B]"
                            }`}
                          >
                            {pt.isToday ? "今天" : pt.weekdayShort}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* 选中当天的亲民解读卡片 */}
              {activePoint && (
                <div className="mt-3 rounded-2xl border border-slate-100 bg-[#F8FAFC] p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-[#0F172A]">
                      {activePoint.isToday ? "今天" : activePoint.weekdayLabel}（{activePoint.date.slice(5)}）
                      {activePoint.dayRaw.mood_label ? ` · ${activePoint.dayRaw.mood_label}` : ""}
                    </span>
                    <div className="flex items-center gap-2 text-[11px]">
                      <span className="font-medium text-rose-600">压力 {activePoint.stressScore}</span>
                      <span className="text-slate-300">|</span>
                      <span className="font-medium text-[#2563EB]">元气 {activePoint.moodScore}</span>
                    </div>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-[#475569]">
                    {activePoint.eventCount === 0
                      ? "这一天目前空着，适合好好放松、睡个好觉，或者用来做自己喜欢的事。"
                      : activePoint.status === "overloaded"
                      ? `排了 ${activePoint.eventCount} 件事（约 ${activePoint.scheduledHours} 小时），明显排太满啦，建议把不急的小事挪一天。`
                      : `共安排 ${activePoint.eventCount} 件事（约 ${activePoint.scheduledHours} 小时），忙碌程度约 ${activePoint.loadPct}%，节奏把握得不错。`}
                  </p>
                </div>
              )}

              {overloadedDay?.overload_proposal &&
                overloadedDay.overload_proposal.plan_a_defer_items.length > 0 && (
                  <div className="mt-3 flex items-center justify-between gap-2 rounded-2xl border border-rose-200/80 bg-rose-50/70 px-3 py-2.5 text-xs">
                    <div className="flex items-center gap-1.5 text-rose-900">
                      <Flame className="h-4 w-4 shrink-0 text-rose-500" />
                      <span>
                        {overloadedDay.weekday_label}太满啦，可一键顺延{" "}
                        {overloadedDay.overload_proposal.plan_a_defer_items.length} 件不急的事
                      </span>
                    </div>
                    <button
                      type="button"
                      disabled={applyingPlanA}
                      onClick={() => onApplyPlanA(overloadedDay.overload_proposal!)}
                      className="inline-flex shrink-0 items-center rounded-full bg-rose-600 px-3 py-1 text-[11px] font-semibold text-white transition hover:bg-rose-700 disabled:opacity-50"
                    >
                      {applyingPlanA ? "挪动中..." : "帮我减负"}
                      <ChevronRight className="h-3 w-3" />
                    </button>
                  </div>
                )}
            </section>

            {/* 五维个人状态雷达图 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Radar className="h-4 w-4 text-[#4F46E5]" />
                  <h2 className="text-[15px] font-bold text-[#0F172A]">五维状态画像</h2>
                </div>
                <button
                  type="button"
                  onClick={() => setViewMode("wellness")}
                  className="inline-flex items-center text-[11px] font-medium text-[#2563EB] hover:underline"
                >
                  看情绪与压力
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="mt-2">
                <WellnessRadarChart dimensions={radarDimensions} />
              </div>
              <div className="mt-1 grid grid-cols-2 gap-1.5 text-[10px] text-[#64748B]">
                {radarDimensions.map((d) => (
                  <div
                    key={d.label}
                    className="flex flex-col rounded-xl bg-[#F8FAFC] px-2.5 py-2"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium text-[#334155]">{d.label}</span>
                      <span className="font-mono font-semibold text-[#2563EB]">{Math.round(d.value)} 分</span>
                    </div>
                    <span className="mt-0.5 truncate text-[9px] text-[#94A3B8]">{d.hint}</span>
                  </div>
                ))}
              </div>
            </section>

            {/* AI 贴心生活化洞察列表 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center gap-1.5">
                <Lightbulb className="h-4 w-4 text-amber-500" />
                <h2 className="text-[15px] font-bold text-[#0F172A]">AI 贴心小提示</h2>
              </div>
              <div className="mt-3 space-y-2.5">
                {smartInsights.map((item, idx) => {
                  const style = insightToneStyle(item.tone);
                  return (
                    <div
                      key={`${item.title}-${idx}`}
                      className={`rounded-2xl border p-3 text-xs ${style.card}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 font-semibold text-[#0F172A]">
                          <span className={`h-2 w-2 shrink-0 rounded-full ${style.dot}`} />
                          <span>{item.title}</span>
                        </div>
                        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${style.badge}`}>
                          {style.label}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] leading-relaxed text-[#475569]">{item.detail}</p>
                    </div>
                  );
                })}
              </div>
            </section>
          </>
        )}

        {/* ================= 视角 2：压力与情绪 ================= */}
        {viewMode === "wellness" && (
          <>
            {/* 今日心情微打卡（按账号隔离存 localStorage，实时联动曲线） */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-[15px] font-bold text-[#0F172A]">今天感觉怎么样？</h2>
                  <p className="mt-0.5 text-[11px] text-[#64748B]">
                    点一下记录此刻心情，图表和建议会立刻跟着懂你
                  </p>
                </div>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${pressureBadge.cls}`}
                >
                  <span className={`h-1.5 w-1.5 rounded-full ${pressureBadge.dot}`} />
                  {pressureBadge.label}
                </span>
              </div>

              <div className="mt-3.5 grid grid-cols-5 gap-1.5">
                {MOOD_OPTIONS.map((m) => {
                  const selected = todayMoodKey === m.key;
                  return (
                    <button
                      key={m.key}
                      type="button"
                      onClick={() => handleSelectTodayMood(m.key)}
                      className={`flex flex-col items-center rounded-2xl border px-1 py-2.5 text-center transition-all active:scale-95 ${
                        selected
                          ? `${m.bg} shadow-sm ring-2 ring-blue-500/20`
                          : "border-slate-200/80 bg-[#F8FAFC] text-[#475569] hover:bg-white"
                      }`}
                    >
                      <span className="text-lg leading-none">{m.emoji}</span>
                      <span className="mt-1.5 text-[10px] font-medium">{m.label}</span>
                    </button>
                  );
                })}
              </div>

              <div className="mt-3 rounded-2xl bg-gradient-to-r from-blue-50/80 to-indigo-50/70 px-3.5 py-2.5 text-xs leading-relaxed text-[#1E3A8A]">
                <span className="font-semibold">助手悄悄话：</span>
                {todayMoodObj
                  ? todayMoodObj.tip
                  : "选一个最贴近今天状态的表情吧，我会结合你的日程负荷给你更贴心的节奏提醒。"}
              </div>
            </section>

            {/* 本周 7 天情绪气象站 + 压力曲线 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="mb-2 flex items-center justify-between">
                <h2 className="text-[15px] font-bold text-[#0F172A]">本周情绪与压力走势</h2>
                <span className="text-[11px] text-[#64748B]">均压 {avgStress} · 均元气 {avgMood}</span>
              </div>

              <StressMoodWaveChart
                points={wellnessPoints}
                selectedIdx={selectedDayIdx}
                onSelect={setSelectedDayIdx}
              />

              {/* 7天情绪晴雨表情行 */}
              <div className="mt-3 grid grid-cols-7 gap-1 border-t border-slate-100 pt-3 text-center">
                {wellnessPoints.map((pt, idx) => {
                  const moodObj = MOOD_OPTIONS.find((m) => m.key === pt.moodKey);
                  const fallbackEmoji =
                    pt.stressScore >= 75 ? "🥵" : pt.stressScore >= 50 ? "🙂" : "😌";
                  return (
                    <button
                      key={pt.date}
                      type="button"
                      onClick={() => setSelectedDayIdx(idx)}
                      className={`flex flex-col items-center rounded-xl py-1.5 transition ${
                        idx === selectedDayIdx ? "bg-blue-50/90" : "hover:bg-slate-50"
                      }`}
                    >
                      <span className="text-base leading-none">{moodObj?.emoji ?? fallbackEmoji}</span>
                      <span className="mt-1 text-[9px] text-[#64748B]">
                        {moodObj ? moodObj.label.slice(0, 2) : pt.dayRaw.mood_label?.slice(0, 2) || (pt.stressScore >= 75 ? "偏紧" : "平稳")}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>

            {/* 压力来源大白话诊断 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <h2 className="text-[15px] font-bold text-[#0F172A]">压力都从哪儿来？</h2>
              <div className="mt-3 space-y-2.5 text-xs">
                <div className="flex items-center justify-between rounded-2xl bg-[#F8FAFC] px-3.5 py-2.5">
                  <span className="text-[#475569]">排得太满的天数</span>
                  <span
                    className={`font-semibold ${
                      (analytics?.overloaded_days_count ?? 0) > 0 ? "text-rose-600" : "text-emerald-600"
                    }`}
                  >
                    {(analytics?.overloaded_days_count ?? 0) > 0
                      ? `${analytics?.overloaded_days_count} 天需要减负`
                      : "0 天（控制得很好）"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-2xl bg-[#F8FAFC] px-3.5 py-2.5">
                  <span className="text-[#475569]">重点大事密度</span>
                  <span className="font-semibold text-[#0F172A]">
                    {donutSlices[0] ? `${donutSlices[0].count} 件关键大事（约 ${(donutSlices[0].minutes / 60).toFixed(1)}h）` : "暂无重点大事"}
                  </span>
                </div>
                <div className="flex items-center justify-between rounded-2xl bg-[#F8FAFC] px-3.5 py-2.5">
                  <span className="text-[#475569]">最容易累的时段</span>
                  <span className="font-semibold text-[#2563EB]">
                    {timeOfDayStats.total > 0 ? `${timeOfDayStats.peak}事情最集中` : "暂无明显扎堆"}
                  </span>
                </div>
                {(wb?.blocked_count ?? 0) > 0 && (
                  <div className="flex items-center justify-between rounded-2xl bg-amber-50/70 px-3.5 py-2.5">
                    <span className="text-amber-800">卡住未推进的事</span>
                    <span className="font-semibold text-amber-700">{wb?.blocked_count} 件需要破局</span>
                  </div>
                )}
              </div>
            </section>
          </>
        )}

        {/* ================= 视角 3：时间节奏 ================= */}
        {viewMode === "rhythm" && (
          <>
            {/* 时间去哪儿了 · 环形分布 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center gap-1.5">
                <BarChart3 className="h-4 w-4 text-[#2563EB]" />
                <h2 className="text-[15px] font-bold text-[#0F172A]">时间都花在哪儿了</h2>
              </div>

              <div className="mt-3.5 flex items-center gap-4">
                <TimeDistributionDonut slices={donutSlices} totalHours={donutTotalHours} />
                <div className="flex-1 space-y-2.5 text-xs">
                  {donutSlices.map((s) => (
                    <div key={s.label} className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: s.color }}
                        />
                        <span className="font-medium text-[#334155]">{s.label}</span>
                      </div>
                      <span className="font-mono text-[11px] text-[#64748B]">
                        {s.count} 项 · {(s.minutes / 60).toFixed(1)}h
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            {/* 黄金专注时段 */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <h2 className="text-[15px] font-bold text-[#0F172A]">你最常在什么时候发力</h2>
              <p className="mt-0.5 text-[11px] text-[#64748B]">
                {timeOfDayStats.total > 0
                  ? `你的安排最集中在${timeOfDayStats.peak}，可以把最烧脑的任务放进这个黄金时段`
                  : "排入带时间的日程后，这里会自动发现你的高效黄金时段"}
              </p>

              <div className="mt-3.5 space-y-3 text-xs">
                {timeOfDayStats.items.map((slot) => {
                  const Icon = slot.icon;
                  return (
                    <div key={slot.label} className="space-y-1">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="inline-flex items-center gap-1.5 font-medium text-[#334155]">
                          <Icon className="h-3.5 w-3.5 text-[#64748B]" />
                          {slot.label}
                        </span>
                        <span className="font-mono font-semibold text-[#0F172A]">
                          {slot.count} 件事
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                        <div
                          className={`h-full rounded-full bg-gradient-to-r transition-all duration-500 ${slot.bar}`}
                          style={{ width: `${slot.count > 0 ? Math.max(10, slot.pct) : 4}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* 你的时间准头（亲民版工时校准） */}
            <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
              <div className="flex items-center justify-between">
                <h2 className="text-[15px] font-bold text-[#0F172A]">你的时间准头</h2>
                <span className="rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-[#2563EB]">
                  {cal?.sample_count ? `基于 ${cal.sample_count} 次复盘` : "等待复盘样本"}
                </span>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2.5">
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <div className="text-[11px] text-[#64748B]">实际比预计</div>
                  <div className="mt-1 font-mono text-xl font-bold text-amber-500">
                    {biasPct > 0 ? `多花 ${biasPct}%` : biasPct < 0 ? `快了 ${Math.abs(biasPct)}%` : "刚刚好"}
                  </div>
                </div>
                <div className="rounded-2xl bg-[#F8FAFC] p-3">
                  <div className="text-[11px] text-[#64748B]">以后排时间建议</div>
                  <div className="mt-1 font-mono text-xl font-bold text-[#2563EB]">
                    ×{cal?.suggested_multiplier ?? 1.0} 倍
                  </div>
                </div>
              </div>

              <div className="mt-3.5 space-y-2 text-xs">
                <div className="flex items-center gap-3">
                  <span className="w-20 shrink-0 text-[11px] text-[#64748B]">
                    原本以为 {Math.round(cal?.avg_estimated_minutes ?? 0)}分
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                    <div
                      className="h-full rounded-full bg-slate-400 transition-all"
                      style={{
                        width: `${Math.max(
                          6,
                          Math.round(((cal?.avg_estimated_minutes ?? 0) / maxDur) * 100)
                        )}%`,
                      }}
                    />
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <span className="w-20 shrink-0 text-[11px] text-[#64748B]">
                    实际花了 {Math.round(cal?.avg_actual_minutes ?? 0)}分
                  </span>
                  <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-amber-400 to-orange-500 transition-all"
                      style={{
                        width: `${Math.max(
                          6,
                          Math.round(((cal?.avg_actual_minutes ?? 0) / maxDur) * 100)
                        )}%`,
                      }}
                    />
                  </div>
                </div>
              </div>

              <p className="mt-3 text-xs leading-relaxed text-[#475569]">{friendlyPacingCopy}</p>

              {cal && cal.samples.length > 0 && (
                <div className="mt-3 space-y-1.5 border-t border-slate-100 pt-3">
                  <div className="text-[11px] font-medium text-[#64748B]">最近复盘明细</div>
                  {cal.samples.slice(0, 3).map((item) => (
                    <div
                      key={item.event_id}
                      className="flex items-center justify-between rounded-xl bg-[#F8FAFC] px-3 py-2 text-[11px]"
                    >
                      <span className="truncate pr-2 font-medium text-[#0F172A]">{item.title}</span>
                      <span
                        className={`shrink-0 font-mono font-semibold ${
                          item.delta_minutes > 0 ? "text-amber-600" : "text-emerald-600"
                        }`}
                      >
                        {item.delta_minutes > 0
                          ? `多用 ${item.delta_minutes}m`
                          : item.delta_minutes < 0
                          ? `省了 ${Math.abs(item.delta_minutes)}m`
                          : "刚好准时"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        {/* ================= 视角 4：本周总结与周报 ================= */}
        {viewMode === "report" && (
          <section className="animate-chat-in rounded-3xl border border-slate-200/80 bg-white/95 p-4 shadow-[0_6px_24px_rgba(15,23,42,0.04)]">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-[15px] font-bold text-[#0F172A]">一键生成本周总结</h2>
                <p className="mt-0.5 text-[11px] text-[#64748B]">
                  自动帮你汇总完成事项、代码提交与下周重点，直接可交周报
                </p>
              </div>
              {report && (
                <button
                  type="button"
                  disabled={loadingReport}
                  onClick={onGenerateReport}
                  title="重新生成"
                  className="rounded-full p-2 text-[#64748B] transition hover:bg-slate-100 hover:text-[#2563EB]"
                >
                  <RefreshCw className={`h-4 w-4 ${loadingReport ? "animate-spin" : ""}`} />
                </button>
              )}
            </div>

            <div className="mt-3.5 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-2xl bg-emerald-50/80 px-2 py-2.5">
                <div className="font-mono text-base font-bold text-emerald-600">
                  {report?.completed_count ?? completedInWeek}
                </div>
                <div className="mt-0.5 text-[10px] text-emerald-700">已完成事项</div>
              </div>
              <div className="rounded-2xl bg-blue-50/80 px-2 py-2.5">
                <div className="font-mono text-base font-bold text-[#2563EB]">
                  {report?.evidence_count ?? 0}
                </div>
                <div className="mt-0.5 text-[10px] text-blue-700">代码与进展</div>
              </div>
              <div className="rounded-2xl bg-violet-50/80 px-2 py-2.5">
                <div className="font-mono text-base font-bold text-violet-600">
                  {report?.next_week_count ?? 0}
                </div>
                <div className="mt-0.5 text-[10px] text-violet-700">下周重点</div>
              </div>
            </div>

            <div className="mt-3.5 rounded-2xl border border-slate-100 bg-[#F8FAFC] p-3.5 text-xs leading-relaxed text-[#475569]">
              {report ? (
                <div className="space-y-1.5">
                  {report.report_markdown
                    .split("\n")
                    .filter((line) => line.trim() && !line.startsWith("# "))
                    .slice(0, 6)
                    .map((line, i) => (
                      <p key={i} className="line-clamp-2">
                        {line.replace(/^##\s*/, "").replace(/\*\*/g, "")}
                      </p>
                    ))}
                </div>
              ) : (
                <div className="space-y-1.5">
                  <p>• 帮你整理本周做完的所有大事与小事</p>
                  <p>• 自动拉取你在 GitHub 上的提交进展</p>
                  <p>• 顺带梳理下周的重点安排与时间建议</p>
                </div>
              )}
            </div>

            <div className="mt-4 flex gap-2">
              {report ? (
                <>
                  <button
                    type="button"
                    onClick={() => setShowReportModal(true)}
                    className="flex-1 rounded-xl border border-slate-200 bg-white py-2.5 text-xs font-semibold text-[#0F172A] transition hover:bg-slate-50"
                  >
                    预览全文
                  </button>
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="flex flex-[1.4] items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-[#2563EB] to-[#4F46E5] py-2.5 text-xs font-semibold text-white shadow-sm transition hover:brightness-110"
                  >
                    {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    {copied ? "已复制周报" : "一键复制周报"}
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  disabled={loadingReport}
                  onClick={onGenerateReport}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-[#2563EB] to-[#4F46E5] py-2.5 text-sm font-semibold text-white shadow-sm transition hover:brightness-110 disabled:opacity-50"
                >
                  {loadingReport ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Sparkles className="h-4 w-4" />
                  )}
                  {loadingReport ? "正在整理你的本周产出..." : "一键帮我写周报"}
                </button>
              )}
            </div>
          </section>
        )}
      </main>

      {showReportModal && report && (
        <div
          className="fixed inset-0 z-30 flex items-end justify-center bg-slate-900/40 backdrop-blur-[2px] sm:items-center sm:p-4"
          onClick={() => setShowReportModal(false)}
        >
          <div
            className="animate-chat-in flex max-h-[82vh] w-full max-w-lg flex-col rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-base font-bold text-[#0F172A]">本周总结全文预览</h3>
              <button
                type="button"
                onClick={() => setShowReportModal(false)}
                className="rounded-full p-1 text-[#64748B] hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <pre className="flex-1 overflow-y-auto whitespace-pre-wrap rounded-2xl bg-[#F8FAFC] p-3.5 font-sans text-xs leading-relaxed text-[#1E293B]">
              {report.report_markdown}
            </pre>
            <button
              type="button"
              onClick={handleCopy}
              className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-[#2563EB] to-[#4F46E5] py-2.5 text-sm font-semibold text-white shadow-sm"
            >
              {copied ? (
                <>
                  <Check className="h-4 w-4" />
                  已复制到剪贴板
                </>
              ) : (
                <>
                  <Copy className="h-4 w-4" />
                  一键复制周报内容
                </>
              )}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
