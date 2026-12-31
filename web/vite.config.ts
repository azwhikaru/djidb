import https from "node:https";
import type { IncomingMessage, ServerResponse } from "node:http";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const ALLOWED_SOURCE_PREFIXES = [
  "https://mydjiflight.dji.com/getfile/download?",
  "https://mydjiflight.dji.com/getfile/firmware?",
];
const ALLOWED_CDN_SUFFIXES = [".djicdn.com", ".dji.com", ".djiservice.org"];

function isAllowedSourceUrl(raw: string): boolean {
  if (!ALLOWED_SOURCE_PREFIXES.some((prefix) => raw.startsWith(prefix))) {
    return false;
  }
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "https:" && parsed.hostname === "mydjiflight.dji.com";
  } catch {
    return false;
  }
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

function sendJson(res: ServerResponse, status: number, payload: unknown): void {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(payload));
}

function attachResolverMiddleware(
  middlewares: { use: (fn: (req: IncomingMessage, res: ServerResponse, next: () => void) => void) => void }
): void {
  middlewares.use((req, res, next) => {
    const rawUrl = req.url || "";
    const pathname = rawUrl.split("?", 1)[0];

    if (pathname === "/config.json" && req.method === "GET") {
      sendJson(res, 200, { resolverUrl: "/api/resolve" });
      return;
    }

    if (pathname !== "/api/resolve") {
      next();
      return;
    }

    if (req.method === "OPTIONS") {
      res.statusCode = 204;
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
      res.setHeader("Access-Control-Allow-Headers", "Content-Type");
      res.end();
      return;
    }

    if (req.method !== "GET") {
      sendJson(res, 405, { error: "method_not_allowed" });
      return;
    }

    let target = "";
    try {
      const parsedReq = new URL(rawUrl, "http://127.0.0.1");
      target = parsedReq.searchParams.get("url") || "";
    } catch {
      sendJson(res, 400, { error: "invalid_url" });
      return;
    }

    if (!isAllowedSourceUrl(target)) {
      sendJson(res, 400, { error: "invalid_url" });
      return;
    }

    const upstreamReq = https.request(
      target,
      {
        method: "GET",
        headers: {
          "User-Agent": "DJI-Firmware-Tool",
          Accept: "*/*",
        },
      },
      (upstreamRes) => {
        const code = upstreamRes.statusCode || 0;
        const locHeader = upstreamRes.headers.location;
        const location = Array.isArray(locHeader) ? locHeader[0] || "" : locHeader || "";
        upstreamRes.resume();

        if (![301, 302, 303, 307, 308].includes(code)) {
          sendJson(res, 502, { error: "no_redirect", status: code });
          return;
        }
        if (!isAllowedCdnUrl(location)) {
          sendJson(res, 502, { error: "blocked_redirect" });
          return;
        }
        sendJson(res, 200, { url: location });
      }
    );

    upstreamReq.setTimeout(12000, () => {
      upstreamReq.destroy(new Error("timeout"));
    });

    upstreamReq.on("error", () => {
      if (!res.writableEnded) {
        sendJson(res, 502, { error: "upstream_error" });
      }
    });

    upstreamReq.end();
  });
}

function djiResolverDevPlugin(): Plugin {
  return {
    name: "dji-resolver-dev",
    configureServer(server) {
      attachResolverMiddleware(server.middlewares);
    },
    configurePreviewServer(server) {
      attachResolverMiddleware(server.middlewares);
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), djiResolverDevPlugin()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
