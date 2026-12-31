export type ArbCompatStatus = "same" | "upgrade" | "blocked" | "unknown";

const ARB_RE = /^(?:arb?\s*)?(\d+)$/i;

export function parseArbIndex(raw?: string | number | null): number | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === "number") {
    return Number.isInteger(raw) && raw >= 0 ? raw : null;
  }
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const match = ARB_RE.exec(trimmed);
  if (!match) return null;
  return Number.parseInt(match[1], 10);
}

export function checkArbCompatibility(
  currentArb: number,
  targetArb: number | null
): ArbCompatStatus {
  if (targetArb === null) return "unknown";
  if (targetArb < currentArb) return "blocked";
  if (targetArb === currentArb) return "same";
  return "upgrade";
}

export function formatArbLabel(raw?: string | number | null): string {
  const num = parseArbIndex(raw);
  return num === null ? "—" : `ARB ${num}`;
}
