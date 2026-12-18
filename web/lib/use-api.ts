"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/** Fetches a path; refetches when the path changes. `refresh` re-runs it.
 *
 * Data and errors are returned only for the path that produced them: after the path changes,
 * `data` is null (and `loading` true) until the new response arrives, so a page never shows one
 * request's results under another request's labels or filters. A response for an older path, or
 * one that arrives after the path became null, is ignored. */
export function useApi<T>(path: string | null, intervalMs?: number) {
  const [result, setResult] = useState<{ path: string | null; data: T | null; error: ApiError | null }>({
    path: null,
    data: null,
    error: null,
  });
  const [loading, setLoading] = useState(!!path);
  const seq = useRef(0);

  const load = useCallback(async () => {
    // Every call, including one for a null path, invalidates requests still in flight.
    const id = ++seq.current;
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (id === seq.current) setResult({ path, data: d, error: null });
    } catch (e) {
      // A failed refresh of the same path keeps its last good data next to the error.
      if (id === seq.current) setResult((r) => ({ path, data: r.path === path ? r.data : null, error: e as ApiError }));
    } finally {
      if (id === seq.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    setLoading(!!path);
    load();
    if (!intervalMs || !path) return;
    const t = setInterval(load, intervalMs);
    return () => clearInterval(t);
  }, [load, intervalMs, path]);

  const current = result.path === path;
  const setData = useCallback((d: T | null) => setResult({ path, data: d, error: null }), [path]);
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: !!path && (loading || !current),
    refresh: load,
    setData,
  };
}

/** State that belongs to one data source: it goes back to `initial` when the source changes, so
 * filters, pages and selections made for demo data never carry over to live data (or back). */
export function useSourceState<T>(source: string, initial: T): [T, (v: T) => void] {
  const [s, setS] = useState<{ source: string; value: T }>({ source, value: initial });
  const value = s.source === source ? s.value : initial;
  const set = useCallback((v: T) => setS({ source, value: v }), [source]);
  return [value, set];
}
