import {
  Box,
  Chip,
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
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { MONO_STACK } from "../theme";
import type { CatalogData, CatalogProduct } from "../types";
import { parseArbIndex } from "../utils/arb";
import { compareVersions } from "../utils/format";
import { matchesProduct } from "../utils/search";
import { DbFilterBar } from "./DbFilterBar";
import { ProductThumb } from "./ProductThumb";

type SortKey =
  | "name"
  | "id"
  | "series"
  | "latestVersion"
  | "latestArb"
  | "latestDate"
  | "releaseCount"
  | "historicalModuleCount";

interface ProductsDbViewProps {
  catalog: CatalogData;
  searchQuery: string;
  onOpenProduct: (productId: string) => void;
}

export function ProductsDbView({
  catalog,
  searchQuery,
  onOpenProduct,
}: ProductsDbViewProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;

  const [activeSeries, setActiveSeries] = useState("__all__");
  const [sortKey, setSortKey] = useState<SortKey>("latestDate");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(25);

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(
        key === "name" || key === "id" || key === "series" ? "asc" : "desc"
      );
    }
    setPage(0);
  };

  const rows = useMemo(() => {
    const filtered = catalog.products.filter((p) => {
      if (activeSeries !== "__all__" && p.series !== activeSeries) {
        return false;
      }
      return matchesProduct(p, searchQuery);
    });

    const sorted = [...filtered].sort((a: CatalogProduct, b: CatalogProduct) => {
      let cmp = 0;
      switch (sortKey) {
        case "name":
          cmp = a.name.localeCompare(b.name);
          break;
        case "id":
          cmp = a.id.localeCompare(b.id);
          break;
        case "series":
          cmp = a.series.localeCompare(b.series);
          break;
        case "latestVersion":
          cmp = compareVersions(a.latestVersion, b.latestVersion);
          break;
        case "latestArb": {
          const av = parseArbIndex(a.latestArb);
          const bv = parseArbIndex(b.latestArb);
          if (av === null && bv === null) cmp = 0;
          else if (av === null) return 1;
          else if (bv === null) return -1;
          else cmp = av - bv;
          break;
        }
        case "latestDate":
          cmp = (a.latestDate || "").localeCompare(b.latestDate || "");
          break;
        case "releaseCount":
          cmp = a.releaseCount - b.releaseCount;
          break;
        case "historicalModuleCount":
          cmp = a.historicalModuleCount - b.historicalModuleCount;
          break;
      }
      if (cmp === 0) cmp = a.name.localeCompare(b.name);
      return sortDir === "asc" ? cmp : -cmp;
    });

    return sorted;
  }, [catalog.products, activeSeries, searchQuery, sortKey, sortDir]);

  const safePage = Math.min(page, Math.max(0, Math.ceil(rows.length / rowsPerPage) - 1));
  const pagedRows = rows.slice(safePage * rowsPerPage, (safePage + 1) * rowsPerPage);

  const totals = catalog.totals || {
    products: catalog.products.length,
    series: catalog.series.length,
    releases: catalog.products.reduce((s, p) => s + p.releaseCount, 0),
    historicalModules: catalog.products.reduce((s, p) => s + (p.historicalModuleCount || 0), 0),
  };

  const metrics = [
    { label: t("statProducts"), value: totals.products },
    { label: t("statSeries"), value: totals.series },
    { label: t("statReleases"), value: totals.releases },
    { label: t("statModules"), value: totals.historicalModules },
  ];

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {/* MD3 Tonal Metric Cards */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "repeat(2, 1fr)", md: "repeat(4, 1fr)" },
          gap: 1.5,
        }}
      >
        {metrics.map((m) => (
          <Paper
            key={m.label}
            sx={{
              p: { xs: 1.75, md: 2.25 },
              bgcolor: md3.surfaceContainer,
              borderRadius: "12px",
              border: 1,
              borderColor: md3.outlineVariant,
            }}
          >
            <Typography
              variant="h4"
              sx={{
                fontWeight: 600,
                fontSize: { xs: "1.5rem", md: "1.85rem" },
                fontVariantNumeric: "tabular-nums",
                letterSpacing: "-0.02em",
                lineHeight: 1.15,
              }}
            >
              {m.value.toLocaleString()}
            </Typography>
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{ mt: 0.5, fontWeight: 500 }}
            >
              {m.label}
            </Typography>
          </Paper>
        ))}
      </Box>

      <DbFilterBar
        seriesList={catalog.series}
        activeSeries={activeSeries}
        onSeriesChange={(series) => {
          setActiveSeries(series);
          setPage(0);
        }}
      />

      {/* MD3 Data Table */}
      <Paper variant="outlined" sx={{ overflow: "hidden", borderRadius: "12px" }}>
        <TableContainer>
          <Table
            size="small"
            sx={{ minWidth: 720, width: "100%", tableLayout: { xs: "auto", md: "fixed" } }}
          >
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "26%" }}>
                  <TableSortLabel
                    active={sortKey === "name"}
                    direction={sortKey === "name" ? sortDir : "asc"}
                    onClick={() => handleSort("name")}
                  >
                    {t("colProduct")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: "10%" }}>
                  <TableSortLabel
                    active={sortKey === "id"}
                    direction={sortKey === "id" ? sortDir : "asc"}
                    onClick={() => handleSort("id")}
                  >
                    {t("colId")}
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
                <TableCell sx={{ width: "15%" }}>
                  <TableSortLabel
                    active={sortKey === "latestVersion"}
                    direction={sortKey === "latestVersion" ? sortDir : "desc"}
                    onClick={() => handleSort("latestVersion")}
                  >
                    {t("colLatest")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="center" sx={{ width: "8%" }}>
                  <TableSortLabel
                    active={sortKey === "latestArb"}
                    direction={sortKey === "latestArb" ? sortDir : "desc"}
                    onClick={() => handleSort("latestArb")}
                  >
                    {t("colArb")}
                  </TableSortLabel>
                </TableCell>
                <TableCell sx={{ width: "12%" }}>
                  <TableSortLabel
                    active={sortKey === "latestDate"}
                    direction={sortKey === "latestDate" ? sortDir : "desc"}
                    onClick={() => handleSort("latestDate")}
                  >
                    {t("colReleased")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="right" sx={{ width: "8%" }}>
                  <TableSortLabel
                    active={sortKey === "releaseCount"}
                    direction={sortKey === "releaseCount" ? sortDir : "desc"}
                    onClick={() => handleSort("releaseCount")}
                  >
                    {t("colReleaseCount")}
                  </TableSortLabel>
                </TableCell>
                <TableCell align="right" sx={{ width: "9%" }}>
                  <TableSortLabel
                    active={sortKey === "historicalModuleCount"}
                    direction={sortKey === "historicalModuleCount" ? sortDir : "desc"}
                    onClick={() => handleSort("historicalModuleCount")}
                  >
                    {t("colModuleCount")}
                  </TableSortLabel>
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
                pagedRows.map((p) => (
                  <TableRow
                    key={p.id}
                    hover
                    onClick={() => onOpenProduct(p.id)}
                    sx={{ cursor: "pointer" }}
                  >
                    <TableCell sx={{ fontWeight: 500, py: 0.9 }}>
                      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, minWidth: 0 }}>
                        <ProductThumb
                          productId={p.id}
                          name={p.name}
                          hasImage={p.hasImage}
                          size={36}
                        />
                        <Typography variant="body2" noWrap sx={{ fontWeight: 500 }}>
                          {p.name}
                        </Typography>
                      </Box>
                    </TableCell>
                    <TableCell sx={{ fontFamily: MONO_STACK, color: "text.secondary", fontSize: "0.84rem" }}>
                      {p.id}
                    </TableCell>
                    <TableCell>
                      <Chip size="small" label={p.series} sx={{ height: 22, fontSize: "0.74rem" }} />
                    </TableCell>
                    <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem" }}>
                      {p.latestVersion}
                    </TableCell>
                    {(() => {
                      const arbNum = parseArbIndex(p.latestArb);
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
                    <TableCell sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem", color: "text.secondary" }}>
                      {p.latestDate || "—"}
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem" }}>
                      {p.releaseCount}
                    </TableCell>
                    <TableCell align="right" sx={{ fontFamily: MONO_STACK, fontSize: "0.84rem", fontWeight: 500 }}>
                      {p.historicalModuleCount}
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
