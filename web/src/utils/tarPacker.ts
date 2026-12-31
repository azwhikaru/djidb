import type { FirmwareRelease } from "../types";

const TAR_BLOCK_SIZE = 512;
const ALLOWED_CDN_SUFFIXES = [".djicdn.com", ".dji.com", ".djiservice.org"];
const encoder = new TextEncoder();

export interface PackageProgress {
  fileIndex: number;
  totalFiles: number;
  loadedBytes: number;
  totalBytes: number;
  percent: number;
}

export interface DownloadPackageOptions {
  productId: string;
  release: FirmwareRelease;
  resolverUrl: string;
  signal: AbortSignal;
  onProgress?: (progress: PackageProgress) => void;
}

function writeAscii(target: Uint8Array, offset: number, length: number, value: string): void {
  const bytes = encoder.encode(value);
  const count = Math.min(bytes.length, length);
  target.set(bytes.subarray(0, count), offset);
}

function writeOctal(target: Uint8Array, offset: number, length: number, value: number): void {
  const max = length - 1;
  const raw = Math.max(0, Math.floor(value)).toString(8);
  const padded = raw.padStart(max, "0").slice(-max);
  writeAscii(target, offset, max, padded);
  target[offset + max] = 0;
}

/**
 * Build a 512-byte POSIX USTAR TAR header matching Python tarfile.USTAR_FORMAT.
 */
export function buildUstarHeader(name: string, size: number, mtimeSec: number): Uint8Array {
  const header = new Uint8Array(TAR_BLOCK_SIZE);
  const cleanName = name.replace(/\\/g, "/").replace(/^\/+/, "");
  const nameBytes = encoder.encode(cleanName);

  if (nameBytes.length <= 100) {
    header.set(nameBytes, 0);
  } else {
    // Split into prefix (<=155) and name (<=100) at a slash if present
    let split = -1;
    for (let i = Math.min(155, nameBytes.length - 1); i >= 0; i -= 1) {
      if (nameBytes[i] === 0x2f) {
        if (nameBytes.length - i - 1 <= 100) {
          split = i;
          break;
        }
      }
    }
    if (split > 0) {
      header.set(nameBytes.subarray(0, split), 345);
      header.set(nameBytes.subarray(split + 1), 0);
    } else {
      throw new Error(`TAR entry name exceeds USTAR limit: ${cleanName}`);
    }
  }

  writeOctal(header, 100, 8, 0o644); // mode
  writeOctal(header, 108, 8, 0); // uid
  writeOctal(header, 116, 8, 0); // gid
  writeOctal(header, 124, 12, size); // size
  writeOctal(header, 136, 12, mtimeSec); // mtime
  header.fill(0x20, 148, 156); // checksum placeholder (spaces)
  header[156] = 0x30; // typeflag '0' (regular file)
  writeAscii(header, 257, 6, "ustar\0"); // magic
  writeAscii(header, 263, 2, "00"); // version
  writeOctal(header, 329, 8, 0); // devmajor
  writeOctal(header, 337, 8, 0); // devminor

  let checksum = 0;
  for (let i = 0; i < TAR_BLOCK_SIZE; i += 1) {
    checksum += header[i];
  }
  const chksumStr = checksum.toString(8).padStart(6, "0");
  writeAscii(header, 148, 6, chksumStr);
  header[154] = 0;
  header[155] = 0x20;

  return header;
}

export function buildTarPadding(size: number): Uint8Array {
  const remainder = size % TAR_BLOCK_SIZE;
  if (remainder === 0) return new Uint8Array(0);
  return new Uint8Array(TAR_BLOCK_SIZE - remainder);
}

export function buildTarTrailer(): Uint8Array {
  return new Uint8Array(TAR_BLOCK_SIZE * 2);
}

function isAllowedCdnUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw);
    if (parsed.protocol !== "https:" || !parsed.hostname) return false;
    const host = parsed.hostname.toLowerCase();
    return ALLOWED_CDN_SUFFIXES.some(
      (suffix) => host === suffix.slice(1) || host.endsWith(suffix)
    );
  } catch {
    return false;
  }
}

export async function resolveCdnUrl(
  resolverUrl: string,
  djiUrl: string,
  signal?: AbortSignal
): Promise<string> {
  const sep = resolverUrl.includes("?") ? "&" : "?";
  const reqUrl = `${resolverUrl}${sep}url=${encodeURIComponent(djiUrl)}`;
  const resp = await fetch(reqUrl, { signal, cache: "no-store" });
  if (!resp.ok) {
    throw new Error(`resolve_http_${resp.status}`);
  }
  const data = (await resp.json()) as { url?: unknown };
  const resolved = typeof data.url === "string" ? data.url.trim() : "";
  if (!isAllowedCdnUrl(resolved)) {
    throw new Error("invalid_cdn_url");
  }
  return resolved;
}

interface ByteSink {
  write(chunk: Uint8Array): Promise<void>;
  finish(): Promise<void>;
  abort(): Promise<void>;
}

interface SaveFilePickerWindow extends Window {
  showSaveFilePicker?: (opts: {
    suggestedName: string;
    types?: Array<{ description: string; accept: Record<string, string[]> }>;
  }) => Promise<FileSystemFileHandle>;
}

function triggerBlobDownload(blob: Blob, filename: string): string {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  return objectUrl;
}

async function openSink(filename: string): Promise<ByteSink> {
  const win = window as SaveFilePickerWindow;

  // Tier 1: Direct streaming save via File System Access API
  if (typeof win.showSaveFilePicker === "function") {
    const handle = await win.showSaveFilePicker({
      suggestedName: filename,
      types: [
        {
          description: "Firmware Package",
          accept: { "application/octet-stream": [".bin"] },
        },
      ],
    });
    const writable = await handle.createWritable();
    return {
      write: async (chunk) => {
        await writable.write(chunk as BufferSource);
      },
      finish: async () => {
        await writable.close();
      },
      abort: async () => {
        try {
          await writable.abort();
        } catch {
          // Ignore abort cleanup error
        }
      },
    };
  }

  // Tier 2: Origin Private File System streaming fallback
  if (typeof navigator.storage?.getDirectory === "function") {
    try {
      const root = await navigator.storage.getDirectory();
      const tempName = `pkg-${Date.now()}-${Math.random().toString(36).slice(2)}.bin`;
      const handle = await root.getFileHandle(tempName, { create: true });
      if (typeof handle.createWritable === "function") {
        const writable = await handle.createWritable();
        return {
          write: async (chunk) => {
            await writable.write(chunk as BufferSource);
          },
          finish: async () => {
            await writable.close();
            const file = await handle.getFile();
            const objectUrl = triggerBlobDownload(file, filename);
            window.setTimeout(() => {
              URL.revokeObjectURL(objectUrl);
              void root.removeEntry(tempName).catch(() => {});
            }, 60_000);
          },
          abort: async () => {
            try {
              await writable.abort();
            } catch {
              // Ignore
            }
            await root.removeEntry(tempName).catch(() => {});
          },
        };
      }
      await root.removeEntry(tempName).catch(() => {});
    } catch {
      // Fall through to in-memory Blob sink
    }
  }

  // Tier 3: In-memory Blob fallback
  const parts: BlobPart[] = [];
  return {
    write: async (chunk) => {
      parts.push(chunk.slice().buffer);
    },
    finish: async () => {
      const blob = new Blob(parts, { type: "application/octet-stream" });
      const objectUrl = triggerBlobDownload(blob, filename);
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
      parts.length = 0;
    },
    abort: async () => {
      parts.length = 0;
    },
  };
}

export async function downloadFullPackage(options: DownloadPackageOptions): Promise<void> {
  const { productId, release, resolverUrl, signal, onProgress } = options;
  if (release.modules.length === 0) {
    throw new Error("no_modules");
  }

  const packageFilename = `${productId}_v${release.version}.bin`;
  const sink = await openSink(packageFilename);
  const nowSec = Math.floor(Date.now() / 1000);
  const hasCfg = Boolean(release.cfgFilename && release.cfgDownloadUrl);
  const totalFiles = release.modules.length + (hasCfg ? 1 : 0);
  const estimatedTotal = Math.max(
    1,
    release.modules.reduce((acc, m) => acc + Math.max(0, m.size), 0)
  );
  let loadedBytes = 0;
  let lastEmit = 0;

  const emitProgress = (fileIndex: number, force = false): void => {
    if (!onProgress) return;
    const now = performance.now();
    if (!force && now - lastEmit < 80) return;
    lastEmit = now;
    const percent = Math.min(99, Math.floor((loadedBytes * 100) / estimatedTotal));
    onProgress({
      fileIndex,
      totalFiles,
      loadedBytes,
      totalBytes: estimatedTotal,
      percent,
    });
  };

  try {
    let fileIndex = 0;

    if (hasCfg) {
      fileIndex += 1;
      emitProgress(fileIndex, true);
      const cdnUrl = await resolveCdnUrl(resolverUrl, release.cfgDownloadUrl, signal);
      const resp = await fetch(cdnUrl, { signal });
      if (!resp.ok) {
        throw new Error(`download_http_${resp.status}`);
      }
      const cfgBytes = new Uint8Array(await resp.arrayBuffer());
      await sink.write(buildUstarHeader(release.cfgFilename, cfgBytes.byteLength, nowSec));
      await sink.write(cfgBytes);
      const pad = buildTarPadding(cfgBytes.byteLength);
      if (pad.byteLength > 0) await sink.write(pad);
    }

    for (const mod of release.modules) {
      if (signal.aborted) {
        throw new DOMException("Aborted", "AbortError");
      }
      fileIndex += 1;
      emitProgress(fileIndex, true);

      const cdnUrl = await resolveCdnUrl(resolverUrl, mod.downloadUrl, signal);
      const resp = await fetch(cdnUrl, { signal });
      if (!resp.ok) {
        throw new Error(`download_http_${resp.status}`);
      }

      const contentLenRaw = resp.headers.get("Content-Length");
      const contentLen = contentLenRaw ? Number.parseInt(contentLenRaw, 10) : NaN;

      if (Number.isFinite(contentLen) && contentLen > 0 && resp.body) {
        await sink.write(buildUstarHeader(mod.filename, contentLen, nowSec));
        const reader = resp.body.getReader();
        let written = 0;
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (value && value.byteLength > 0) {
            await sink.write(value);
            written += value.byteLength;
            loadedBytes += value.byteLength;
            emitProgress(fileIndex);
          }
        }
        if (written !== contentLen) {
          throw new Error("size_mismatch");
        }
        const pad = buildTarPadding(written);
        if (pad.byteLength > 0) await sink.write(pad);
      } else {
        const modBytes = new Uint8Array(await resp.arrayBuffer());
        await sink.write(buildUstarHeader(mod.filename, modBytes.byteLength, nowSec));
        await sink.write(modBytes);
        loadedBytes += modBytes.byteLength;
        const pad = buildTarPadding(modBytes.byteLength);
        if (pad.byteLength > 0) await sink.write(pad);
        emitProgress(fileIndex, true);
      }
    }

    await sink.write(buildTarTrailer());
    await sink.finish();
    onProgress?.({
      fileIndex: totalFiles,
      totalFiles,
      loadedBytes,
      totalBytes: Math.max(estimatedTotal, loadedBytes),
      percent: 100,
    });
  } catch (err) {
    await sink.abort();
    throw err;
  }
}
