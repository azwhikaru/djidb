import {
  Alert,
  Box,
  Button,
  CircularProgress,
  CssBaseline,
  ThemeProvider,
} from "@mui/material";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { AppShell, type NavSection } from "./components/AppShell";
import { ArbCheckerView } from "./components/ArbCheckerView";
import { ModulesDbView } from "./components/ModulesDbView";
import { ProductDetailView } from "./components/ProductDetailView";
import { ProductsDbView } from "./components/ProductsDbView";
import { ReleasesDbView } from "./components/ReleasesDbView";
import { buildTheme } from "./theme";
import type { CatalogData, ProductDetail, RuntimeConfig } from "./types";

const THEME_STORAGE_KEY = "dji_fw_theme";

type RouteState =
  | { view: "products" }
  | { view: "releases" }
  | { view: "modules" }
  | { view: "arb"; productId: string; version: string }
  | {
      view: "product";
      productId: string;
      tab: "releases" | "history";
      version: string;
    };

function detectInitialTheme(): "light" | "dark" {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage errors
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

function parseRoute(): RouteState {
  const raw = window.location.hash.replace(/^#\/?/, "");
  if (!raw || raw === "products") return { view: "products" };
  if (raw === "releases") return { view: "releases" };
  if (raw === "modules") return { view: "modules" };
  if (raw === "arb") return { view: "arb", productId: "", version: "" };

  const parts = raw.split("/").filter(Boolean);
  if (parts[0] === "arb") {
    return {
      view: "arb",
      productId: parts[1] ? decodeURIComponent(parts[1]) : "",
      version: parts[2] ? decodeURIComponent(parts[2]) : "",
    };
  }
  if (parts[0] === "product" && parts[1]) {
    const productId = decodeURIComponent(parts[1]);
    const third = parts[2] ? decodeURIComponent(parts[2]) : "";
    if (third === "modules") {
      return { view: "product", productId, tab: "history", version: "" };
    }
    return { view: "product", productId, tab: "releases", version: third };
  }

  return { view: "products" };
}

function routeToHash(route: RouteState): string {
  switch (route.view) {
    case "products":
      return "#/products";
    case "releases":
      return "#/releases";
    case "modules":
      return "#/modules";
    case "arb":
      if (!route.productId) return "#/arb";
      return route.version
        ? `#/arb/${encodeURIComponent(route.productId)}/${encodeURIComponent(route.version)}`
        : `#/arb/${encodeURIComponent(route.productId)}`;
    case "product":
      if (route.tab === "history") {
        return `#/product/${encodeURIComponent(route.productId)}/modules`;
      }
      return route.version
        ? `#/product/${encodeURIComponent(route.productId)}/${encodeURIComponent(route.version)}`
        : `#/product/${encodeURIComponent(route.productId)}`;
  }
}

export function App() {
  const { t } = useTranslation();
  const [mode, setMode] = useState<"light" | "dark">(detectInitialTheme);
  const theme = useMemo(() => buildTheme(mode), [mode]);

  const [route, setRoute] = useState<RouteState>(parseRoute);
  const [searchQuery, setSearchQuery] = useState("");
  const [resolverUrl, setResolverUrl] = useState<string>(
    () => (import.meta.env.VITE_RESOLVER_URL || "").trim()
  );

  const [catalog, setCatalog] = useState<CatalogData | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState(false);
  const [updatedAt, setUpdatedAt] = useState("");

  const detailCacheRef = useRef<Map<string, ProductDetail>>(new Map());
  const [activeProduct, setActiveProduct] = useState<ProductDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(false);
  const [detailRetryTick, setDetailRetryTick] = useState(0);

  const navigate = useCallback((next: RouteState, replace = false) => {
    setRoute(next);
    const hash = routeToHash(next);
    if (window.location.hash !== hash) {
      if (replace) {
        window.history.replaceState(null, "", hash);
      } else {
        window.location.hash = hash;
      }
    }
  }, []);

  const handleToggleMode = useCallback(() => {
    setMode((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      try {
        localStorage.setItem(THEME_STORAGE_KEY, next);
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  }, []);

  // Optional runtime resolver configuration
  useEffect(() => {
    if (resolverUrl) return;
    let cancelled = false;
    fetch("./config.json", { cache: "no-store" })
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data: RuntimeConfig | null) => {
        if (!cancelled && data && typeof data.resolverUrl === "string") {
          const trimmed = data.resolverUrl.trim();
          if (trimmed) setResolverUrl(trimmed);
        }
      })
      .catch(() => {
        // Pure static mode
      });
    return () => {
      cancelled = true;
    };
  }, [resolverUrl]);

  const loadCatalog = useCallback(async () => {
    setCatalogLoading(true);
    setCatalogError(false);
    try {
      const resp = await fetch("./data/catalog.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as CatalogData;
      setCatalog(data);
    } catch {
      setCatalogError(true);
    } finally {
      setCatalogLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  // Fetch database last-updated timestamp (uncached)
  useEffect(() => {
    let cancelled = false;
    fetch("./data/meta.json", { cache: "no-store" })
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data: { updatedAt?: unknown } | null) => {
        if (!cancelled && data && typeof data.updatedAt === "string") {
          setUpdatedAt(data.updatedAt.trim());
        }
      })
      .catch(() => {
        // Optional timestamp file
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onHashChange = () => {
      setRoute(parseRoute());
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  // Load product detail lazily when viewing #/product/:id
  const currentProductId = route.view === "product" ? route.productId : "";
  useEffect(() => {
    if (!currentProductId) {
      setActiveProduct(null);
      return;
    }

    const cached = detailCacheRef.current.get(currentProductId);
    if (cached && detailRetryTick === 0) {
      setActiveProduct(cached);
      setDetailError(false);
      setDetailLoading(false);
      return;
    }

    let cancelled = false;
    setDetailLoading(true);
    setDetailError(false);
    fetch(`./data/products/${encodeURIComponent(currentProductId)}.json`)
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.json() as Promise<ProductDetail>;
      })
      .then((detail) => {
        if (cancelled) return;
        detailCacheRef.current.set(detail.id, detail);
        setActiveProduct(detail);
        setDetailRetryTick(0);
      })
      .catch(() => {
        if (!cancelled) setDetailError(true);
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [currentProductId, detailRetryTick]);

  const activeNav: NavSection =
    route.view === "releases"
      ? "releases"
      : route.view === "modules"
        ? "modules"
        : route.view === "arb"
          ? "arb"
          : "products";

  const handleNavChange = useCallback(
    (section: NavSection) => {
      setSearchQuery("");
      if (section === "arb") {
        navigate({ view: "arb", productId: "", version: "" });
      } else {
        navigate({ view: section });
      }
    },
    [navigate]
  );

  const handleOpenProduct = useCallback(
    (productId: string) => {
      setSearchQuery("");
      setDetailRetryTick(0);
      navigate({ view: "product", productId, tab: "releases", version: "" });
    },
    [navigate]
  );

  const handleOpenRelease = useCallback(
    (productId: string, version: string) => {
      setSearchQuery("");
      setDetailRetryTick(0);
      navigate({ view: "product", productId, tab: "releases", version });
    },
    [navigate]
  );

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <AppShell
        activeNav={activeNav}
        onNavigate={handleNavChange}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        mode={mode}
        onToggleMode={handleToggleMode}
        updatedAt={updatedAt}
      >
        {catalogLoading ? (
          <Box sx={{ display: "flex", justifyContent: "center", py: 12 }}>
            <CircularProgress size={30} />
          </Box>
        ) : catalogError || !catalog ? (
          <Box sx={{ py: 4, maxWidth: 460 }}>
            <Alert
              severity="error"
              action={
                <Button color="inherit" size="small" onClick={() => void loadCatalog()}>
                  {t("retry")}
                </Button>
              }
            >
              {t("loadFailed")}
            </Alert>
          </Box>
        ) : route.view === "products" ? (
          <ProductsDbView
            catalog={catalog}
            searchQuery={searchQuery}
            onOpenProduct={handleOpenProduct}
          />
        ) : route.view === "releases" ? (
          <ReleasesDbView
            seriesList={catalog.series}
            searchQuery={searchQuery}
            onOpenRelease={handleOpenRelease}
          />
        ) : route.view === "modules" ? (
          <ModulesDbView
            seriesList={catalog.series}
            searchQuery={searchQuery}
            onOpenProduct={handleOpenProduct}
          />
        ) : route.view === "arb" ? (
          <ArbCheckerView
            catalog={catalog}
            initialProductId={route.productId}
            initialVersion={route.version}
            onSelectTarget={(productId, version) =>
              navigate({ view: "arb", productId, version }, true)
            }
            onOpenRelease={handleOpenRelease}
          />
        ) : (
          <ProductDetailView
            product={activeProduct}
            loading={detailLoading}
            error={detailError}
            onRetry={() => setDetailRetryTick((n) => n + 1)}
            onBack={() => {
              setSearchQuery("");
              navigate({ view: "products" });
            }}
            activeTab={route.tab}
            onTabChange={(tab) =>
              navigate(
                {
                  view: "product",
                  productId: route.productId,
                  tab,
                  version: route.version,
                },
                true
              )
            }
            selectedVersion={route.version}
            onSelectVersion={(version) =>
              navigate(
                {
                  view: "product",
                  productId: route.productId,
                  tab: "releases",
                  version,
                },
                true
              )
            }
            searchQuery={searchQuery}
            resolverUrl={resolverUrl}
            onOpenArbCheck={(productId, version) =>
              navigate({ view: "arb", productId, version })
            }
          />
        )}
      </AppShell>
    </ThemeProvider>
  );
}

export default App;
