/**
 * Recharts charts, all derived from real evaluation data passed in as props.
 *
 * Colour rules (validated with the dataviz palette checker against the Warm Ivory
 * surface: lightness band, chroma, colour-blind separation and contrast all pass):
 * series take SERIES[0..3] in this fixed order, never cycled; pass/fail use the
 * reserved status colours and always carry a text label; text never wears a series colour.
 */
import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { CATEGORY_LABEL } from "@/components/evaluation/CaseRow";
import type { EvalCategory, EvaluationSummary } from "@/types/evaluation";

export const SERIES = ["#3A6EA5", "#C47A27", "#0F8C74", "#8C64B8"] as const;
const INK = "#18262D";
const MUTED = "#758187";
const GRID = "#DDDCD3";
const GOOD = "#16734f";
const BAD = "#c2382e";

const axis = { stroke: GRID, tick: { fill: MUTED, fontSize: 11, fontFamily: "DM Mono, monospace" }, tickLine: false };
const pct = (v: number) => `${Math.round(v * 100)}%`;
const iterationLabel = (s: EvaluationSummary) => (s.iteration === 0 ? `Baseline v${s.agent_version}` : `Iter ${s.iteration} v${s.agent_version}`);
const CATEGORY_ORDER: EvalCategory[] = ["answerable", "edge_case", "multi_document", "ambiguous", "out_of_scope"];

function Frame({ title, note, height = 240, children }: { title: string; note?: string; height?: number; children: ReactNode }) {
  return (
    <figure className="min-w-0">
      <figcaption className="mb-2">
        <span className="font-mono text-[10px] tracking-[0.14em] text-muted uppercase">{title}</span>
        {note && <span className="ml-2 text-[12px] text-muted">{note}</span>}
      </figcaption>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">{children as never}</ResponsiveContainer>
      </div>
    </figure>
  );
}

function TooltipBox({ title, rows }: { title: string; rows: [string, string, string?][] }) {
  return (
    <div className="border border-line bg-ivory px-3 py-2 font-mono text-[11px] text-ink shadow-sm">
      <p className="mb-1 text-muted">{title}</p>
      {rows.map(([label, value, color]) => (
        <p key={label} className="flex items-center gap-2">
          {color && <span aria-hidden className="inline-block size-2" style={{ background: color }} />}
          <span className="text-muted">{label}</span> <span className="ml-auto pl-3">{value}</span>
        </p>
      ))}
    </div>
  );
}

/** Pass rate and mean score per evaluated version (same 0–1 scale, one axis), with the target line. */
export function ScoreProgressionChart({ summaries }: { summaries: EvaluationSummary[] }) {
  const target = summaries[0]?.acceptance_pass_rate ?? 0.8;
  const data = summaries.map((s) => ({ name: iterationLabel(s), pass_rate: s.pass_rate, mean: s.mean_score, s }));
  return (
    <Frame title="Score progression" note={`target pass rate ${pct(target)}`}>
      <LineChart data={data} margin={{ top: 22, right: 44, bottom: 4, left: -8 }}>
        <CartesianGrid stroke={GRID} strokeDasharray="0" vertical={false} />
        <XAxis dataKey="name" {...axis} padding={{ left: 28, right: 28 }} />
        <YAxis domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={pct} {...axis} axisLine={false} />
        <ReferenceLine y={target} stroke={INK} strokeDasharray="4 4" strokeOpacity={0.5} />
        <Tooltip cursor={{ stroke: MUTED, strokeDasharray: "3 3" }} content={({ payload }) => {
          const s = payload?.[0]?.payload?.s as EvaluationSummary | undefined;
          return s ? <TooltipBox title={iterationLabel(s)} rows={[
            ["pass rate", `${s.passed}/${s.total} · ${pct(s.pass_rate)}`, SERIES[0]],
            ["mean score", s.mean_score.toFixed(3), SERIES[1]],
          ]} /> : null;
        }} />
        <Legend iconType="plainline" wrapperStyle={{ fontSize: 11, fontFamily: "DM Mono, monospace", color: MUTED }} />
        <Line name="pass rate" dataKey="pass_rate" stroke={SERIES[0]} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, fill: "#F5F1E8" }} isAnimationActive={false}>
          <LabelList dataKey="pass_rate" position="top" formatter={pct} style={{ fill: INK, fontSize: 11, fontFamily: "DM Mono, monospace" }} />
        </Line>
        <Line name="mean score" dataKey="mean" stroke={SERIES[1]} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, fill: "#F5F1E8" }} isAnimationActive={false} />
      </LineChart>
    </Frame>
  );
}

/** Pass rate per evaluation category for one iteration (one series, so no legend). */
export function CategoryPerformanceChart({ summary }: { summary: EvaluationSummary }) {
  const data = CATEGORY_ORDER.filter((c) => summary.by_category[c]).map((c) => {
    const v = summary.by_category[c]!;
    return { name: CATEGORY_LABEL[c], rate: v.total ? v.passed / v.total : 0, ...v };
  });
  return (
    <Frame title="Pass rate by category" note={iterationLabel(summary)} height={44 + data.length * 34}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 56, bottom: 0, left: 8 }} barCategoryGap={6}>
        <XAxis type="number" domain={[0, 1]} tickFormatter={pct} {...axis} />
        <YAxis type="category" dataKey="name" width={104} {...axis} axisLine={false} />
        <Tooltip cursor={{ fill: GRID, fillOpacity: 0.4 }} content={({ payload }) => {
          const p = payload?.[0]?.payload;
          return p ? <TooltipBox title={p.name} rows={[["passed", `${p.passed}/${p.total}`], ["mean score", p.mean_score.toFixed(3)]]} /> : null;
        }} />
        <Bar dataKey="rate" fill={SERIES[0]} radius={[0, 4, 4, 0]} isAnimationActive={false}>
          <LabelList dataKey="rate" position="right" formatter={(v: number) => pct(v)} style={{ fill: INK, fontSize: 11, fontFamily: "DM Mono, monospace" }} />
        </Bar>
      </BarChart>
    </Frame>
  );
}

/** Passed / failed / unscored for one iteration: status colours, always labelled. */
export function PassFailChart({ summary }: { summary: EvaluationSummary }) {
  const segments = [
    { key: "passed", label: "passed", value: summary.passed, color: GOOD },
    { key: "failed", label: "failed", value: summary.failed - summary.unscored, color: BAD },
    { key: "unscored", label: "unscored", value: summary.unscored, color: MUTED },
  ].filter((s) => s.value > 0);
  return (
    <figure>
      <figcaption className="mb-2 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">
        Pass / fail distribution <span className="ml-2 tracking-normal normal-case">{iterationLabel(summary)}</span>
      </figcaption>
      <div className="flex h-3 w-full gap-[2px]" role="img"
        aria-label={segments.map((s) => `${s.value} ${s.label}`).join(", ")}>
        {segments.map((s) => (
          <div key={s.key} title={`${s.value} ${s.label}`} className="h-full first:rounded-l-[4px] last:rounded-r-[4px]"
            style={{ width: `${(s.value / summary.total) * 100}%`, background: s.color }} />
        ))}
      </div>
      <p className="mt-2 flex flex-wrap gap-x-4 font-mono text-[11px] text-ink">
        {segments.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2" style={{ background: s.color }} /> {s.value} {s.label}
          </span>
        ))}
        <span className="text-muted">of {summary.total}</span>
      </p>
    </figure>
  );
}

/** Pass rate per category, one bar per evaluated version (≤ 4 series in fixed colour order). */
export function IterationComparisonChart({ summaries }: { summaries: EvaluationSummary[] }) {
  const shown = summaries.slice(-4);
  const categories = CATEGORY_ORDER.filter((c) => shown.some((s) => s.by_category[c]));
  const data = categories.map((c) => ({
    name: CATEGORY_LABEL[c],
    ...Object.fromEntries(shown.map((s) => {
      const v = s.by_category[c];
      return [iterationLabel(s), v && v.total ? v.passed / v.total : 0];
    })),
    _raw: Object.fromEntries(shown.map((s) => [iterationLabel(s), s.by_category[c]])),
  }));
  return (
    <Frame title="Iteration comparison" note="pass rate per category" height={260}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: -8 }} barGap={2} barCategoryGap="22%">
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="name" {...axis} interval={0} />
        <YAxis domain={[0, 1]} tickFormatter={pct} {...axis} axisLine={false} />
        <Tooltip cursor={{ fill: GRID, fillOpacity: 0.4 }} content={({ payload, label }) => {
          const raw = payload?.[0]?.payload?._raw as Record<string, { passed: number; total: number } | undefined> | undefined;
          return raw ? <TooltipBox title={String(label)} rows={shown.map((s, i) => {
            const v = raw[iterationLabel(s)];
            return [iterationLabel(s), v ? `${v.passed}/${v.total}` : "-", SERIES[i]] as [string, string, string];
          })} /> : null;
        }} />
        <Legend iconType="square" wrapperStyle={{ fontSize: 11, fontFamily: "DM Mono, monospace", color: MUTED }} />
        {shown.map((s, i) => (
          <Bar key={s.iteration} dataKey={iterationLabel(s)} fill={SERIES[i]} radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} />
        ))}
      </BarChart>
    </Frame>
  );
}

/** Dashboard: initial vs latest mean score per evaluated run (two series). */
export function RunScoresChart({ runs }: { runs: { title: string; initial_score: number | null; latest_score: number | null }[] }) {
  const data = runs.slice(-8).map((r) => ({
    name: r.title.length > 22 ? `${r.title.slice(0, 21)}…` : r.title, title: r.title,
    initial: r.initial_score, latest: r.latest_score,
  }));
  return (
    <Frame title="Evaluation score per run" note="baseline vs latest evaluated version" height={240}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: -8 }} barGap={2}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="name" {...axis} interval={0} />
        <YAxis domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={(v: number) => v.toFixed(2)} {...axis} axisLine={false} />
        <Tooltip cursor={{ fill: GRID, fillOpacity: 0.4 }} content={({ payload }) => {
          const p = payload?.[0]?.payload;
          return p ? <TooltipBox title={p.title} rows={[
            ["baseline", p.initial == null ? "-" : p.initial.toFixed(3), SERIES[0]],
            ["latest", p.latest == null ? "-" : p.latest.toFixed(3), SERIES[1]],
          ]} /> : null;
        }} />
        <Legend iconType="square" wrapperStyle={{ fontSize: 11, fontFamily: "DM Mono, monospace", color: MUTED }} />
        <Bar name="baseline" dataKey="initial" fill={SERIES[0]} radius={[4, 4, 0, 0]} maxBarSize={44} isAnimationActive={false} />
        <Bar name="latest" dataKey="latest" fill={SERIES[1]} radius={[4, 4, 0, 0]} maxBarSize={44} isAnimationActive={false} />
      </BarChart>
    </Frame>
  );
}
