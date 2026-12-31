import type { FirmwareRelease, LanguageCode } from "../types";

export function formatBytes(numBytes: number): string {
  if (!Number.isFinite(numBytes) || numBytes <= 0) return "—";
  let value = numBytes;
  const units = ["B", "KB", "MB", "GB"];
  for (let i = 0; i < units.length; i += 1) {
    if (value < 1024 || i === units.length - 1) {
      return i === 0 ? `${Math.round(value)} B` : `${value.toFixed(1)} ${units[i]}`;
    }
    value /= 1024;
  }
  return `${numBytes} B`;
}

export function pickReleaseNote(
  notes: FirmwareRelease["notes"],
  lang: LanguageCode
): string {
  const order: LanguageCode[] = [
    lang,
    ...(["en", "zh_cn", "ja"] as LanguageCode[]).filter((c) => c !== lang),
  ];
  for (const code of order) {
    const val = notes[code];
    if (val && val.trim()) {
      return val.trim();
    }
  }
  return "";
}

export function compareVersions(a: string, b: string): number {
  const numsA = a.match(/\d+/g)?.map(Number) || [];
  const numsB = b.match(/\d+/g)?.map(Number) || [];
  const len = Math.max(numsA.length, numsB.length);
  for (let i = 0; i < len; i += 1) {
    const va = numsA[i] ?? 0;
    const vb = numsB[i] ?? 0;
    if (va !== vb) return va - vb;
  }
  return a.localeCompare(b);
}

export function buildHistoricalDownloadUrl(
  productId: string,
  moduleId: string,
  version: string,
  filename: string,
  sig: string
): string {
  const params = new URLSearchParams({
    product_id: productId,
    product_version: "01.00.0000",
    module_id: moduleId,
    module_version: version,
    filename,
    token: "",
    signature: sig,
  });
  return `https://mydjiflight.dji.com/getfile/firmware?${params.toString()}`;
}
