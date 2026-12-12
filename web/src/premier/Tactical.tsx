import { useState, type MouseEvent } from "react";
import type { AgentArt, Marker } from "./types";

/** A strategy diagram: the map's official minimap with the team's markers drawn over it. Coordinates are 0–1 of
 *  the minimap's width and height. Smokes are soft circles, utility a diamond, steps numbered, paths arrows, and a
 *  player marker shows the agent's icon when its label names an agent. */
export function TacticalMap({
  minimap,
  markers,
  agents,
  mapName,
  className = "",
  selected,
  onSelect,
  onPlace,
  compact = false,
}: {
  minimap: string | null | undefined;
  markers: Marker[];
  agents: AgentArt[];
  mapName: string;
  className?: string;
  selected?: number | null;
  onSelect?: (index: number) => void;
  onPlace?: (x: number, y: number) => void;
  compact?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const byName = new Map(agents.map((agent) => [String(agent.name ?? "").toLowerCase(), agent]));
  const place = (event: MouseEvent<SVGSVGElement>) => {
    if (!onPlace) return;
    const box = event.currentTarget.getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    const y = Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
    onPlace(Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000);
  };
  const summary = markers.length
    ? `${mapName} diagram: ${markers.map((marker) => `${marker.kind}${marker.label ? ` ${marker.label}` : ""}`).join(", ")}`
    : `${mapName} minimap`;
  return (
    <div className={`tactical ${compact ? "compact" : ""} ${onPlace ? "editing" : ""} ${className}`}>
      {minimap && !failed ? (
        <img src={minimap} alt="" aria-hidden="true" className="tactical-map" onError={() => setFailed(true)} />
      ) : (
        <div className="tactical-map tactical-blank" aria-hidden="true">{mapName}</div>
      )}
      <svg viewBox="0 0 1000 1000" className="tactical-layer" role="img" aria-label={summary} onClick={place}>
        <defs>
          <marker id="arrow-head" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
            <path d="M0 0 10 5 0 10z" fill="#ffcd5a" />
          </marker>
        </defs>
        {markers.map((marker, index) => {
          const x = marker.x * 1000;
          const y = marker.y * 1000;
          const on = selected === index;
          const click = onSelect
            ? (event: MouseEvent) => {
                event.stopPropagation();
                onSelect(index);
              }
            : undefined;
          const ring = on ? <circle cx={x} cy={y} r={44} className="tm-selected" /> : null;
          switch (marker.kind) {
            case "smoke":
              return (
                <g key={index} onClick={click} className="tm tm-smoke">
                  {ring}
                  <circle cx={x} cy={y} r={compact ? 34 : 40} />
                </g>
              );
            case "path": {
              const points: [number, number][] = marker.points.length >= 2 ? marker.points : [[marker.x, marker.y]];
              return (
                <g key={index} onClick={click} className="tm tm-path">
                  <polyline points={points.map(([px, py]) => `${px * 1000},${py * 1000}`).join(" ")} markerEnd="url(#arrow-head)" />
                </g>
              );
            }
            case "utility":
              return (
                <g key={index} onClick={click} className="tm tm-utility">
                  {ring}
                  <rect x={x - 13} y={y - 13} width={26} height={26} transform={`rotate(45 ${x} ${y})`} />
                </g>
              );
            case "step":
              return (
                <g key={index} onClick={click} className="tm tm-step">
                  {ring}
                  <circle cx={x} cy={y} r={22} />
                  <text x={x} y={y + 8} textAnchor="middle">{marker.label.slice(0, 2)}</text>
                </g>
              );
            case "site":
              return (
                <g key={index} onClick={click} className="tm tm-site">
                  {ring}
                  <text x={x} y={y + 16} textAnchor="middle">{marker.label.slice(0, 1)}</text>
                </g>
              );
            default: {
              const agent = byName.get(marker.label.toLowerCase());
              return (
                <g key={index} onClick={click} className="tm tm-player">
                  {ring}
                  <circle cx={x} cy={y} r={compact ? 26 : 30} />
                  {agent?.icon ? (
                    <image href={agent.icon} x={x - 24} y={y - 24} width={48} height={48} clipPath="circle(24px)" />
                  ) : (
                    <text x={x} y={y + 8} textAnchor="middle">{marker.label.slice(0, 2)}</text>
                  )}
                </g>
              );
            }
          }
        })}
      </svg>
    </div>
  );
}
