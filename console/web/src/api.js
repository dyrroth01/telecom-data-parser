// Shared helpers for the three views. Every payload is checked against the
// handover ref, so a wrong or stale document fails loudly in the browser.

export const HANDOVER_REF = "NOC-1793";

export const STATUS = {
  U: { label: "Up", colour: "#26a65b" },
  D: { label: "Down", colour: "#d64545" },
  M: { label: "Missing", colour: "#8c929c" },
  X: { label: "Decommissioned", colour: "#33405c" },
};

export async function api(path) {
  const res = await fetch(path);
  const body = await res.json();
  if (!res.ok) throw new Error(`${path}: ${body.error || res.status}`);
  if (body.handover_ref !== HANDOVER_REF) {
    throw new Error(`${path}: bad handover_ref ${body.handover_ref}`);
  }
  return body;
}

export const fmt = (n) => n.toLocaleString("en-GB");

/** "2026-12-07T00:00:00Z" -> "2026-12-07 00:00" */
export const shortUtc = (iso) => iso.replace("T", " ").replace("Z", "");

/** Interval number -> "2026-12-07 06:00Z" for the timeline readout. */
export function slotToUtc(startMs, intervalMs, slot) {
  const d = new Date(startMs + slot * intervalMs);
  return d.toISOString().slice(0, 16).replace("T", " ") + "Z";
}

export function hexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
