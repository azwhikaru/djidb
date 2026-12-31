import ArrowUpwardRoundedIcon from "@mui/icons-material/ArrowUpwardRounded";
import BlockRoundedIcon from "@mui/icons-material/BlockRounded";
import CheckCircleOutlineRoundedIcon from "@mui/icons-material/CheckCircleOutlineRounded";
import DownloadRoundedIcon from "@mui/icons-material/DownloadRounded";
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tabs,
  TextField,
  Typography,
  useTheme,
  type SelectChangeEvent,
} from "@mui/material";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { MONO_STACK } from "../theme";
import type { CatalogData, CatalogProduct, ProductDetail } from "../types";
import {
  checkArbCompatibility,
  formatArbLabel,
  parseArbIndex,
  type ArbCompatStatus,
} from "../utils/arb";
import { compareVersions, formatBytes } from "../utils/format";
import { matchesProduct } from "../utils/search";
import { EncryptionBadge } from "./EncryptionBadge";
import { ProductThumb } from "./ProductThumb";

type ArbFilter = "all" | "flashable" | "blocked";

interface ArbCheckerViewProps {
  catalog: CatalogData;
  initialProductId: string;
  initialVersion: string;
  onSelectTarget: (productId: string, version: string) => void;
  onOpenRelease: (productId: string, version: string) => void;
}

const detailCache = new Map<string, ProductDetail>();

export function ArbCheckerView({
  catalog,
  initialProductId,
  initialVersion,
  onSelectTarget,
  onOpenRelease,
}: ArbCheckerViewProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;
  const isDark = theme.palette.mode === "dark";

  const okColor = isDark ? "#81C995" : "#188038";
  const upgradeColor = theme.palette.primary.main;
  const blockedColor = isDark ? "#F28B82" : "#D93025";

  const [selectedId, setSelectedId] = useState(initialProductId);
  const [selectedVersion, setSelectedVersion] = useState(initialVersion);
  const [currentArb, setCurrentArb] = useState<number>(0);
  const [arbInputText, setArbInputText] = useState<string>("0");
  const [activeTab, setActiveTab] = useState<"releases" | "history">("releases");
  const [statusFilter, setStatusFilter] = useState<ArbFilter>("all");
  const [modFilter, setModFilter] = useState("__all__");

  const [detail, setDetail] = useState<ProductDetail | null>(() =>
    initialProductId ? detailCache.get(initialProductId) || null : null
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    setSelectedId(initialProductId);
    setSelectedVersion(initialVersion);
    setStatusFilter("all");
    setModFilter("__all__");
  }, [initialProductId, initialVersion]);

  const selectedProduct = useMemo(
    () => catalog.products.find((p) => p.id === selectedId) || null,
    [catalog.products, selectedId]
  );

  const quickProducts = useMemo(() => {
    const withArb = catalog.products.filter((p) => {
      const idx = parseArbIndex(p.latestArb);
      return idx !== null && idx >= 1 && p.releaseCount > 0;
    });
    withArb.sort((a, b) => {
      const da = a.latestDate || "";
      const db = b.latestDate || "";
      if (da !== db) return db.localeCompare(da);
      return (parseArbIndex(b.latestArb) ?? 0) - (parseArbIndex(a.latestArb) ?? 0);
    });
    return withArb.slice(0, 8);
  }, [catalog.products]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      setLoading(false);
      setError(false);
      return;
    }

    const cached = detailCache.get(selectedId);
    if (cached && retryTick === 0) {
      setDetail(cached);
      setError(false);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(false);
    fetch(`./data/products/${encodeURIComponent(selectedId)}.json`)
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.json() as Promise<ProductDetail>;
      })
      .then((data) => {
        if (cancelled) return;
        detailCache.set(data.id, data);
        setDetail(data);
        setRetryTick(0);
      })
      .catch(() => {
        if (!cancelled) setError(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId, retryTick]);

  // Sync default version & current ARB when detail loads
  useEffect(() => {
    if (!detail) return;
    const arbHist = (detail.historicalModules || []).filter(
      (h) => parseArbIndex(h.arTag) !== null
    );
    if (detail.releases.length > 0) {
      setActiveTab("releases");
      if (selectedVersion && selectedVersion !== "__custom__") {
        const matched = detail.releases.find((r) => r.version === selectedVersion);
        if (matched) {
          const parsed = parseArbIndex(matched.antirollback) ?? 0;
          setCurrentArb(parsed);
          setArbInputText(String(parsed));
          return;
        }
      }
      if (selectedVersion === "__custom__") return;
      const latest = detail.releases[0];
      const parsed = parseArbIndex(latest.antirollback) ?? 0;
      setSelectedVersion(latest.version);
      setCurrentArb(parsed);
      setArbInputText(String(parsed));
    } else if (arbHist.length > 0) {
      setActiveTab("history");
      const maxArb = Math.max(
        ...arbHist.map((h) => parseArbIndex(h.arTag) ?? 0)
      );
      setSelectedVersion("__custom__");
      setCurrentArb(maxArb);
      setArbInputText(String(maxArb));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail?.id]);

  const releaseRows = useMemo(() => {
    if (!detail) return [];
    return detail.releases.map((r) => {
      const arb = parseArbIndex(r.antirollback);
      const status = checkArbCompatibility(currentArb, arb);
      return { release: r, arb, status };
    });
  }, [detail, currentArb]);

  const arbHistoryRows = useMemo(() => {
    if (!detail) return [];
    return (detail.historicalModules || [])
      .map((h) => {
        const arb = parseArbIndex(h.arTag);
        return { mod: h, arb, status: checkArbCompatibility(currentArb, arb) };
      })
      .filter((row) => row.arb !== null)
      .sort((a, b) => {
        const dt = (b.mod.buildDate || "").localeCompare(a.mod.buildDate || "");
        if (dt !== 0) return dt;
        return compareVersions(b.mod.version, a.mod.version);
      });
  }, [detail, currentArb]);

  const histModuleFacets = useMemo(() => {
    const map = new Map<string, { id: string; name: string; count: number }>();
    for (const row of arbHistoryRows) {
      const existing = map.get(row.mod.moduleId);
      if (existing) {
        existing.count += 1;
        if (!existing.name && row.mod.moduleName) existing.name = row.mod.moduleName;
      } else {
        map.set(row.mod.moduleId, {
          id: row.mod.moduleId,
          name: row.mod.moduleName,
          count: 1,
        });
      }
    }
    return [...map.values()].sort((a, b) => a.id.localeCompare(b.id));
  }, [arbHistoryRows]);

  const effectiveTab: "releases" | "history" =
    detail && detail.releases.length === 0 && arbHistoryRows.length > 0
      ? "history"
      : activeTab;

  const matchesFilter = (status: ArbCompatStatus): boolean => {
    if (statusFilter === "all") return true;
    if (statusFilter === "flashable") return status === "same" || status === "upgrade";
    return status === "blocked";
  };

  const filteredReleases = useMemo(
    () => releaseRows.filter((row) => matchesFilter(row.status)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [releaseRows, statusFilter]
  );

  const filteredHistory = useMemo(
    () =>
      arbHistoryRows.filter((row) => {
        if (modFilter !== "__all__" && row.mod.moduleId !== modFilter) return false;
        return matchesFilter(row.status);
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [arbHistoryRows, modFilter, statusFilter]
  );

  const handleModelChange = (_e: unknown, next: CatalogProduct | null) => {
    const nextId = next ? next.id : "";
    setSelectedId(nextId);
    setSelectedVersion("");
    setStatusFilter("all");
    setModFilter("__all__");
    if (!nextId) {
      setDetail(null);
      onSelectTarget("", "");
      return;
    }
    onSelectTarget(nextId, "");
  };

  const handleVersionChange = (event: SelectChangeEvent<string>) => {
    const val = event.target.value;
    setSelectedVersion(val);
    if (val === "__custom__" || !detail) return;
    const matched = detail.releases.find((r) => r.version === val);
    if (matched) {
      const parsed = parseArbIndex(matched.antirollback) ?? 0;
      setCurrentArb(parsed);
      setArbInputText(String(parsed));
      onSelectTarget(detail.id, matched.version);
    }
  };

  const renderStatusCell = (status: ArbCompatStatus) => {
    if (status === "same") {
      return (
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, whiteSpace: "nowrap" }}>
          <CheckCircleOutlineRoundedIcon sx={{ fontSize: 16, flexShrink: 0, color: okColor }} />
          <Typography
            component="span"
            variant="body2"
            sx={{ color: okColor, fontWeight: 500, fontSize: "0.82rem", lineHeight: 1.2 }}
          >
            {t("arbStatusSame")}
          </Typography>
        </Box>
      );
    }
    if (status === "upgrade") {
      return (
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, whiteSpace: "nowrap" }}>
          <ArrowUpwardRoundedIcon sx={{ fontSize: 16, flexShrink: 0, color: upgradeColor }} />
          <Typography
            component="span"
            variant="body2"
            sx={{ color: upgradeColor, fontWeight: 500, fontSize: "0.82rem", lineHeight: 1.2 }}
          >
            {t("arbStatusUpgrade")}
          </Typography>
        </Box>
      );
    }
    if (status === "blocked") {
      return (
        <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, whiteSpace: "nowrap" }}>
          <BlockRoundedIcon sx={{ fontSize: 16, flexShrink: 0, color: blockedColor }} />
          <Typography
            component="span"
            variant="body2"
            sx={{ color: blockedColor, fontWeight: 500, fontSize: "0.82rem", lineHeight: 1.2 }}
          >
            {t("arbStatusBlocked")}
          </Typography>
        </Box>
      );
    }
    return (
      <Typography variant="caption" color="text.secondary" sx={{ fontFamily: MONO_STACK }}>
        —
      </Typography>
    );
  };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {/* Clean Top Input Row */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: {
            xs: "1fr",
            sm: "minmax(0, 1fr) minmax(0, 1fr)",
            md: "minmax(0, 1.4fr) minmax(0, 1.2fr) 120px",
          },
          gap: 1.5,
          alignItems: "center",
        }}
      >
        <Autocomplete<CatalogProduct>
          fullWidth
          size="small"
          options={catalog.products}
          value={selectedProduct}
          onChange={handleModelChange}
          getOptionLabel={(opt) => `${opt.name} (${opt.id})`}
          isOptionEqualToValue={(a, b) => a.id === b.id}
          filterOptions={(options, state) =>
            options.filter((opt) => matchesProduct(opt, state.inputValue))
          }
          ListboxProps={{ style: { maxHeight: 360 } }}
          renderOption={(props, opt) => {
            const { key, ...rest } = props;
            return (
              <Box
                component="li"
                key={key}
                {...rest}
                sx={{ display: "flex", alignItems: "center", gap: 1.25, py: 0.75 }}
              >
                <ProductThumb
                  productId={opt.id}
                  name={opt.name}
                  hasImage={opt.hasImage}
                  size={28}
                />
                <Typography variant="body2" noWrap sx={{ fontWeight: 500, flex: 1 }}>
                  {opt.name}
                </Typography>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ fontFamily: MONO_STACK }}
                >
                  {opt.id}
                </Typography>
              </Box>
            );
          }}
          renderInput={(params) => (
            <TextField
              {...params}
              fullWidth
              label={t("arbSelectModel")}
              placeholder={t("searchPlaceholder")}
              sx={{
                "& .MuiInputBase-input": {
                  fontSize: "0.875rem",
                  fontVariantNumeric: "tabular-nums",
                },
              }}
            />
          )}
        />

        <FormControl
          size="small"
          fullWidth
          disabled={!detail || detail.releases.length === 0}
        >
          <InputLabel id="arb-current-version-label">
            {t("arbCurrentVersion")}
          </InputLabel>
          <Select
            labelId="arb-current-version-label"
            label={t("arbCurrentVersion")}
            value={
              detail && detail.releases.length > 0
                ? selectedVersion || "__custom__"
                : "__custom__"
            }
            onChange={handleVersionChange}
            sx={{
              fontSize: "0.875rem",
              fontVariantNumeric: "tabular-nums",
            }}
            MenuProps={{ disableScrollLock: true }}
          >
            <MenuItem
              value="__custom__"
              sx={{ fontSize: "0.875rem", fontVariantNumeric: "tabular-nums" }}
            >
              {t("arbCustomVersion")}
            </MenuItem>
            {(detail?.releases || []).map((r) => (
              <MenuItem
                key={r.version}
                value={r.version}
                sx={{ fontSize: "0.875rem", fontVariantNumeric: "tabular-nums" }}
              >
                {r.releasedTime
                  ? `${r.version} (${r.releasedTime}, ${formatArbLabel(r.antirollback)})`
                  : `${r.version} (${formatArbLabel(r.antirollback)})`}
              </MenuItem>
            ))}
          </Select>
        </FormControl>

        <TextField
          fullWidth
          size="small"
          type="number"
          label={t("arbCurrentIndex")}
          value={arbInputText}
          disabled={!selectedId}
          inputProps={{ min: 0, max: 99, step: 1 }}
          onChange={(e) => {
            const raw = e.target.value;
            setArbInputText(raw);
            if (raw.trim() === "") return;
            const num = Number.parseInt(raw, 10);
            if (Number.isInteger(num) && num >= 0 && num <= 99) {
              setCurrentArb(num);
              if (detail) {
                const matched = detail.releases.find(
                  (r) => r.version === selectedVersion
                );
                if (!matched || parseArbIndex(matched.antirollback) !== num) {
                  setSelectedVersion("__custom__");
                }
              }
            }
          }}
          onBlur={() => setArbInputText(String(currentArb))}
          sx={{
            "& .MuiInputBase-input": {
              fontSize: "0.875rem",
              fontVariantNumeric: "tabular-nums",
            },
          }}
        />
      </Box>

      {!selectedId && quickProducts.length > 0 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>
          {quickProducts.map((p) => (
            <Chip
              key={p.id}
              size="small"
              label={p.name}
              variant="outlined"
              onClick={() => {
                setSelectedId(p.id);
                setSelectedVersion("");
                onSelectTarget(p.id, "");
              }}
              sx={{ height: 28 }}
            />
          ))}
        </Box>
      )}

      {loading ? (
        <Box sx={{ display: "flex", justifyContent: "center", py: 10 }}>
          <CircularProgress size={30} />
        </Box>
      ) : error ? (
        <Box sx={{ maxWidth: 460 }}>
          <Alert
            severity="error"
            action={
              <Button color="inherit" size="small" onClick={() => setRetryTick((n) => n + 1)}>
                {t("retry")}
              </Button>
            }
          >
            {t("loadFailed")}
          </Alert>
        </Box>
      ) : !detail ? null : (
        <>
          {detail.releases.length > 0 && arbHistoryRows.length > 0 && (
            <Box sx={{ borderBottom: 1, borderColor: md3.outlineVariant }}>
              <Tabs
                value={effectiveTab}
                onChange={(_e, val: "releases" | "history") => {
                  setActiveTab(val);
                  setStatusFilter("all");
                }}
              >
                <Tab value="releases" label={`${t("tabReleases")} (${detail.releases.length})`} />
                <Tab value="history" label={`${t("tabHistory")} (${arbHistoryRows.length})`} />
              </Tabs>
            </Box>
          )}

          {/* Minimal Filter Bar */}
          <Box
            sx={{
              display: "flex",
              alignItems: "flex-start",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 1,
            }}
          >
            <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>
              {(
                [
                  ["all", t("all")],
                  ["flashable", t("arbFilterFlashable")],
                  ["blocked", t("arbFilterBlocked")],
                ] as const
              ).map(([key, label]) => (
                <Chip
                  key={key}
                  size="small"
                  label={label}
                  color={statusFilter === key ? "primary" : "default"}
                  variant={statusFilter === key ? "filled" : "outlined"}
                  onClick={() => setStatusFilter(key)}
                  sx={{ height: 28 }}
                />
              ))}
            </Box>

            {effectiveTab === "history" && histModuleFacets.length > 1 && (
              <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>
                <Chip
                  size="small"
                  label={`${t("all")} (${arbHistoryRows.length})`}
                  color={modFilter === "__all__" ? "primary" : "default"}
                  variant={modFilter === "__all__" ? "filled" : "outlined"}
                  onClick={() => setModFilter("__all__")}
                  sx={{ height: 28 }}
                />
                {histModuleFacets.map((f) => (
                  <Chip
                    key={f.id}
                    size="small"
                    label={f.name ? `${f.id} ${f.name} (${f.count})` : `${f.id} (${f.count})`}
                    color={modFilter === f.id ? "primary" : "default"}
                    variant={modFilter === f.id ? "filled" : "outlined"}
                    onClick={() => setModFilter(modFilter === f.id ? "__all__" : f.id)}
                    sx={{ fontFamily: MONO_STACK, height: 28 }}
                  />
                ))}
              </Box>
            )}
          </Box>

          {/* Compatibility Table */}
          {effectiveTab === "releases" ? (
            <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
              <TableContainer>
                <Table
                  size="small"
                  sx={{ minWidth: 540, width: "100%", tableLayout: { xs: "auto", sm: "fixed" } }}
                >
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ width: "24%" }}>{t("colVersion")}</TableCell>
                      <TableCell sx={{ width: "22%" }}>{t("colReleased")}</TableCell>
                      <TableCell align="center" sx={{ width: "14%" }}>{t("colArb")}</TableCell>
                      <TableCell sx={{ width: "22%" }}>{t("colStatus")}</TableCell>
                      <TableCell align="right" sx={{ width: "18%" }}>{t("colSize")}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {filteredReleases.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={5} align="center" sx={{ py: 6 }}>
                          <Typography color="text.secondary">{t("empty")}</Typography>
                        </TableCell>
                      </TableRow>
                    ) : (
                      filteredReleases.map(({ release, arb, status }) => (
                        <TableRow
                          key={release.version}
                          hover
                          onClick={() => onOpenRelease(detail.id, release.version)}
                          sx={{
                            cursor: "pointer",
                            opacity: status === "blocked" ? 0.65 : 1,
                          }}
                        >
                          <TableCell
                            sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem", fontWeight: 500 }}
                          >
                            {release.version}
                          </TableCell>
                          <TableCell
                            sx={{
                              fontFamily: MONO_STACK,
                              fontSize: "0.84rem",
                              color: "text.secondary",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {release.releasedTime || "—"}
                          </TableCell>
                          <TableCell
                            align="center"
                            sx={{
                              fontFamily: MONO_STACK,
                              fontSize: "0.84rem",
                              color: arb !== null ? "text.primary" : "text.secondary",
                            }}
                          >
                            {arb !== null ? arb : "—"}
                          </TableCell>
                          <TableCell>{renderStatusCell(status)}</TableCell>
                          <TableCell align="right" sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem" }}>
                            {formatBytes(release.totalSize)}
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            </Paper>
          ) : (
            <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
              <TableContainer>
                <Table
                  size="small"
                  sx={{ minWidth: 660, width: "100%", tableLayout: { xs: "auto", md: "fixed" } }}
                >
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ width: "25%" }}>{t("colModule")}</TableCell>
                      <TableCell sx={{ width: "16%" }}>{t("colVersion")}</TableCell>
                      <TableCell sx={{ width: "14%" }}>{t("colBuildDate")}</TableCell>
                      <TableCell align="center" sx={{ width: "8%" }}>{t("colArb")}</TableCell>
                      <TableCell align="center" sx={{ width: "8%" }}>{t("colEncryption")}</TableCell>
                      <TableCell sx={{ width: "17%" }}>{t("colStatus")}</TableCell>
                      <TableCell align="right" sx={{ width: "12%" }}>{t("colDownload")}</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {filteredHistory.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={7} align="center" sx={{ py: 6 }}>
                          <Typography color="text.secondary">{t("empty")}</Typography>
                        </TableCell>
                      </TableRow>
                    ) : (
                      filteredHistory.map(({ mod, arb, status }) => (
                        <TableRow
                          key={`${mod.moduleId}-${mod.version}`}
                          hover
                          sx={{ opacity: status === "blocked" ? 0.65 : 1 }}
                        >
                          <TableCell
                            sx={{
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            <Typography
                              component="span"
                              variant="body2"
                              sx={{ fontFamily: MONO_STACK, fontWeight: 600, mr: 0.75 }}
                            >
                              {mod.moduleId}
                            </Typography>
                            <Typography component="span" variant="body2" color="text.secondary">
                              {mod.moduleName}
                            </Typography>
                          </TableCell>
                          <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.82rem" }}>
                            {mod.version}
                          </TableCell>
                          <TableCell
                            sx={{
                              fontFamily: MONO_STACK,
                              fontSize: "0.82rem",
                              color: "text.secondary",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {mod.buildDate || "—"}
                          </TableCell>
                          <TableCell
                            align="center"
                            sx={{
                              fontFamily: MONO_STACK,
                              fontSize: "0.82rem",
                              color: arb !== null ? "text.primary" : "text.secondary",
                            }}
                          >
                            {arb !== null ? arb : "—"}
                          </TableCell>
                          <TableCell align="center">
                            <EncryptionBadge encrypted={mod.encrypted} encKey={mod.encKey} />
                          </TableCell>
                          <TableCell>{renderStatusCell(status)}</TableCell>
                          <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                            <Button
                              size="small"
                              component="a"
                              href={mod.downloadUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              startIcon={<DownloadRoundedIcon sx={{ fontSize: 16 }} />}
                              sx={{ px: 1, minWidth: "auto" }}
                            >
                              {t("download")}
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))
                    )}
                  </TableBody>
                </Table>
              </TableContainer>
            </Paper>
          )}
        </>
      )}
    </Box>
  );
}
