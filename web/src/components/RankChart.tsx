import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { dateTime, shortDate, signed } from "../format";
import type { RankPoint } from "../types";

const HEIGHT = 240;
const PAD = { top: 16, right: 20, bottom: 28, left: 92 };
const MAX_TICKS = 6;

interface Plotted {
  point: RankPoint;
  x: number;
  y: number;
}

/** Rank rating over time: one line (no legend), tier boundaries as the y-axis, a crosshair and a table view. */
export function RankChart({ points }: { points: RankPoint[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const element = wrap.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => entry && setWidth(Math.max(280, entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const usable = useMemo(
    () => points.filter((point) => typeof point.elo === "number" && point.tier && point.tier.id >= 3),
    [points],
  );

  const geometry = useMemo(() => {
    if (usable.length < 2) return null;
    const times = usable.map((point) => Date.parse(point.date));
    const elos = usable.map((point) => point.elo as number);
    const t0 = Math.min(...times);
    const t1 = Math.max(...times);
    const lowTier = Math.floor(Math.min(...elos) / 100);
    const highTier = Math.ceil(Math.max(...elos) / 100);
    const y0 = lowTier * 100;
    const y1 = Math.max(highTier * 100, y0 + 100);
    const plotW = width - PAD.left - PAD.right;
    const plotH = HEIGHT - PAD.top - PAD.bottom;
    const x = (time: number) => PAD.left + (t1 === t0 ? plotW / 2 : ((time - t0) / (t1 - t0)) * plotW);
    const y = (elo: number) => PAD.top + plotH - ((elo - y0) / (y1 - y0)) * plotH;
    const plotted: Plotted[] = usable.map((point, index) => ({ point, x: x(times[index] as number), y: y(elos[index] as number) }));
    // A tick at each tier boundary, thinned to a readable count; labels name the tier that starts there.
    const boundaries = [];
    for (let elo = y0; elo <= y1; elo += 100) boundaries.push(elo);
    const step = Math.ceil(boundaries.length / MAX_TICKS);
    const ticks = boundaries.filter((_, index) => index % step === 0);
    const tierNames = new Map<number, string>();
    for (const point of usable) {
      if (point.tier?.name) tierNames.set(point.tier.id, point.tier.name);
    }
    return { plotted, ticks, y, tierNames, plotH, plotW, t0, t1 };
  }, [usable, width]);

  if (!geometry) {
    return <p className="muted chart-empty">Not enough RR history for a chart yet. It fills in as games are played.</p>;
  }

  const { plotted, ticks, y, tierNames } = geometry;
  const line = plotted.map((p, index) => `${index ? "L" : "M"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  const last = plotted[plotted.length - 1] as Plotted;
  const first = plotted[0] as Plotted;
  const baseline = PAD.top + geometry.plotH;
  const area = `${line} L${last.x.toFixed(1)},${baseline} L${first.x.toFixed(1)},${baseline} Z`;
  const selected = active === null ? null : plotted[active];

  function nearest(clientX: number) {
    const box = wrap.current?.getBoundingClientRect();
    if (!box) return;
    const px = clientX - box.left;
    let best = 0;
    plotted.forEach((p, index) => {
      if (Math.abs(p.x - px) < Math.abs((plotted[best] as Plotted).x - px)) best = index;
    });
    setActive(best);
  }

  function onKey(event: KeyboardEvent) {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const delta = event.key === "ArrowLeft" ? -1 : 1;
      setActive((current) => Math.min(plotted.length - 1, Math.max(0, (current ?? plotted.length - 1) + delta)));
    } else if (event.key === "Escape") {
      setActive(null);
    }
  }

  function tierLabel(elo: number) {
    const tier = Math.floor(elo / 100);
    return tierNames.get(tier) ?? tierFallback(tier);
  }

  return (
    <figure className="chart">
      <div
        className="chart-plot"
        ref={wrap}
        tabIndex={0}
        role="img"
        aria-label={`Rank rating over ${usable.length} games, from ${tierLabel(first.point.elo as number)} to ${tierLabel(last.point.elo as number)}. Use the arrow keys to step through games.`}
        onPointerMove={(event: PointerEvent) => nearest(event.clientX)}
        onPointerLeave={() => setActive(null)}
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
      >
        <svg width={width} height={HEIGHT} aria-hidden="true">
          {ticks.map((elo) => (
            <g key={elo}>
              <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(elo)} y2={y(elo)} />
              <text className="axis" x={PAD.left - 10} y={y(elo) + 4} textAnchor="end">
                {tierLabel(elo)}
              </text>
            </g>
          ))}
          <text className="axis" x={PAD.left} y={HEIGHT - 8}>
            {shortDate(first.point.date)}
          </text>
          <text className="axis" x={width - PAD.right} y={HEIGHT - 8} textAnchor="end">
            {shortDate(last.point.date)}
          </text>
          {/* Keyed by the games shown, so the line draws in again when the act or account changes, not on a resize. */}
          <g key={`${first.point.date}-${last.point.date}-${usable.length}`} className="series">
            <path className="series-area" d={area} />
            <path className="series-line" d={line} pathLength={1} />
            {selected && <line className="crosshair" x1={selected.x} x2={selected.x} y1={PAD.top} y2={baseline} />}
            <circle className="series-dot" cx={(selected ?? last).x} cy={(selected ?? last).y} r={4.5} />
          </g>
        </svg>
        {selected && (
          <div
            className="tooltip"
            style={{ left: Math.min(Math.max(selected.x, 90), width - 90), top: Math.max(selected.y - 12, 8) }}
            role="status"
          >
            <strong>{selected.point.tier?.name ?? "Unknown"} · {selected.point.rr ?? "–"} RR</strong>
            <span>
              {signed(selected.point.change)} RR · {dateTime(selected.point.date)}
            </span>
          </div>
        )}
      </div>
      <figcaption className="sample">
        {usable.length} games with RR data, {shortDate(first.point.date)} – {shortDate(last.point.date)}
      </figcaption>
      <details className="table-view">
        <summary>Show as table</summary>
        <table className="table compact">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Rank</th>
              <th scope="col" className="num">RR</th>
              <th scope="col" className="num">Change</th>
            </tr>
          </thead>
          <tbody>
            {[...usable].reverse().map((point) => (
              <tr key={point.match_id}>
                <td>{dateTime(point.date)}</td>
                <td>{point.tier?.name ?? "–"}</td>
                <td className="num">{point.rr ?? "–"}</td>
                <td className="num">{signed(point.change)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

const GROUPS = ["Iron", "Bronze", "Silver", "Gold", "Platinum", "Diamond", "Ascendant", "Immortal"];

function tierFallback(tier: number): string {
  if (tier >= 27) return "Radiant";
  if (tier < 3) return "Unrated";
  return `${GROUPS[Math.floor((tier - 3) / 3)] ?? "Tier"} ${((tier - 3) % 3) + 1}`;
}
