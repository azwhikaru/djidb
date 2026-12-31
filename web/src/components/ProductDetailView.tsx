import ArrowBackRoundedIcon from "@mui/icons-material/ArrowBackRounded";
import CloseRoundedIcon from "@mui/icons-material/CloseRounded";
import DescriptionRoundedIcon from "@mui/icons-material/DescriptionRounded";
import DownloadRoundedIcon from "@mui/icons-material/DownloadRounded";
import FolderZipRoundedIcon from "@mui/icons-material/FolderZipRounded";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  IconButton,
  LinearProgress,
  Paper,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TableSortLabel,
  Tabs,
  Tooltip,
  Typography,
  useTheme,
} from "@mui/material";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { normalizeLang } from "../i18n";
import { MONO_STACK } from "../theme";
import type { FirmwareRelease, HistoricalModule, ProductDetail } from "../types";
import { formatArbLabel, parseArbIndex } from "../utils/arb";
import { compareVersions, formatBytes, pickReleaseNote } from "../utils/format";
import { matchesModuleItem } from "../utils/search";
import { downloadFullPackage, type PackageProgress } from "../utils/tarPacker";
import {
  EncryptionBadge,
  EncryptionFilterToggle,
  encryptionSortRank,
  type EncryptionFilterValue,
} from "./EncryptionBadge";
import { ModuleHelpIcon } from "./ModuleHelpIcon";
import { ProductThumb } from "./ProductThumb";

type HistSortKey = "moduleId" | "version" | "buildDate" | "arTag" | "encryption";

interface ProductDetailViewProps {
  product: ProductDetail | null;
  loading: boolean;
  error: boolean;
  onRetry: () => void;
  onBack: () => void;
  activeTab: "releases" | "history";
  onTabChange: (tab: "releases" | "history") => void;
  selectedVersion: string;
  onSelectVersion: (version: string) => void;
  searchQuery: string;
  resolverUrl: string;
  onOpenArbCheck?: (productId: string, version: string) => void;
}

export function ProductDetailView({
  product,
  loading,
  error,
  onRetry,
  onBack,
  activeTab,
  onTabChange,
  selectedVersion,
  onSelectVersion,
  searchQuery,
  resolverUrl,
  onOpenArbCheck,
}: ProductDetailViewProps) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;
  const lang = normalizeLang(i18n.language);

  const abortRef = useRef<AbortController | null>(null);
  const [packing, setPacking] = useState(false);
  const [progress, setProgress] = useState<PackageProgress | null>(null);
  const [packError, setPackError] = useState(false);

  const [selectedModFilter, setSelectedModFilter] = useState("__all__");
  const [encFilter, setEncFilter] = useState<EncryptionFilterValue>("all");
  const [versionsExpanded, setVersionsExpanded] = useState(false);
  const [histSortKey, setHistSortKey] = useState<HistSortKey>("buildDate");
  const [histSortDir, setHistSortDir] = useState<"asc" | "desc">("desc");
  const [histPage, setHistPage] = useState(0);
  const [histRowsPerPage, setHistRowsPerPage] = useState(25);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    setPackError(false);
  }, [product?.id, selectedVersion]);

  useEffect(() => {
    setSelectedModFilter("__all__");
    setEncFilter("all");
    setVersionsExpanded(false);
    setHistPage(0);
  }, [product?.id]);

  const moduleFacets = useMemo(() => {
    if (!product) return [];
    const map = new Map<string, { id: string; name: string; count: number }>();
    for (const h of product.historicalModules || []) {
      const existing = map.get(h.moduleId);
      if (existing) {
        existing.count += 1;
        if (!existing.name && h.moduleName) existing.name = h.moduleName;
      } else {
        map.set(h.moduleId, {
          id: h.moduleId,
          name: h.moduleName,
          count: 1,
        });
      }
    }
    return [...map.values()].sort((a, b) => a.id.localeCompare(b.id));
  }, [product]);

  const filteredHistory = useMemo(() => {
    if (!product) return [];
    const list = (product.historicalModules || []).filter((h: HistoricalModule) => {
      if (selectedModFilter !== "__all__" && h.moduleId !== selectedModFilter) {
        return false;
      }
      if (encFilter === "unencrypted" && h.encrypted !== false) {
        return false;
      }
      if (encFilter === "encrypted" && h.encrypted !== true) {
        return false;
      }
      return matchesModuleItem(
        {
          moduleId: h.moduleId,
          moduleName: h.moduleName,
          version: h.version,
          buildDate: h.buildDate,
          arTag: h.arTag,
          filename: h.filename,
          encKey: h.encKey,
        },
        searchQuery
      );
    });

    return [...list].sort((a, b) => {
      let cmp = 0;
      switch (histSortKey) {
        case "moduleId":
          cmp = a.moduleId.localeCompare(b.moduleId);
          break;
        case "version":
          cmp = compareVersions(a.version, b.version);
          break;
        case "buildDate":
          cmp = (a.buildDate || "").localeCompare(b.buildDate || "");
          if (cmp === 0) cmp = compareVersions(a.version, b.version);
          break;
        case "arTag": {
          const av = parseArbIndex(a.arTag);
          const bv = parseArbIndex(b.arTag);
          if (av === null && bv === null) cmp = (a.arTag || "").localeCompare(b.arTag || "");
          else if (av === null) return 1;
          else if (bv === null) return -1;
          else cmp = av - bv;
          break;
        }
        case "encryption":
          cmp = encryptionSortRank(a.encrypted, a.encKey).localeCompare(
            encryptionSortRank(b.encrypted, b.encKey)
          );
          break;
      }
      return histSortDir === "asc" ? cmp : -cmp;
    });
  }, [product, selectedModFilter, encFilter, searchQuery, histSortKey, histSortDir]);

  if (loading) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", py: 12 }}>
        <CircularProgress size={30} />
      </Box>
    );
  }

  if (error) {
    return (
      <Box sx={{ py: 4, maxWidth: 460 }}>
        <Alert
          severity="error"
          action={
            <Button color="inherit" size="small" onClick={onRetry}>
              {t("retry")}
            </Button>
          }
        >
          {t("loadFailed")}
        </Alert>
      </Box>
    );
  }

  const hasReleases = Boolean(product && product.releases.length > 0);
  const hasHistory = Boolean(
    product && (product.historicalModules || []).length > 0
  );

  if (!product || (!hasReleases && !hasHistory)) {
    return (
      <Typography color="text.secondary" sx={{ py: 8, textAlign: "center" }}>
        {t("empty")}
      </Typography>
    );
  }

  const effectiveTab: "releases" | "history" =
    !hasReleases && hasHistory ? "history" : activeTab;

  const activeIdx = hasReleases
    ? Math.max(
        0,
        product.releases.findIndex((r) => r.version === selectedVersion)
      )
    : 0;
  const activeRelease: FirmwareRelease | null = hasReleases
    ? product.releases[activeIdx] || product.releases[0]
    : null;
  const releaseNote = activeRelease
    ? pickReleaseNote(activeRelease.notes, lang)
    : "";

  const handleDownloadPackage = async () => {
    if (
      !activeRelease ||
      !resolverUrl ||
      packing ||
      activeRelease.modules.length === 0
    ) {
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setPacking(true);
    setPackError(false);
    setProgress({
      fileIndex: 0,
      totalFiles:
        activeRelease.modules.length +
        (activeRelease.cfgFilename && activeRelease.cfgDownloadUrl ? 1 : 0),
      loadedBytes: 0,
      totalBytes: activeRelease.totalSize,
      percent: 0,
    });
    try {
      await downloadFullPackage({
        productId: product.id,
        release: activeRelease,
        resolverUrl,
        signal: controller.signal,
        onProgress: setProgress,
      });
    } catch (err) {
      const isAbort = err instanceof DOMException && err.name === "AbortError";
      if (!isAbort) setPackError(true);
    } finally {
      abortRef.current = null;
      setPacking(false);
      setProgress(null);
    }
  };

  const handleHistSort = (key: HistSortKey) => {
    if (histSortKey === key) {
      setHistSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setHistSortKey(key);
      setHistSortDir(
        key === "moduleId" || key === "arTag" || key === "encryption" ? "asc" : "desc"
      );
    }
    setHistPage(0);
  };

  const safeHistPage = Math.min(
    histPage,
    Math.max(0, Math.ceil(filteredHistory.length / histRowsPerPage) - 1)
  );
  const pagedHistory = filteredHistory.slice(
    safeHistPage * histRowsPerPage,
    (safeHistPage + 1) * histRowsPerPage
  );

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {/* MD3 Header */}
      <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1.25 }}>
        <Tooltip title={t("backToProducts")}>
          <IconButton
            onClick={onBack}
            aria-label={t("backToProducts")}
            sx={{
              bgcolor: md3.surfaceContainer,
              border: 1,
              borderColor: md3.outlineVariant,
            }}
          >
            <ArrowBackRoundedIcon fontSize="small" />
          </IconButton>
        </Tooltip>

        <ProductThumb
          productId={product.id}
          name={product.name}
          hasImage={product.hasImage}
          size={52}
        />

        <Typography variant="h5" component="h2" sx={{ fontWeight: 500 }}>
          {product.name}
        </Typography>
        <Chip
          size="small"
          label={product.id}
          variant="outlined"
          sx={{ fontFamily: MONO_STACK }}
        />
        <Chip size="small" label={product.series} />
      </Box>

      {/* MD3 Tabs */}
      <Box sx={{ borderBottom: 1, borderColor: md3.outlineVariant }}>
        <Tabs
          value={effectiveTab}
          onChange={(_e, val: "releases" | "history") => onTabChange(val)}
        >
          <Tab
            value="releases"
            label={`${t("tabReleases")} (${product.releases.length})`}
          />
          <Tab
            value="history"
            label={`${t("tabHistory")} (${(product.historicalModules || []).length})`}
          />
        </Tabs>
      </Box>

      {effectiveTab === "releases" && activeRelease ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {/* Naturally wrapped MD3 version chips (zero horizontal scrollbar) */}
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, alignItems: "center" }}>
            {(versionsExpanded || product.releases.length <= 12
              ? product.releases
              : product.releases.slice(0, 10)
            ).map((rel) => {
              const selected = rel.version === activeRelease.version;
              return (
                <Chip
                  key={rel.version}
                  size="small"
                  label={
                    rel.releasedTime
                      ? rel.antirollback !== ""
                        ? `${rel.version} (${rel.releasedTime}, ARB ${rel.antirollback})`
                        : `${rel.version} (${rel.releasedTime})`
                      : rel.antirollback !== ""
                        ? `${rel.version} (ARB ${rel.antirollback})`
                        : rel.version
                  }
                  color={selected ? "primary" : "default"}
                  variant={selected ? "filled" : "outlined"}
                  onClick={() => onSelectVersion(rel.version)}
                  sx={{ fontFamily: MONO_STACK, height: 30 }}
                />
              );
            })}
            {product.releases.length > 12 && !versionsExpanded && (
              <Chip
                size="small"
                label={`+${product.releases.length - 10}`}
                variant="outlined"
                onClick={() => setVersionsExpanded(true)}
                sx={{ fontFamily: MONO_STACK, height: 30 }}
              />
            )}
            {product.releases.length > 12 && versionsExpanded && activeIdx >= 0 && (
              <Chip
                size="small"
                label="−"
                variant="outlined"
                onClick={() => setVersionsExpanded(false)}
                sx={{ fontFamily: MONO_STACK, height: 30 }}
              />
            )}
          </Box>

          {/* Full-width MD3 Release Card */}
          <Paper
            variant="outlined"
            sx={{
              p: { xs: 2, md: 2.5 },
              borderRadius: "12px",
              bgcolor: "background.paper",
              display: "flex",
              flexDirection: "column",
              gap: 1.75,
            }}
          >
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 1.5,
              }}
            >
              <Typography
                variant="h6"
                sx={{ fontFamily: MONO_STACK, fontWeight: 600 }}
              >
                {activeRelease.version}
              </Typography>
              {activeRelease.releasedTime && (
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ fontFamily: MONO_STACK }}
                >
                  {activeRelease.releasedTime}
                </Typography>
              )}
              {activeRelease.totalSize > 0 && (
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ fontFamily: MONO_STACK }}
                >
                  {formatBytes(activeRelease.totalSize)}
                </Typography>
              )}
              {activeRelease.antirollback !== "" && (
                <Tooltip title={t("navArb")}>
                  <Chip
                    size="small"
                    label={formatArbLabel(activeRelease.antirollback)}
                    variant="outlined"
                    onClick={
                      onOpenArbCheck
                        ? () => onOpenArbCheck(product.id, activeRelease.version)
                        : undefined
                    }
                    sx={{ fontFamily: MONO_STACK, height: 24, fontSize: "0.75rem" }}
                  />
                </Tooltip>
              )}

              <Box sx={{ flexGrow: 1 }} />

              {activeRelease.cfgDownloadUrl && (
                <Button
                  size="small"
                  variant="outlined"
                  component="a"
                  href={activeRelease.cfgDownloadUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  startIcon={<DescriptionRoundedIcon fontSize="small" />}
                >
                  {t("configFile")}
                </Button>
              )}

              {resolverUrl && activeRelease.modules.length > 0 && (
                packing ? (
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                    <Typography
                      variant="caption"
                      sx={{ fontFamily: MONO_STACK, fontWeight: 600 }}
                    >
                      {progress
                        ? `${progress.fileIndex}/${progress.totalFiles} (${progress.percent}%)`
                        : "0%"}
                    </Typography>
                    <IconButton
                      size="small"
                      onClick={() => abortRef.current?.abort()}
                      aria-label={t("cancel")}
                      sx={{ border: 1, borderColor: md3.outlineVariant }}
                    >
                      <CloseRoundedIcon fontSize="small" />
                    </IconButton>
                  </Box>
                ) : (
                  <Button
                    size="small"
                    variant="contained"
                    startIcon={<FolderZipRoundedIcon fontSize="small" />}
                    onClick={() => void handleDownloadPackage()}
                  >
                    {t("downloadPackage")}
                  </Button>
                )
              )}
            </Box>

            {packing && progress && (
              <LinearProgress
                variant={progress.percent > 0 ? "determinate" : "indeterminate"}
                value={progress.percent}
                sx={{ borderRadius: 2, height: 4 }}
              />
            )}

            {packError && (
              <Alert severity="error" onClose={() => setPackError(false)}>
                {t("packageFailed")}
              </Alert>
            )}

            {releaseNote && (
              <Box
                sx={{
                  p: 1.75,
                  borderRadius: "8px",
                  bgcolor: md3.surfaceContainerLow,
                }}
              >
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ fontWeight: 600, display: "block", mb: 0.75 }}
                >
                  {t("releaseNotes")}
                </Typography>
                <Typography
                  variant="body2"
                  sx={{ whiteSpace: "pre-wrap", lineHeight: 1.65 }}
                >
                  {releaseNote}
                </Typography>
              </Box>
            )}
          </Paper>

          {/* Full-width Modules Table (no horizontal clipping at 1280px) */}
          <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
            <TableContainer>
              <Table size="small" sx={{ tableLayout: "fixed", width: "100%" }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: { xs: "36%", sm: "22%" } }}>
                      {t("colModule")}
                    </TableCell>
                    <TableCell sx={{ width: { xs: "26%", sm: "14%" } }}>
                      {t("colVersion")}
                    </TableCell>
                    <TableCell align="right" sx={{ width: { xs: "18%", sm: "10%" } }}>
                      {t("colSize")}
                    </TableCell>
                    <TableCell
                      align="center"
                      sx={{
                        display: { xs: "none", sm: "table-cell" },
                        width: "8%",
                      }}
                    >
                      {t("colEncryption")}
                    </TableCell>
                    <TableCell
                      sx={{
                        display: { xs: "none", sm: "table-cell" },
                        width: "33%",
                      }}
                    >
                      {t("colFile")}
                    </TableCell>
                    <TableCell
                      align="right"
                      sx={{ width: { xs: "20%", sm: "13%" }, whiteSpace: "nowrap" }}
                    >
                      <Box
                        component="span"
                        sx={{
                          display: "inline-flex",
                          alignItems: "center",
                          verticalAlign: "middle",
                        }}
                      >
                        {t("colDownload")}
                        <ModuleHelpIcon />
                      </Box>
                    </TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {activeRelease.modules.map((mod, idx) => (
                    <TableRow key={`${mod.id}-${mod.filename}-${idx}`} hover>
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
                          sx={{ fontFamily: MONO_STACK, fontWeight: 600, mr: 1 }}
                        >
                          {mod.id}
                        </Typography>
                        <Typography
                          component="span"
                          variant="body2"
                          color="text.secondary"
                        >
                          {mod.name}
                        </Typography>
                      </TableCell>
                      <TableCell
                        sx={{
                          fontFamily: MONO_STACK,
                          fontSize: "0.82rem",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {mod.version}
                      </TableCell>
                      <TableCell
                        align="right"
                        sx={{
                          fontFamily: MONO_STACK,
                          fontSize: "0.82rem",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {formatBytes(mod.size)}
                      </TableCell>
                      <TableCell
                        align="center"
                        sx={{ display: { xs: "none", sm: "table-cell" } }}
                      >
                        <EncryptionBadge encrypted={mod.encrypted} encKey={mod.encKey} />
                      </TableCell>
                      <TableCell
                        sx={{
                          display: { xs: "none", sm: "table-cell" },
                          fontFamily: MONO_STACK,
                          fontSize: "0.78rem",
                          color: "text.secondary",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        <Tooltip title={mod.filename} placement="top-start">
                          <span>{mod.filename}</span>
                        </Tooltip>
                      </TableCell>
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
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Paper>
        </Box>
      ) : (
        /* Historical Modules Tab */
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Box
            sx={{
              display: "flex",
              alignItems: "flex-start",
              justifyContent: "space-between",
              gap: 1.5,
            }}
          >
            <Box
              sx={{
                flex: 1,
                minWidth: 0,
                display: "flex",
                flexWrap: "wrap",
                gap: 0.75,
                alignItems: "center",
              }}
            >
              <Chip
                size="small"
                label={`${t("all")} (${(product.historicalModules || []).length})`}
                color={selectedModFilter === "__all__" ? "primary" : "default"}
                variant={selectedModFilter === "__all__" ? "filled" : "outlined"}
                onClick={() => {
                  setSelectedModFilter("__all__");
                  setHistPage(0);
                }}
                sx={{ height: 28 }}
              />
              {moduleFacets.map((f) => {
                const label = f.name
                  ? `${f.id} ${f.name} (${f.count})`
                  : `${f.id} (${f.count})`;
                return (
                  <Chip
                    key={f.id}
                    size="small"
                    label={label}
                    color={selectedModFilter === f.id ? "primary" : "default"}
                    variant={selectedModFilter === f.id ? "filled" : "outlined"}
                    onClick={() => {
                      setSelectedModFilter(selectedModFilter === f.id ? "__all__" : f.id);
                      setHistPage(0);
                    }}
                    sx={{ fontFamily: MONO_STACK, height: 28 }}
                  />
                );
              })}
            </Box>
            <EncryptionFilterToggle
              value={encFilter}
              onChange={(next) => {
                setEncFilter(next);
                setHistPage(0);
              }}
            />
          </Box>

          <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
            <TableContainer>
              <Table size="small" sx={{ tableLayout: "fixed", width: "100%" }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: { xs: "34%", sm: "19%" } }}>
                      <TableSortLabel
                        active={histSortKey === "moduleId"}
                        direction={histSortKey === "moduleId" ? histSortDir : "asc"}
                        onClick={() => handleHistSort("moduleId")}
                      >
                        {t("colModule")}
                      </TableSortLabel>
                    </TableCell>
                    <TableCell sx={{ width: { xs: "26%", sm: "14%" } }}>
                      <TableSortLabel
                        active={histSortKey === "version"}
                        direction={histSortKey === "version" ? histSortDir : "desc"}
                        onClick={() => handleHistSort("version")}
                      >
                        {t("colVersion")}
                      </TableSortLabel>
                    </TableCell>
                    <TableCell sx={{ width: { xs: "20%", sm: "12%" } }}>
                      <TableSortLabel
                        active={histSortKey === "buildDate"}
                        direction={histSortKey === "buildDate" ? histSortDir : "desc"}
                        onClick={() => handleHistSort("buildDate")}
                      >
                        {t("colBuildDate")}
                      </TableSortLabel>
                    </TableCell>
                    <TableCell
                      align="center"
                      sx={{
                        display: { xs: "none", md: "table-cell" },
                        width: "7%",
                      }}
                    >
                      <TableSortLabel
                        active={histSortKey === "arTag"}
                        direction={histSortKey === "arTag" ? histSortDir : "asc"}
                        onClick={() => handleHistSort("arTag")}
                      >
                        {t("colArb")}
                      </TableSortLabel>
                    </TableCell>
                    <TableCell
                      align="center"
                      sx={{
                        display: { xs: "none", sm: "table-cell" },
                        width: "8%",
                      }}
                    >
                      <TableSortLabel
                        active={histSortKey === "encryption"}
                        direction={histSortKey === "encryption" ? histSortDir : "asc"}
                        onClick={() => handleHistSort("encryption")}
                      >
                        {t("colEncryption")}
                      </TableSortLabel>
                    </TableCell>
                    <TableCell
                      sx={{
                        display: { xs: "none", sm: "table-cell" },
                        width: "28%",
                      }}
                    >
                      {t("colFile")}
                    </TableCell>
                    <TableCell
                      align="right"
                      sx={{ width: { xs: "20%", sm: "12%" }, whiteSpace: "nowrap" }}
                    >
                      <Box
                        component="span"
                        sx={{
                          display: "inline-flex",
                          alignItems: "center",
                          verticalAlign: "middle",
                        }}
                      >
                        {t("colDownload")}
                        <ModuleHelpIcon />
                      </Box>
                    </TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {pagedHistory.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={7} align="center" sx={{ py: 6 }}>
                        <Typography color="text.secondary">{t("empty")}</Typography>
                      </TableCell>
                    </TableRow>
                  ) : (
                    pagedHistory.map((h) => (
                      <TableRow key={`${h.moduleId}-${h.version}`} hover>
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
                            {h.moduleId}
                          </Typography>
                          <Typography
                            component="span"
                            variant="body2"
                            color="text.secondary"
                          >
                            {h.moduleName}
                          </Typography>
                        </TableCell>
                        <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.82rem" }}>
                          {h.version}
                        </TableCell>
                        <TableCell
                          sx={{
                            fontFamily: MONO_STACK,
                            fontSize: "0.82rem",
                            color: "text.secondary",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {h.buildDate || "—"}
                        </TableCell>
                        {(() => {
                          const arbNum = parseArbIndex(h.arTag);
                          return (
                            <TableCell
                              align="center"
                              sx={{
                                display: { xs: "none", md: "table-cell" },
                                fontFamily: MONO_STACK,
                                fontSize: "0.82rem",
                                color: arbNum !== null || h.arTag ? "text.primary" : "text.secondary",
                              }}
                            >
                              {arbNum !== null ? arbNum : h.arTag || "—"}
                            </TableCell>
                          );
                        })()}
                        <TableCell
                          align="center"
                          sx={{ display: { xs: "none", sm: "table-cell" } }}
                        >
                          <EncryptionBadge encrypted={h.encrypted} encKey={h.encKey} />
                        </TableCell>
                        <TableCell
                          sx={{
                            display: { xs: "none", sm: "table-cell" },
                            fontFamily: MONO_STACK,
                            fontSize: "0.78rem",
                            color: "text.secondary",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          <Tooltip title={h.filename} placement="top-start">
                            <span>{h.filename}</span>
                          </Tooltip>
                        </TableCell>
                        <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                          <Button
                            size="small"
                            component="a"
                            href={h.downloadUrl}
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

            <TablePagination
              component="div"
              count={filteredHistory.length}
              page={safeHistPage}
              onPageChange={(_e, next) => setHistPage(next)}
              rowsPerPage={histRowsPerPage}
              onRowsPerPageChange={(e) => {
                setHistRowsPerPage(Number.parseInt(e.target.value, 10));
                setHistPage(0);
              }}
              rowsPerPageOptions={[25, 50, 100]}
              sx={{ borderTop: 1, borderColor: md3.outlineVariant }}
            />
          </Paper>
        </Box>
      )}
    </Box>
  );
}
