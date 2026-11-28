/** Format an ISO timestamp as a compact local time, e.g. "15:04:09". */
export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour12: false });
}

/** Turn snake_case identifiers into readable labels: "llm_runtime" -> "LLM runtime". */
export function humanize(identifier: string): string {
  const words = identifier.split("_").map((w) => (["llm", "api", "url", "mb"].includes(w) ? w.toUpperCase() : w));
  const label = words.join(" ");
  return label.charAt(0).toUpperCase() + label.slice(1);
}
