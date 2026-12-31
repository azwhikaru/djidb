import {
  Alert,
  Box,
  Button,
  Chip,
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
  Typography,
  useTheme,
} from "@mui/material";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { MONO_STACK } from "../theme";
import type { GlobalReleaseItem, GlobalReleasesData } from "../types";
import { parseArbIndex } from "../utils/arb";
import { compareVersions, formatBytes } from "../utils/format";
import { matchesReleaseItem } from "../utils/search";
import { DbFilterBar } from "./DbFilterBar";

type SortKey =
  | "productName"
  | "series"
  | "version"
  | "releasedTime"
  | "antirollback"
  | "moduleCount"
  | "totalSize";

interface ReleasesDbViewProps {
  seriesList: string[];
  searchQuery: string;
  onOpenRelease: (productId: string, version: string) => void;
}

let cachedReleases: GlobalReleaseItem[] | null = null;

export function ReleasesDbView({
  seriesList,
  searchQuery,
  onOpenRelease,
}: ReleasesDbViewProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;

  const [items, setItems] = useState<GlobalReleaseItem[]>(cachedReleases || []);
  const [loading, setLoading] = useState(!cachedReleases);
  const [error, setError] = useState(false);
  const [retryTick, setRetryTick] = useState(0);

  const [activeSeries, setActiveSeries] = useState("__all__");
  const [sortKey, setSortKey] = useState<SortKey>("releasedTime");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);

  useEffect(() => {
    if (cachedReleases && retryTick === 0) return;
    let cancelled = false;
    setLoading(true);
    setError(false);
    fetch("./data/releases.json")
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.json() as Promise<GlobalReleasesData>;
      })
      .then((data) => {
        if (cancelled) return;
        cachedReleases = data.items || [];
        setItems(cachedReleases);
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
    const filtered = items.filter((it) => {
      if (activeSeries !== "__all__" && it.series !== activeSeries) {
        return false;
      }
      return matchesReleaseItem(it, searchQuery);
    });

    return [...filtered].sort((a, b) => {
      let cmp = 0;
      switch (sortKey) {
        case "productName":
          cmp = a.productName.localeCompare(b.productName);
          break;
        case "series":
          cmp = a.series.localeCompare(b.series);
          break;
        case "version":
          cmp = compareVersions(a.version, b.version);
          break;
        case "releasedTime":
          cmp = (a.releasedTime || "").localeCompare(b.releasedTime || "");
          if (cmp === 0) cmp = compareVersions(a.version, b.version);
          break;
        case "antirollback": {
          const av = parseArbIndex(a.antirollback);
          const bv = parseArbIndex(b.antirollback);
          if (av === null && bv === null) cmp = 0;
          else if (av === null) return 1;
          else if (bv === null) return -1;
          else cmp = av - bv;
          break;
        }
        case "moduleCount":
          cmp = a.moduleCount - b.moduleCount;
          break;
        case "totalSize":
          cmp = a.totalSize - b.totalSize;
          break;
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [items, activeSeries, searchQuery, sortKey, sortDir]);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "productName" || key === "series" ? "asc" : "desc");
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
      <DbFilterBar
        seriesList={seriesList}
        activeSeries={activeSeries}
        onSeriesChange={(series) => {
          setActiveSeries(series);
          setPage(0);
        }}
      />

      <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
        <TableContainer>
          <Table
            size="small"
            sx={{ minWidth: 680, width: "100%", tableLayout: { xs: "auto", md: "fixed" } }}
          >
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "28%" }}>
                  <TableSortLabel
                    active={sortKey === "productName"}
                    direction={sortKey === "productName" ? sortDir : "asc"}
                    onClick={() => handleSort("productName")}
                  >
                    {t("colProduct")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: "12%" }}>
                  <TableSortLabel
                    active={sortKey === "series"}
                    direction={sortKey === "series" ? sortDir : "asc"}
                    onClick={() => handleSort("series")}
                  >
                    {t("colSeries")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: "16%" }}>
                  <TableSortLabel
                    active={sortKey === "version"}
                    direction={sortKey === "version" ? sortDir : "desc"}
                    onClick={() => handleSort("version")}
                  >
                    {t("colVersion")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: "14%" }}>
                  <TableSortLabel
                    active={sortKey === "releasedTime"}
                    direction={sortKey === "releasedTime" ? sortDir : "desc"}
                    onClick={() => handleSort("releasedTime")}
                  >
                    {t("colReleased")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="center" sx={{ width: "8%" }}>
                  <TableSortLabel
                    active={sortKey === "antirollback"}
                    direction={sortKey === "antirollback" ? sortDir : "desc"}
                    onClick={() => handleSort("antirollback")}
                  >
                    {t("colArb")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="right" sx={{ width: "10%" }}>
                  <TableSortLabel
                    active={sortKey === "moduleCount"}
                    direction={sortKey === "moduleCount" ? sortDir : "desc"}
                    onClick={() => handleSort("moduleCount")}
                  >
                    {t("colModuleCount")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="right" sx={{ width: "12%" }}>
                  <TableSortLabel
                    active={sortKey === "totalSize"}
                    direction={sortKey === "totalSize" ? sortDir : "desc"}
                    onClick={() => handleSort("totalSize")}
                  >
                    {t("colSize")}
                  </TableSortLabel>
                </TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {pagedRows.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={7} align="center" sx={{ py: 6 }}>
                    <Typography color="text.secondary">{t("empty")}</Typography>
                  </TableCell>
                </TableRow>
              ) : (
                pagedRows.map((r) => (
                  <TableRow
                    key={`${r.productId}-${r.version}`}
                    hover
                    onClick={() => onOpenRelease(r.productId, r.version)}
                    sx={{ cursor: "pointer" }}
                  >
                    <TableCell
                      sx={{
                        py: 1.25,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      <Typography component="span" variant="body2" sx={{ fontWeight: 500, mr: 1 }}>
                        {r.productName}
                      </Typography>
                      <Typography
                        component="span"
                        variant="caption"
                        color="text.secondary"
                        sx={{ fontFamily: MONO_STACK }}
                      >
                        {r.productId}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip size="small" label={r.series} sx={{ height: 22, fontSize: "0.74rem" }} />
                    </TableCell>
                    <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem", fontWeight: 500 }}>
                      {r.version}
                    </TableCell>
                    <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem", color: "text.secondary" }}>
                      {r.releasedTime || "—"}
                    </TableCell>
                    {(() => {
                      const arbNum = parseArbIndex(r.antirollback);
                      return (
                        <TableCell
                          align="center"
                          sx={{
                            fontFamily: MONO_STACK,
                            fontSize: "0.84rem",
                            color: arbNum !== null ? "text.primary" : "text.secondary",
                          }}
                        >
                          {arbNum !== null ? arbNum : "—"}
                        </TableCell>
                      );
                    })()}
                    <TableCell align="right" sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem" }}>
                      {r.moduleCount}
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem" }}>
                      {formatBytes(r.totalSize)}
                    </TableCell>
                  </TableRow>
                ))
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
