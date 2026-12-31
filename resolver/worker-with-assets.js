/**
 * Cloudflare Worker / Pages Direct Upload (_worker.js) for DJI Firmware DB.
 *
 * Serves:
 * - GET /config.json   -> { "resolverUrl": "/api/resolve" }
 * - GET /api/resolve   -> zero-bandwidth 302 Location resolver for DJI firmware URLs
 * - Everything else    -> static assets via env.ASSETS
 */

const ALLOWED_SOURCE_PREFIXES = [
  "https://mydjiflight.dji.com/getfile/download?",
  "https://mydjiflight.dji.com/getfile/firmware?",
];

const ALLOWED_CDN_SUFFIXES = [".djicdn.com", ".dji.com", ".djiservice.org"];

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
  "Cache-Control": "no-store",
};

function isAllowedSourceUrl(raw) {
  if (!raw || typeof raw !== "string") return false;
  if (!ALLOWED_SOURCE_PREFIXES.some((prefix) => raw.startsWith(prefix))) return false;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "https:" && parsed.hostname === "mydjiflight.dji.com";
  } catch {
    return false;
  }
}

function isAllowedCdnUrl(raw) {
  if (!raw || typeof raw !== "string") return false;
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

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...CORS_HEADERS,
    },
  });
}

export default {
  async fetch(request, env) {
    const reqUrl = new URL(request.url);
    const { pathname } = reqUrl;

    if (pathname === "/config.json") {
      if (request.method === "OPTIONS") {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }
      if (request.method !== "GET") {
        return jsonResponse({ error: "method_not_allowed" }, 405);
      }
      return jsonResponse({ resolverUrl: "/api/resolve" }, 200);
    }

    if (pathname === "/api/resolve") {
      if (request.method === "OPTIONS") {
        return new Response(null, { status: 204, headers: CORS_HEADERS });
      }
      if (request.method !== "GET") {
        return jsonResponse({ error: "method_not_allowed" }, 405);
      }

      const target = reqUrl.searchParams.get("url") || "";
      if (!isAllowedSourceUrl(target)) {
        return jsonResponse({ error: "invalid_url" }, 400);
      }

      let upstream;
      try {
        upstream = await fetch(target, {
          method: "GET",
          redirect: "manual",
          headers: {
            "User-Agent": "DJI-Firmware-Tool",
            Accept: "*/*",
          },
        });
      } catch {
        return jsonResponse({ error: "upstream_error" }, 502);
      }

      if (![301, 302, 303, 307, 308].includes(upstream.status)) {
        return jsonResponse({ error: "no_redirect", status: upstream.status }, 502);
      }

      const location = upstream.headers.get("Location") || "";
      if (!isAllowedCdnUrl(location)) {
        return jsonResponse({ error: "blocked_redirect" }, 502);
      }

      return jsonResponse({ url: location }, 200);
    }

    if (env && env.ASSETS && typeof env.ASSETS.fetch === "function") {
      return env.ASSETS.fetch(request);
    }

    return jsonResponse({ error: "not_found" }, 404);
  },
};
