import { useCallback, useEffect, useRef, useState } from "react";
import { api, type BlockType } from "./api";
import type { QuizRun } from "./quiz";
import type { Notes } from "./shared";

export interface LiveState {
  page: number;
  page_seq?: number; // grows with every «все на страницу»: students follow even the same page again
  task?: { block_id: number; line: number | null } | null; // the task «Все сюда» was pressed at; null — the top of the page
  ended?: boolean; // «Закончить урок»: answers closed, off «Идут живые уроки»
  locked: boolean;
  reveal: boolean;
  cards_open?: number[]; // Part 2 cards the teacher has opened (24.12.2026)
  scripts_hidden?: boolean; // the teacher's show / hide audioscripts button
  timer_end: string | null;
  spotlight: { block_id: number; type: string; content: any; value: any; label: string; notes?: Notes } | null;
  quiz?: QuizRun | null; // the timed quiz (26.12.2026)
  teams?: number[][]; // student ids; the place in a team is the role (26.12.2026, lib/team.ts)
  teams_seq?: number;
  audio?: AudioSync | null; // teacher-controlled listening (16.12.2026)
  marks?: Record<string, string[]>; // places the teacher marked in shown texts: block id → quotes (18.12.2026)
}

/** The teacher plays one audio for everyone: where it is and whether it is playing. */
export interface AudioSync {
  block_id: number;
  playing: boolean;
  position: number; // seconds
  at: string; // server time of this position
}

// ── teacher panel data (GET /live/{id}/snapshot) ────────────────────────

export interface LiveBlock {
  id: number;
  page_index: number;
  position?: number;
  page_title: string;
  type: BlockType;
  content: any;
  answer_key: any;
  items: string[];
}

export interface Ans {
  value: any;
  items: Record<string, boolean>;
  points: number;
  max_points: number;
  marks?: Record<string, boolean>; // the teacher's verdicts on evidence quotes (reading tasks)
  submitted?: boolean; // the student handed this task in (README 5.33)
  rev?: number; // the number of its last change, and the teacher's notes in it (lib/shared.ts)
  notes?: Notes;
  auto?: Record<string, boolean>; // the platform.s check of those quotes against the key
}

/** The teacher marks a student's evidence quote: right place, not it, or cleared (null). */
export function markEvidence(aid: string | number, studentId: number, blockId: number, item: string, ok: boolean | null) {
  return api(`/live/${aid}/evidence`, { method: "PUT", json: { student_id: studentId, block_id: blockId, item, ok } });
}

export interface LiveStudent {
  id: number;
  full_name: string;
  submitted: boolean;
  answers: Record<string, Ans>;
  online?: boolean;
  page?: number | null; // the page the student has open (last reported)
}

/** A student who saved an answer this recently is shown as "печатает…". */
export const TYPING_MS = 4000;

/** Did the student put anything into this item (not just "is it correct")? */
export function answered(b: LiveBlock, v: any, item: string): boolean {
  if (!v) return false;
  if (b.type === "gap_fill") return !!String(v.gaps?.[item] ?? "").trim();
  if (b.type === "choice") return (v.items?.[item] ?? []).length > 0;
  if (b.type === "short_answer") return !!String(v.items?.[item] ?? "").trim();
  if (b.type === "matching") return !!v.pairs?.[item];
  if (b.type === "writing") return !!String(v.text ?? "").trim();
  if (b.type === "cards") return (v.known ?? []).includes(item) || (v.learning ?? []).includes(item);
  return false;
}

/** The student's recording for the teacher's answer card; null when there is none. */
export function recordingUrl(aid: string | number, studentId: number, b: LiveBlock, a: Ans | undefined): string | null {
  const media = b.type === "speaking" ? a?.value?.media : null;
  return media ? `/api/live/${aid}/audio/${studentId}/${b.id}?v=${media}` : null;
}

/** Where the student is with a task: nothing yet, answered but not handed in, handed in. */
export type HandState = "none" | "answered" | "handed";
export function handState(b: LiveBlock, a: Ans | undefined): HandState {
  if (a?.submitted) return "handed";
  const v = a?.value ?? {};
  const started = b.type === "writing" ? !!String(v.text ?? "").trim()
    : b.type === "speaking" ? !!v.media
    : b.type === "cards" ? !!(v.known?.length || v.learning?.length)
    : b.items.some((it) => answered(b, v, it));
  return started ? "answered" : "none";
}

/** Live panel view: ?view= in the URL, else the teacher's last choice. */
export type LiveView = "table" | "gallery";
export function liveView(search: string): LiveView {
  const v = new URLSearchParams(search).get("view");
  if (v === "table" || v === "gallery") return v;
  try {
    return localStorage.getItem("live.view") === "gallery" ? "gallery" : "table";
  } catch {
    return "table";
  }
}

// ── socket ──────────────────────────────────────────────────────────────

/** WebSocket with automatic reconnect. `onOpen` runs after every (re)connect,
 *  so callers can reload a full snapshot and never miss events.
 *  `send` delivers a JSON message if the socket is open (dropped otherwise). */
export function useSocket(path: string | null, onMessage: (m: any) => void, onOpen?: () => void) {
  const [connected, setConnected] = useState(false);
  const handlers = useRef({ onMessage, onOpen });
  handlers.current = { onMessage, onOpen };
  const socket = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!path) return;
    let ws: WebSocket | null = null;
    let stop = false;
    let retry = 0;
    let ping: ReturnType<typeof setInterval>;
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/api${path}`);
      socket.current = ws;
      ws.onopen = () => {
        retry = 0;
        setConnected(true);
        handlers.current.onOpen?.();
        ping = setInterval(() => ws?.readyState === 1 && ws.send("ping"), 25000);
      };
      ws.onmessage = (e) => {
        try {
          handlers.current.onMessage(JSON.parse(e.data));
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = (e) => {
        setConnected(false);
        clearInterval(ping);
        if (stop || e.code === 4403) return;
        retry = Math.min(retry + 1, 6);
        setTimeout(connect, 500 * 2 ** retry);
      };
    };
    connect();
    return () => {
      stop = true;
      clearInterval(ping);
      ws?.close();
      socket.current = null;
    };
  }, [path]);

  const send = useCallback((msg: unknown) => {
    const ws = socket.current;
    if (ws?.readyState === 1) ws.send(JSON.stringify(msg));
  }, []);

  return { connected, send };
}

export function useCountdown(end: string | null): number | null {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!end) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [end]);
  if (!end) return null;
  return Math.max(0, Math.round((new Date(end).getTime() - now) / 1000));
}

export function fmtClock(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}
