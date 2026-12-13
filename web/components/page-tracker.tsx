"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { API_URL } from "@/lib/api";

function sessionId() {
  try {
    let id = sessionStorage.getItem("ys-session");
    if (!id) {
      id = crypto.randomUUID();
      sessionStorage.setItem("ys-session", id);
    }
    return id;
  } catch {
    return null;
  }
}

/** Sends one page_view product event per route change. The path only: no query string, nothing else. */
export function PageTracker() {
  const pathname = usePathname();
  useEffect(() => {
    if (!pathname) return;
    fetch(`${API_URL}/api/events`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: "page_view", path: pathname, session_id: sessionId() }),
      keepalive: true,
    }).catch(() => {}); // analytics must never get in the way
  }, [pathname]);
  return null;
}
