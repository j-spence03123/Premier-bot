import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError, useApi, type ApiState } from "../api";
import type { Context } from "./types";

/** Sends a change to the Premier API with the session's CSRF token. Throws ApiError with the server's message. */
export async function postJson<T>(path: string, body: unknown, csrf: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network", "Couldn't reach the site. Check your connection and try again.");
  }
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const error = (data ?? {}) as { error?: string; message?: string };
    const failure = new ApiError(response.status, error.error ?? "error", error.message ?? `Saving failed (${response.status})`);
    (failure as ApiError & { body?: unknown }).body = data;
    throw failure;
  }
  return data as T;
}

interface PremierValue {
  context: ApiState<Context>;
  stage: string; // "" means the current stage
  setStage: (stage: string) => void;
  stageQuery: string; // "?stage=..." or "", for API paths
}

const PremierContext = createContext<PremierValue | null>(null);
const STAGE_KEY = "premier-stage";

/** The Premier pages' shared state: the team context and the chosen stage, kept in the URL and remembered. */
export function PremierProvider({ children }: { children: ReactNode }) {
  const context = useApi<Context>("/api/premier/context");
  const [params, setParams] = useSearchParams();
  const fromUrl = params.get("stage");
  const [remembered, setRemembered] = useState<string>(() => {
    try {
      return window.localStorage.getItem(STAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const known = context.data?.stages ?? [];
  const wanted = fromUrl ?? remembered;
  // A remembered stage that no longer exists falls back to the current one.
  const stage = wanted === "all" || wanted === "" || known.some((item) => item.id === wanted) || !context.data ? wanted : "";

  const setStage = useCallback(
    (value: string) => {
      const current = context.data?.current_stage ?? "";
      const stored = value === current ? "" : value;
      setRemembered(stored);
      try {
        if (stored) window.localStorage.setItem(STAGE_KEY, stored);
        else window.localStorage.removeItem(STAGE_KEY);
      } catch {
        /* storage may be disabled; the URL still carries the choice */
      }
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          if (stored) next.set("stage", stored);
          else next.delete("stage");
          return next;
        },
        { replace: true },
      );
    },
    [context.data?.current_stage, setParams],
  );

  // Keep a remembered stage in the address, so the page can be shared and reloaded as shown.
  useEffect(() => {
    if (!fromUrl && remembered && context.data && stage === remembered) {
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          next.set("stage", remembered);
          return next;
        },
        { replace: true },
      );
    }
  }, [fromUrl, remembered, context.data, stage, setParams]);

  const value = useMemo<PremierValue>(
    () => ({ context, stage, setStage, stageQuery: stage ? `?stage=${encodeURIComponent(stage)}` : "" }),
    [context, stage, setStage],
  );
  return <PremierContext.Provider value={value}>{children}</PremierContext.Provider>;
}

/** The provider's state while the team context may still be loading. */
export function usePremierState(): PremierValue {
  const value = useContext(PremierContext);
  if (!value) throw new Error("usePremierState outside a PremierProvider");
  return value;
}

export function usePremier(): PremierValue & { ctx: Context } {
  const value = useContext(PremierContext);
  if (!value || !value.context.data) throw new Error("usePremier outside a loaded PremierProvider");
  return { ...value, ctx: value.context.data };
}

/** Local time zone preference for schedule times; defaults to the browser's own zone. */
const ZONE_KEY = "premier-timezone";

export function useTimeZone(): [string, (zone: string) => void] {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const [zone, setZone] = useState<string>(() => {
    try {
      return window.localStorage.getItem(ZONE_KEY) ?? local;
    } catch {
      return local;
    }
  });
  const choose = useCallback((value: string) => {
    setZone(value);
    try {
      window.localStorage.setItem(ZONE_KEY, value);
    } catch {
      /* not remembered */
    }
  }, []);
  return [zone, choose];
}
