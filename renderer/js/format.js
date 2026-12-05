/* Formatage commun à l'interface PCC. */

export const pad2 = (n) => String(Math.floor(n)).padStart(2, "0");

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function delayClass(seconds, warn = 60, danger = 180) {
  const s = Number(seconds) || 0;
  if (s >= danger) return "danger";
  if (s >= warn) return "warn";
  return "ok";
}

export function fmtDelay(seconds) {
  const s = Math.round(Number(seconds) || 0);
  if (Math.abs(s) < 5) return "0 s";
  const sign = s > 0 ? "+" : "−";
  const abs = Math.abs(s);
  if (abs < 60) return `${sign}${abs} s`;
  const m = Math.floor(abs / 60);
  const rest = abs % 60;
  return `${sign}${m} min ${pad2(rest)}`;
}

export function fmtDelayShort(seconds) {
  const s = Math.round(Number(seconds) || 0);
  if (Math.abs(s) < 10) return "0";
  if (Math.abs(s) < 60) return `${s > 0 ? "+" : "−"}${Math.abs(s)}`;
  return `${s > 0 ? "+" : "−"}${(Math.abs(s) / 60).toFixed(1)}`;
}

export function fmtSeconds(seconds) {
  const s = Math.round(Number(seconds) || 0);
  return s >= 60 ? `${Math.floor(s / 60)} min ${pad2(s % 60)}` : `${s} s`;
}

export function fmtNumber(n, digits = 0) {
  return Number(n ?? 0).toLocaleString("fr-FR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** Heure HH:MM:SS à partir de secondes simulées et de l'ISO de début. */
export function simClockFrom(startIso, seconds) {
  if (!startIso || seconds == null) return "—";
  const base = new Date(startIso).getTime();
  if (Number.isNaN(base)) return "—";
  const d = new Date(base + seconds * 1000);
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

export function phaseTone(phase) {
  if (phase === "morning_peak" || phase === "evening_peak") return "warn";
  if (phase === "shutdown") return "info";
  if (phase === "startup") return "ok";
  return "accent";
}

export function severityTone(sev) {
  return { CRITIQUE: "crit", DEFAUT: "danger", ATTENTION: "warn", INFO: "info" }[sev] || "info";
}

export function stateTone(state) {
  return {
    RUNNING: "ok", DWELL: "info", STOPPED: "warn", TURNBACK: "info",
    IMMOBILIZED: "danger", WITHDRAWN: "danger", GARAGE: "muted", MAINTENANCE: "warn",
  }[state] || "muted";
}

export function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
