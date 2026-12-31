import DownloadRoundedIcon from "@mui/icons-material/DownloadRounded";
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TableSortLabel,
  Tooltip,
  Typography,
  useTheme,
} from "@mui/material";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { MONO_STACK } from "../theme";
import type { GlobalModulesData, GlobalModuleTuple } from "../types";
import { parseArbIndex } from "../utils/arb";
import { buildHistoricalDownloadUrl, compareVersions } from "../utils/format";
import { matchesModuleItem } from "../utils/search";
import { DbFilterBar } from "./DbFilterBar";
import {
  EncryptionBadge,
  EncryptionFilterToggle,
  encryptionSortRank,
  parseTupleEncryption,
  type EncryptionFilterValue,
} from "./EncryptionBadge";
import { ModuleHelpIcon } from "./ModuleHelpIcon";

type SortKey = "productName" | "moduleId" | "version" | "buildDate" | "arTag" | "encryption";

interface ModulesDbViewProps {
  seriesList: string[];
  searchQuery: string;
  onOpenProduct: (productId: string) => void;
}

let cachedModules: GlobalModuleTuple[] | null = null;

export function ModulesDbView({
  seriesList,
  searchQuery,
  onOpenProduct,
}: ModulesDbViewProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;

  const [items, setItems] = useState<GlobalModuleTuple[]>(cachedModules || []);
  const [loading, setLoading] = useState(!cachedModules);
  const [error, setError] = useState(false);
  const [retryTick, setRetryTick] = useState(0);

  const [activeSeries, setActiveSeries] = useState("__all__");
  const [encFilter, setEncFilter] = useState<EncryptionFilterValue>("all");
  const [sortKey, setSortKey] = useState<SortKey>("buildDate");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);

  useEffect(() => {
    if (cachedModules && retryTick === 0) return;
    let cancelled = false;
    setLoading(true);
    setError(false);
    fetch("./data/modules.json")
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.json() as Promise<GlobalModulesData>;
      })
      .then((data) => {
        if (cancelled) return;
        cachedModules = data.items || [];
        setItems(cachedModules);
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
  }, [retryTick]);

  const rows = useMemo(() => {
    const hasQuery = searchQuery.trim().length > 0;
    const filtered = items.filter((tup) => {
      if (activeSeries !== "__all__" && tup[2] !== activeSeries) {
        return false;
      }
      const encInfo = parseTupleEncryption(tup[10]);
      if (encFilter === "unencrypted" && encInfo.encrypted !== false) {
        return false;
      }
      if (encFilter === "encrypted" && encInfo.encrypted !== true) {
        return false;
      }
      return matchesModuleItem(
        {
          productId: tup[0],
          productName: tup[1],
          series: tup[2],
          moduleId: tup[3],
          moduleName: tup[4],
          version: tup[5],
          buildDate: tup[6],
          arTag: tup[7],
          filename: tup[8],
          encKey: encInfo.encKey,
        },
        searchQuery
      );
    });

    if (
      sortKey === "buildDate" &&
      sortDir === "desc" &&
      !hasQuery &&
      activeSeries === "__all__" &&
      encFilter === "all"
    ) {
      return filtered;
    }

    return [...filtered].sort((a, b) => {
      let cmp = 0;
      switch (sortKey) {
        case "productName":
          cmp = a[1].localeCompare(b[1]);
          break;
        case "moduleId":
          cmp = a[3].localeCompare(b[3]);
          break;
        case "version":
          cmp = compareVersions(a[5], b[5]);
          break;
        case "buildDate":
          cmp = (a[6] || "").localeCompare(b[6] || "");
          if (cmp === 0) cmp = compareVersions(a[5], b[5]);
          break;
        case "arTag": {
          const av = parseArbIndex(a[7]);
          const bv = parseArbIndex(b[7]);
          if (av === null && bv === null) cmp = (a[7] || "").localeCompare(b[7] || "");
          else if (av === null) return 1;
          else if (bv === null) return -1;
          else cmp = av - bv;
          break;
        }
        case "encryption": {
          const ea = parseTupleEncryption(a[10]);
          const eb = parseTupleEncryption(b[10]);
          cmp = encryptionSortRank(ea.encrypted, ea.encKey).localeCompare(
            encryptionSortRank(eb.encrypted, eb.encKey)
          );
          break;
        }
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [items, activeSeries, encFilter, searchQuery, sortKey, sortDir]);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(
        key === "productName" || key === "moduleId" || key === "arTag" || key === "encryption"
          ? "asc"
          : "desc"
      );
    }
    setPage(0);
  };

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
            <Button color="inherit" size="small" onClick={() => setRetryTick((n) => n + 1)}>
              {t("retry")}
            </Button>
          }
        >
          {t("loadFailed")}
        </Alert>
      </Box>
    );
  }

  const safePage = Math.min(page, Math.max(0, Math.ceil(rows.length / rowsPerPage) - 1));
  const pagedRows = rows.slice(safePage * rowsPerPage, (safePage + 1) * rowsPerPage);

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Box
        sx={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 1.5,
        }}
      >
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <DbFilterBar
            seriesList={seriesList}
            activeSeries={activeSeries}
            onSeriesChange={(series) => {
              setActiveSeries(series);
              setPage(0);
            }}
          />
        </Box>
        <EncryptionFilterToggle
          value={encFilter}
          onChange={(next) => {
            setEncFilter(next);
            setPage(0);
          }}
        />
      </Box>

      <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
        <TableContainer>
          <Table size="small" sx={{ tableLayout: "fixed", width: "100%" }}>
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: { xs: "28%", sm: "18%" } }}>
                  <TableSortLabel
                    active={sortKey === "productName"}
                    direction={sortKey === "productName" ? sortDir : "asc"}
                    onClick={() => handleSort("productName")}
                  >
                    {t("colProduct")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: { xs: "26%", sm: "15%" } }}>
                  <TableSortLabel
                    active={sortKey === "moduleId"}
                    direction={sortKey === "moduleId" ? sortDir : "asc"}
                    onClick={() => handleSort("moduleId")}
                  >
                    {t("colModule")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: { xs: "24%", sm: "12%" } }}>
                  <TableSortLabel
                    active={sortKey === "version"}
                    direction={sortKey === "version" ? sortDir : "desc"}
                    onClick={() => handleSort("version")}
                  >
                    {t("colVersion")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ display: { xs: "none", md: "table-cell" }, width: "11%" }}>
                  <TableSortLabel
                    active={sortKey === "buildDate"}
                    direction={sortKey === "buildDate" ? sortDir : "desc"}
                    onClick={() => handleSort("buildDate")}
                  >
                    {t("colBuildDate")}
                  </TableSortLabel>
                </TableCell>
                <TableCell
                  align="center"
                  sx={{ display: { xs: "none", lg: "table-cell" }, width: "6%" }}
                >
                  <TableSortLabel
                    active={sortKey === "arTag"}
                    direction={sortKey === "arTag" ? sortDir : "asc"}
                    onClick={() => handleSort("arTag")}
                  >
                    {t("colArb")}
                  </TableSortLabel>
                </TableCell>
                <TableCell
                  align="center"
                  sx={{ display: { xs: "none", sm: "table-cell" }, width: "8%" }}
                >
                  <TableSortLabel
                    active={sortKey === "encryption"}
                    direction={sortKey === "encryption" ? sortDir : "asc"}
                    onClick={() => handleSort("encryption")}
                  >
                    {t("colEncryption")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ display: { xs: "none", sm: "table-cell" }, width: "19%" }}>
                  {t("colFile")}
                </TableCell>
                <TableCell
                  align="right"
                  sx={{ width: { xs: "22%", sm: "11%" }, whiteSpace: "nowrap" }}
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
              {pagedRows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={8} align="center" sx={{ py: 6 }}>
                    <Typography color="text.secondary">{t("empty")}</Typography>
                  </TableCell>
                </TableRow>
              ) : (
                pagedRows.map((tup) => {
                  const [pid, pname, , mid, mname, ver, bdate, arTag, fname, sig, encRaw] = tup;
                  const encInfo = parseTupleEncryption(encRaw);
                  const dlUrl = buildHistoricalDownloadUrl(pid, mid, ver, fname, sig);
                  return (
                    <TableRow key={`${pid}-${mid}-${ver}`} hover>
                      <TableCell
                        onClick={() => onOpenProduct(pid)}
                        sx={{
                          cursor: "pointer",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                          "&:hover": { color: "primary.main" },
                        }}
                      >
                        <Typography component="span" variant="body2" sx={{ fontWeight: 500, mr: 0.75 }}>
                          {pname}
                        </Typography>
                        <Typography
                          component="span"
                          variant="caption"
                          color="text.secondary"
                          sx={{ fontFamily: MONO_STACK }}
                        >
                          {pid}
                        </Typography>
                      </TableCell>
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
                          {mid}
                        </Typography>
                        <Typography component="span" variant="body2" color="text.secondary">
                          {mname}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.82rem" }}>
                        {ver}
                      </TableCell>
                      <TableCell
                        sx={{
                          display: { xs: "none", md: "table-cell" },
                          fontFamily: MONO_STACK,
                          fontSize: "0.82rem",
                          color: "text.secondary",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {bdate || "—"}
                      </TableCell>
                      {(() => {
                        const arbNum = parseArbIndex(arTag);
                        return (
                          <TableCell
                            align="center"
                            sx={{
                              display: { xs: "none", lg: "table-cell" },
                              fontFamily: MONO_STACK,
                              fontSize: "0.82rem",
                              color: arbNum !== null || arTag ? "text.primary" : "text.secondary",
                            }}
                          >
                            {arbNum !== null ? arbNum : arTag || "—"}
                          </TableCell>
                        );
                      })()}
                      <TableCell
                        align="center"
                        sx={{ display: { xs: "none", sm: "table-cell" } }}
                      >
                        <EncryptionBadge encrypted={encInfo.encrypted} encKey={encInfo.encKey} />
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
                        <Tooltip title={fname} placement="top-start">
                          <span>{fname}</span>
                        </Tooltip>
                      </TableCell>
                      <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                        <Button
                          size="small"
                          component="a"
                          href={dlUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          startIcon={<DownloadRoundedIcon sx={{ fontSize: 16 }} />}
                          sx={{ px: 1, minWidth: "auto" }}
                        >
                          {t("download")}
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })
              )}
            </TableBody>
          </Table>
        </TableContainer>

        <TablePagination
          component="div"
          count={rows.length}
          page={safePage}
          onPageChange={(_e, next) => setPage(next)}
          rowsPerPage={rowsPerPage}
          onRowsPerPageChange={(e) => {
            setRowsPerPage(Number.parseInt(e.target.value, 10));
            setPage(0);
          }}
          rowsPerPageOptions={[25, 50, 100]}
          sx={{ borderTop: 1, borderColor: md3.outlineVariant }}
        />
      </Paper>
    </Box>
  );
}
