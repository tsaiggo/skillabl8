import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { App } from "./App";
import type { BootPayload } from "./types";

const DEV_FALLBACK: BootPayload = {
  live: true,
  lan: false,
  authorized: true,
  snapshot: {
    version: 2,
    kpis: {
      total_runs: 0,
      unreadable_runs: 0,
      skills_count: 0,
      models_count: 0,
      keep_cells: 0,
      retire_cells: 0,
      remove_cells: 0,
      review_cells: 0,
      pending_blind_runs: 0,
      judged_runs: 0,
    },
    tracks: [],
    track_summary: [],
    skill_tracks: {},
    skills: [],
    models: [],
    matrix: {},
    runs: [],
    compare_candidates: [],
    precomputed_compares: [],
    benchmarks: [],
  },
};

function readBoot(): BootPayload {
  const el = document.getElementById("skillabl8-boot");
  const raw = el?.textContent?.trim() ?? "";
  if (!raw || raw.startsWith("/*")) return DEV_FALLBACK;
  try {
    return JSON.parse(raw) as BootPayload;
  } catch {
    return DEV_FALLBACK;
  }
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App boot={readBoot()} />
  </StrictMode>,
);
