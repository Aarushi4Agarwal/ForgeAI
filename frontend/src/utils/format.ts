/** Format an ISO timestamp as a compact local time, e.g. "15:04:09". */
export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour12: false });
}

/** "29 Nov, 18:06:55": for timestamps that may not be from today. */
export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  return `${d.toLocaleDateString([], { day: "numeric", month: "short" })}, ${d.toLocaleTimeString([], { hour12: false })}`;
}

/** Human-readable byte size: 1536 -> "1.5 KB". */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value < 10 ? 1 : 0)} ${units[unit]}`;
}

/** Thousands separators for counts: 12345 -> "12,345". */
export function formatCount(value: number): string {
  return value.toLocaleString("en-US");
}

/** Turn snake_case identifiers into readable labels: "llm_runtime" -> "LLM runtime". */
export function humanize(identifier: string): string {
  const words = identifier.split("_").map((w) => (["llm", "api", "url", "mb"].includes(w) ? w.toUpperCase() : w));
  const label = words.join(" ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}
