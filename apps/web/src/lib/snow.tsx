import { Snowflake } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";
import { useT } from "./i18n";
import { useReducedMotion } from "./motion";
import { mskDay } from "./time";
import "./snow.css";

/** Falling snow for the New Year holidays (README 5.38). One small canvas behind the page: the flakes
 *  pass under cards and text. Where people read and do tasks there are few of them, pale and slow, and
 *  only in the empty margins beside the page; a phone has no margins, so no snow there.
 *  It ends by itself: the last day is 10 January 2027, Moscow time. After that the file can go. */
const LAST_DAY = "2027-01-10";

const KEY = "ui.snow";

/** A lesson, a task, a live lesson, the lesson editor, work under review, a material, a word practice. */
const QUIET = /^\/(a|live|lessons|reviews|materials|notes|recordings)\/\d|^\/vocab\/r\//;
/** Legal documents and the parent's consent stay as they are. */
const NONE = /^\/(legal|parent)\//;

// ── on / off, kept in this browser ───────────────────────────────────────

function stored(): boolean {
  try {
    return localStorage.getItem(KEY) !== "off";
  } catch {
    return true;
  }
}

let on = stored();
const listeners = new Set<() => void>();
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => void listeners.delete(f);
};

function toggle() {
  on = !on;
  try {
    localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    // storage blocked: the choice lasts until the page is reloaded
  }
  listeners.forEach((f) => f());
}

const useOn = () => useSyncExternalStore(subscribe, () => on);

const inSeason = () => mskDay() <= LAST_DAY;

/** Is it still snowing season? Looked at every minute, so a tab left open overnight stops too. */
function useSeason(): boolean {
  const [season, setSeason] = useState(inSeason);
  useEffect(() => {
    if (!season) return;
    const id = setInterval(() => setSeason(inSeason()), 60_000);
    return () => clearInterval(id);
  }, [season]);
  return season;
}

/** The snow switch: a small icon like the theme button, or (`text`) a line for the footer. */
export function SnowButton({ dark = false, text = false, className = "" }: { dark?: boolean; text?: boolean; className?: string }) {
  const t = useT();
  const season = useSeason();
  const reduce = useReducedMotion();
  const snowing = useOn();
  if (!season || reduce) return null;
  const label = snowing ? t("Turn the snow off", "Выключить снег") : t("Turn the snow on", "Включить снег");
  if (text)
    return (
      <button type="button" onClick={toggle} className={`inline-flex items-center gap-1 text-xs text-slate-500 underline ${className}`}>
        <Snowflake size={13} />{label}
      </button>
    );
  return (
    <button type="button" onClick={toggle} title={label} aria-label={label}
      className={`shrink-0 items-center justify-center rounded-lg border p-1 ${
        dark ? "border-white/20 text-[#c9d2ec] hover:border-white/40 hover:text-white" : "border-slate-300 bg-white text-slate-600 hover:border-brand hover:text-brand"} ${className || "inline-flex"}`}>
      <Snowflake size={15} className={snowing ? "" : "opacity-40"} />
    </button>
  );
}

// ── the snow itself ──────────────────────────────────────────────────────

interface Flake {
  x: number; // 0…1 across the free zones
  y: number; // 0…1 of the height
  r: number; // px
  speed: number; // px a second
  sway: number; // px
  phase: number;
  spin: number;
  alpha: number;
}

function newFlake(): Flake {
  const near = Math.random() ** 2; // most flakes are far away: small, slow and pale
  return {
    x: Math.random(),
    y: Math.random(),
    r: 2 + near * 6,
    speed: 16 + near * 26 + Math.random() * 8,
    sway: 8 + Math.random() * 16,
    phase: Math.random() * Math.PI * 2,
    spin: (Math.random() - 0.5) * 0.8,
    alpha: 0.5 + near * 0.4,
  };
}

const SPRITE = 48;

/** The two pictures every flake is drawn from: a soft dot and a six-armed snowflake. */
function sprites(color: string): [dot: HTMLCanvasElement, star: HTMLCanvasElement] {
  const make = (draw: (c: CanvasRenderingContext2D) => void) => {
    const el = document.createElement("canvas");
    el.width = el.height = SPRITE;
    const c = el.getContext("2d");
    if (c) {
      c.translate(SPRITE / 2, SPRITE / 2);
      c.fillStyle = c.strokeStyle = color;
      draw(c);
    }
    return el;
  };
  const R = SPRITE / 2 - 2;
  return [
    make((c) => {
      c.shadowColor = color;
      c.shadowBlur = 5;
      c.beginPath();
      c.arc(0, 0, R * 0.7, 0, Math.PI * 2);
      c.fill();
    }),
    make((c) => {
      c.lineWidth = 4;
      c.lineCap = "round";
      for (let i = 0; i < 6; i++) {
        c.rotate(Math.PI / 3);
        c.beginPath();
        c.moveTo(0, 0);
        c.lineTo(0, -R);
        c.moveTo(-R * 0.3, -R * 0.85);
        c.lineTo(0, -R * 0.55);
        c.lineTo(R * 0.3, -R * 0.85);
        c.stroke();
      }
    }),
  ];
}

/** Where flakes may be: the whole width, or on quiet pages the margins beside <main>. */
function freeZones(width: number, quiet: boolean): [from: number, to: number][] {
  if (!quiet) return [[0, width]];
  const main = document.querySelector("main");
  const parent = main?.parentElement;
  if (!main || !parent) return [];
  const box = main.getBoundingClientRect();
  const menu = parseFloat(getComputedStyle(parent).paddingLeft) || 0; // the teachers' side menu
  const zones: [number, number][] = [[menu, box.left], [box.right, width]];
  return zones.filter(([a, b]) => b - a >= 40);
}

const FRAME = 1000 / 30; // the flakes are slow: 30 frames a second look the same and cost half

function start(canvas: HTMLCanvasElement, quiet: boolean): () => void {
  const ctx = canvas.getContext("2d");
  if (!ctx) return () => {};
  const root = document.documentElement;
  const flakes: Flake[] = [];
  let zones: [number, number][] = [];
  let w = 0;
  let h = 0;
  let dark: boolean | null = null;
  let art = sprites("#fff");
  let raf = 0;
  let last = 0;
  let measured = 0;

  const measure = () => {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = canvas.clientWidth;
    h = canvas.clientHeight;
    const pw = Math.round(w * dpr);
    const ph = Math.round(h * dpr);
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    zones = freeZones(w, quiet);
    const area = zones.reduce((n, [a, b]) => n + b - a, 0) * h;
    const want = area ? Math.min(quiet ? 24 : 80, Math.max(quiet ? 4 : 20, Math.round(area / (quiet ? 26_000 : 15_000)))) : 0;
    while (flakes.length < want) flakes.push(newFlake());
    flakes.length = want;
  };

  const frame = (now: number) => {
    raf = requestAnimationFrame(frame);
    const gone = now - last;
    if (gone < FRAME - 2) return;
    last = now;
    if (now - measured > 1000) {
      measured = now; // the page may have changed its width (another section, the gallery view)
      measure();
    }
    const isDark = root.classList.contains("dark");
    if (isDark !== dark) {
      dark = isDark;
      art = sprites(isDark ? "#dbe7ff" : "#8db4ee"); // white would not be seen on the light background
    }
    const dt = Math.min(gone, 100) / 1000;
    const slow = quiet ? 0.6 : 1;
    const total = zones.reduce((n, [a, b]) => n + b - a, 0);
    ctx.clearRect(0, 0, w, h);
    if (!total) return;
    ctx.save();
    ctx.beginPath();
    for (const [a, b] of zones) ctx.rect(a, 0, b - a, h);
    ctx.clip();
    for (const f of flakes) {
      f.y += (f.speed * slow * dt) / h;
      if (f.y * h > h + f.r * 2) {
        f.y = (-f.r * 2) / h;
        f.x = Math.random();
      }
      let x = f.x * total;
      for (const [a, b] of zones) {
        if (x <= b - a) {
          x += a;
          break;
        }
        x -= b - a;
      }
      const s = now / 1000;
      ctx.globalAlpha = f.alpha * (quiet ? 0.6 : 1) * (dark ? 0.75 : 1);
      ctx.save();
      ctx.translate(x + Math.sin(s * 0.5 * slow + f.phase) * f.sway, f.y * h);
      ctx.rotate(f.phase + s * f.spin * slow);
      ctx.drawImage(f.r > 4 ? art[1] : art[0], -f.r, -f.r, f.r * 2, f.r * 2);
      ctx.restore();
    }
    ctx.restore();
  };

  const run = () => {
    cancelAnimationFrame(raf);
    if (!document.hidden) raf = requestAnimationFrame(frame);
  };
  measure();
  run();
  document.addEventListener("visibilitychange", run);
  window.addEventListener("resize", measure);
  return () => {
    cancelAnimationFrame(raf);
    document.removeEventListener("visibilitychange", run);
    window.removeEventListener("resize", measure);
  };
}

/** Mounted once, next to the app (main.tsx). */
export function Snow() {
  const { pathname } = useLocation();
  const season = useSeason();
  const reduce = useReducedMotion();
  const snowing = useOn() && season && !reduce && !NONE.test(pathname);
  const quiet = QUIET.test(pathname);
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    if (!snowing || !canvas.current) return;
    document.documentElement.classList.add("snowing");
    const stop = start(canvas.current, quiet);
    return () => {
      stop();
      document.documentElement.classList.remove("snowing");
    };
  }, [snowing, quiet]);
  return snowing ? <canvas ref={canvas} className="snow" aria-hidden="true" /> : null;
}
