import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { IconChevronDown, IconSearch } from "./icons";
import type { AgentArt } from "./types";
import { AgentIcon, RoleIcon } from "./ui";

const ROLES = ["Duelist", "Initiator", "Controller", "Sentinel"];

/** A dropdown of agents with their portraits, grouped by role. Agents someone else has picked are disabled.
 *  Keyboard: Enter or Space opens it, typing filters, arrow keys move, Enter picks, Escape closes. */
export function AgentPicker({
  agents,
  value,
  taken,
  onChange,
  label,
  disabled = false,
}: {
  agents: AgentArt[];
  value: string | null;
  taken: Set<string>;
  onChange: (agent: string | null) => void;
  label: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const id = useId();
  const chosen = agents.find((agent) => agent.name === value) ?? null;

  const options = useMemo(() => {
    const wanted = query.trim().toLowerCase();
    const shown = agents.filter((agent) => !wanted || String(agent.name).toLowerCase().includes(wanted) || String(agent.role ?? "").toLowerCase().includes(wanted));
    const rank = (agent: AgentArt) => {
      const index = ROLES.indexOf(agent.role ?? "");
      return index < 0 ? ROLES.length : index;
    };
    return shown.sort((a, b) => rank(a) - rank(b) || String(a.name).localeCompare(String(b.name)));
  }, [agents, query]);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  useEffect(() => {
    if (open) list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active, open]);

  const pick = (agent: AgentArt) => {
    if (!agent.name || (taken.has(agent.name) && agent.name !== value)) return;
    onChange(agent.name);
    setOpen(false);
    setQuery("");
  };

  const keys = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) setOpen(true);
      setActive((index) => Math.max(0, Math.min(options.length - 1, index + (event.key === "ArrowDown" ? 1 : -1))));
    } else if (event.key === "Enter" && open) {
      event.preventDefault();
      const agent = options[active];
      if (agent) pick(agent);
    }
  };

  return (
    <div className="agent-picker" ref={root} onKeyDown={keys}>
      <button
        type="button"
        className="agent-picker-button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-label={`${label}: ${chosen?.name ?? "no agent"}`}
        disabled={disabled}
        onClick={() => {
          setOpen((value) => !value);
          setActive(0);
        }}
      >
        <AgentIcon agent={chosen} size={26} />
        <span>{chosen?.name ?? "Pick agent"}</span>
        <IconChevronDown size={14} />
      </button>
      {open && (
        <div className="agent-picker-pop">
          <label className="agent-search">
            <IconSearch size={14} />
            <input
              autoFocus
              value={query}
              placeholder="Search agents or roles"
              aria-label="Search agents"
              aria-controls={`${id}-list`}
              aria-activedescendant={`${id}-opt-${active}`}
              onChange={(event) => {
                setQuery(event.target.value);
                setActive(0);
              }}
            />
          </label>
          <ul className="agent-options" role="listbox" id={`${id}-list`} aria-label={label} ref={list}>
            {options.map((agent, index) => {
              const unavailable = Boolean(agent.name && taken.has(agent.name) && agent.name !== value);
              return (
                <li
                  key={agent.name}
                  id={`${id}-opt-${index}`}
                  data-index={index}
                  role="option"
                  aria-selected={agent.name === value}
                  aria-disabled={unavailable}
                  className={`agent-option ${index === active ? "active" : ""} ${unavailable ? "taken" : ""}`}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => pick(agent)}
                >
                  <AgentIcon agent={agent} size={28} />
                  <span className="agent-option-name">{agent.name}</span>
                  <RoleIcon agent={agent} size={14} />
                  {unavailable && <span className="dim small">Picked</span>}
                </li>
              );
            })}
            {!options.length && <li className="dim small agent-none">No agents match.</li>}
          </ul>
          {value && (
            <button type="button" className="link-button small" onClick={() => { onChange(null); setOpen(false); }}>
              Clear agent
            </button>
          )}
        </div>
      )}
    </div>
  );
}
