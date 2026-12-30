/** Teams on a live lesson (26.12.2026, apps/api/app/live/team.py). */

import type { Mark } from "./shared";

/** The place in the team is the role: the fourth and later ones work as C. */
export const roleOf = (i: number) => "ABC"[Math.min(i, 2)]!;

export interface TeamPart {
  id: string;
  title: string;
  hint?: string;
}

export interface Team {
  n: number | null; // null — works alone
  members: { id: number; name: string }[];
  // parts nobody has taken are absent; `rev` and `notes` — lib/shared.ts
  parts: Record<string, { text: string; by: number; rev?: number; notes?: Mark[] }>;
}

export interface MyTeam extends Team {
  me: number;
}

/** Splits evenly: 7 by three → 3+2+2, 8 → 3+3+2, 5 in pairs → 3+2 (nobody is left alone). */
export function splitTeams(ids: number[], size: 2 | 3): number[][] {
  const mixed = [...ids];
  for (let i = mixed.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [mixed[i], mixed[j]] = [mixed[j]!, mixed[i]!];
  }
  const n = Math.max(1, size === 3 ? Math.ceil(ids.length / 3) : Math.floor(ids.length / 2));
  const teams: number[][] = Array.from({ length: n }, () => []);
  mixed.forEach((id, i) => teams[i % n]!.push(id));
  return teams.filter((x) => x.length);
}
