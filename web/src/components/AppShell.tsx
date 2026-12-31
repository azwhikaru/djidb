import CloseRoundedIcon from "@mui/icons-material/CloseRounded";
import DarkModeRoundedIcon from "@mui/icons-material/DarkModeRounded";
import DevicesRoundedIcon from "@mui/icons-material/DevicesRounded";
import HistoryRoundedIcon from "@mui/icons-material/HistoryRounded";
import LightModeRoundedIcon from "@mui/icons-material/LightModeRounded";
import NewReleasesRoundedIcon from "@mui/icons-material/NewReleasesRounded";
import SearchRoundedIcon from "@mui/icons-material/SearchRounded";
import VerifiedUserOutlinedIcon from "@mui/icons-material/VerifiedUserOutlined";
import {
  AppBar,
  BottomNavigation,
  BottomNavigationAction,
  Box,
  IconButton,
  InputBase,
  MenuItem,
  Paper,
  Select,
  Toolbar,
  Tooltip,
  Typography,
  useTheme,
  type SelectChangeEvent,
} from "@mui/material";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { LANGUAGE_OPTIONS, normalizeLang, setAppLanguage } from "../i18n";
import type { LanguageCode } from "../types";
import { DjiLogo } from "./DjiLogo";

export type NavSection = "products" | "releases" | "modules" | "arb";

export const RAIL_WIDTH = 84;
export const TOP_BAR_HEIGHT = 64;

interface AppShellProps {
  activeNav: NavSection;
  onNavigate: (section: NavSection) => void;
  searchQuery: string;
  onSearchChange: (value: string) => void;
  mode: "light" | "dark";
  onToggleMode: () => void;
  updatedAt?: string;
  children: ReactNode;
}

export function AppShell({
  activeNav,
  onNavigate,
  searchQuery,
  onSearchChange,
  mode,
  onToggleMode,
  updatedAt,
  children,
}: AppShellProps) {
  const { t, i18n } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;
  const currentLang: LanguageCode = normalizeLang(i18n.language);

  const formattedUpdatedAt = (() => {
    if (!updatedAt) return "";
    const date = new Date(updatedAt);
    if (Number.isNaN(date.getTime())) return updatedAt;
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(
      date.getUTCDate()
    )} ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())} UTC`;
  })();

  const navItems: { id: NavSection; label: string; icon: ReactNode }[] = [
    { id: "products", label: t("navProducts"), icon: <DevicesRoundedIcon fontSize="small" /> },
    { id: "releases", label: t("navReleases"), icon: <NewReleasesRoundedIcon fontSize="small" /> },
    { id: "modules", label: t("navModules"), icon: <HistoryRoundedIcon fontSize="small" /> },
    { id: "arb", label: t("navArb"), icon: <VerifiedUserOutlinedIcon fontSize="small" /> },
  ];

  const handleLangChange = (event: SelectChangeEvent<string>) => {
    setAppLanguage(normalizeLang(event.target.value));
  };

  return (
    <Box sx={{ minHeight: "100vh", display: "flex", flexDirection: "column", bgcolor: md3.surface }}>
      {/* MD3 Top App Bar */}
      <AppBar
        position="sticky"
        color="inherit"
        elevation={0}
        sx={{
          zIndex: (z) => z.zIndex.drawer + 1,
          bgcolor: md3.surfaceContainerLow,
          borderBottom: 1,
          borderColor: md3.outlineVariant,
        }}
      >
        <Toolbar
          sx={{
            minHeight: `${TOP_BAR_HEIGHT}px !important`,
            px: { xs: 1.5, md: 2.5 },
            gap: { xs: 1, md: 2 },
          }}
        >
          {/* Brand wordmark */}
          <Box
            onClick={() => onNavigate("products")}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") onNavigate("products");
            }}
            sx={{
              display: "flex",
              alignItems: "center",
              gap: 1,
              cursor: "pointer",
              userSelect: "none",
              flexShrink: 0,
              borderRadius: "8px",
              px: 0.75,
              py: 0.5,
              color: "text.primary",
            }}
          >
            <DjiLogo height={22} />
            <Typography
              variant="h6"
              component="h1"
              noWrap
              sx={{
                display: { xs: "none", sm: "block" },
                fontSize: "1.06rem",
                fontWeight: 500,
                letterSpacing: "-0.015em",
                color: "text.primary",
              }}
            >
              {t("appTitle")}
            </Typography>
          </Box>

          {/* Centered MD3 Pill Search Bar */}
          <Box sx={{ flexGrow: 1, display: "flex", justifyContent: "center", minWidth: 0 }}>
            <Paper
              elevation={0}
              sx={{
                display: "flex",
                alignItems: "center",
                width: "100%",
                maxWidth: 520,
                height: 44,
                px: 1.75,
                borderRadius: "24px",
                bgcolor: md3.surfaceContainerHigh,
                border: "1px solid transparent",
                transition: "background-color 150ms, border-color 150ms",
                "&:focus-within": {
                  bgcolor: "background.paper",
                  borderColor: "primary.main",
                },
              }}
            >
              <SearchRoundedIcon sx={{ color: "text.secondary", fontSize: 20, mr: 1 }} />
              <InputBase
                fullWidth
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                placeholder={t("searchPlaceholder")}
                inputProps={{ "aria-label": t("searchPlaceholder") }}
                sx={{ fontSize: "0.92rem" }}
              />
              {searchQuery && (
                <IconButton
                  size="small"
                  onClick={() => onSearchChange("")}
                  aria-label="Clear"
                  sx={{ p: 0.4, ml: 0.5 }}
                >
                  <CloseRoundedIcon fontSize="small" />
                </IconButton>
              )}
            </Paper>
          </Box>

          {/* Language & Theme */}
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.75, flexShrink: 0 }}>
            <Select
              size="small"
              value={currentLang}
              onChange={handleLangChange}
              aria-label="Language"
              sx={{
                minWidth: { xs: 78, sm: 98 },
                fontSize: "0.84rem",
                borderRadius: "8px",
                bgcolor: md3.surfaceContainer,
                "& .MuiOutlinedInput-notchedOutline": { borderColor: md3.outlineVariant },
                "& .MuiSelect-select": { py: 0.7, px: 1.5 },
              }}
            >
              {LANGUAGE_OPTIONS.map((opt) => (
                <MenuItem key={opt.code} value={opt.code} sx={{ fontSize: "0.84rem" }}>
                  {opt.label}
                </MenuItem>
              ))}
            </Select>

            <Tooltip title={mode === "dark" ? t("themeLight") : t("themeDark")}>
              <IconButton
                onClick={onToggleMode}
                aria-label={mode === "dark" ? t("themeLight") : t("themeDark")}
                sx={{
                  width: 38,
                  height: 38,
                  bgcolor: md3.surfaceContainer,
                  border: 1,
                  borderColor: md3.outlineVariant,
                }}
              >
                {mode === "dark" ? (
                  <LightModeRoundedIcon fontSize="small" />
                ) : (
                  <DarkModeRoundedIcon fontSize="small" />
                )}
              </IconButton>
            </Tooltip>
          </Box>
        </Toolbar>
      </AppBar>

      {/* Body with MD3 Navigation Rail (desktop) */}
      <Box sx={{ display: "flex", flexGrow: 1, minWidth: 0 }}>
        <Box
          component="nav"
          sx={{
            display: { xs: "none", md: "flex" },
            flexDirection: "column",
            alignItems: "center",
            width: RAIL_WIDTH,
            flexShrink: 0,
            py: 2,
            gap: 1.5,
            bgcolor: md3.surfaceContainerLow,
            borderRight: 1,
            borderColor: md3.outlineVariant,
            position: "sticky",
            top: TOP_BAR_HEIGHT,
            height: `calc(100vh - ${TOP_BAR_HEIGHT}px)`,
          }}
        >
          {navItems.map((item) => {
            const selected = activeNav === item.id;
            return (
              <Box
                key={item.id}
                role="button"
                tabIndex={0}
                onClick={() => onNavigate(item.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") onNavigate(item.id);
                }}
                sx={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  gap: 0.5,
                  width: "100%",
                  cursor: "pointer",
                  userSelect: "none",
                  py: 0.5,
                  "&:hover .md3-rail-pill": {
                    bgcolor: selected
                      ? md3.primaryContainer
                      : md3.surfaceContainerHighest,
                  },
                }}
              >
                <Box
                  className="md3-rail-pill"
                  sx={{
                    width: 56,
                    height: 32,
                    borderRadius: "16px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    bgcolor: selected ? md3.primaryContainer : "transparent",
                    color: selected ? md3.onPrimaryContainer : "text.secondary",
                    transition: "background-color 150ms",
                  }}
                >
                  {item.icon}
                </Box>
                <Typography
                  variant="caption"
                  noWrap
                  sx={{
                    fontSize: "0.72rem",
                    fontWeight: selected ? 600 : 500,
                    color: selected ? "text.primary" : "text.secondary",
                  }}
                >
                  {item.label}
                </Typography>
              </Box>
            );
          })}
        </Box>

        {/* Main content + Footer */}
        <Box
          sx={{
            flexGrow: 1,
            minWidth: 0,
            display: "flex",
            flexDirection: "column",
            minHeight: `calc(100vh - ${TOP_BAR_HEIGHT}px)`,
          }}
        >
          <Box
            component="main"
            sx={{
              flexGrow: 1,
              minWidth: 0,
              px: { xs: 1.5, sm: 2.5, md: 3 },
              pt: { xs: 2, md: 2.5 },
              pb: 4,
              maxWidth: 1480,
              mx: "auto",
              width: "100%",
            }}
          >
            {children}
          </Box>

          {formattedUpdatedAt && (
            <Box
              component="footer"
              sx={{
                borderTop: 1,
                borderColor: md3.outlineVariant,
                px: { xs: 2, md: 3 },
                py: 1.75,
                mb: { xs: 8, md: 0 },
                display: "flex",
                justifyContent: "center",
              }}
            >
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ fontVariantNumeric: "tabular-nums" }}
              >
                {`${t("lastUpdated")} ${formattedUpdatedAt}`}
              </Typography>
            </Box>
          )}
        </Box>
      </Box>

      {/* MD3 Bottom Navigation (mobile) */}
      <Paper
        elevation={0}
        sx={{
          display: { xs: "block", md: "none" },
          position: "fixed",
          bottom: 0,
          left: 0,
          right: 0,
          borderRadius: 0,
          borderTop: 1,
          borderColor: md3.outlineVariant,
          bgcolor: md3.surfaceContainerLow,
          zIndex: (z) => z.zIndex.appBar,
        }}
      >
        <BottomNavigation
          showLabels
          value={activeNav}
          onChange={(_e, val: NavSection) => onNavigate(val)}
          sx={{ bgcolor: "transparent", height: 64 }}
        >
          {navItems.map((item) => (
            <BottomNavigationAction
              key={item.id}
              value={item.id}
              label={item.label}
              icon={item.icon}
            />
          ))}
        </BottomNavigation>
      </Paper>
    </Box>
  );
}
