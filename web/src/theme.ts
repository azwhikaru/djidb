import { createTheme, type Theme } from "@mui/material/styles";

declare module "@mui/material/styles" {
  interface Palette {
    md3: {
      surface: string;
      surfaceContainerLow: string;
      surfaceContainer: string;
      surfaceContainerHigh: string;
      surfaceContainerHighest: string;
      primaryContainer: string;
      onPrimaryContainer: string;
      secondaryContainer: string;
      onSecondaryContainer: string;
      outlineVariant: string;
    };
  }
  interface PaletteOptions {
    md3?: Partial<Palette["md3"]>;
  }
}

const SANS_STACK = [
  '"Roboto"',
  '"PingFang SC"',
  '"Microsoft YaHei UI"',
  '"Yu Gothic UI"',
  '"Hiragino Sans"',
  '"Noto Sans CJK SC"',
  '"Noto Sans CJK JP"',
  "sans-serif",
].join(",");

export const MONO_STACK = [
  '"Roboto Mono"',
  '"Cascadia Mono"',
  '"SF Mono"',
  "Consolas",
  "monospace",
].join(",");

export function buildTheme(mode: "light" | "dark"): Theme {
  const isDark = mode === "dark";

  const md3 = isDark
    ? {
        surface: "#111318",
        surfaceContainerLow: "#191C22",
        surfaceContainer: "#1E222A",
        surfaceContainerHigh: "#282C34",
        surfaceContainerHighest: "#333842",
        primaryContainer: "#0842A0",
        onPrimaryContainer: "#D3E3FD",
        secondaryContainer: "#2B3A4E",
        onSecondaryContainer: "#C2E7FF",
        outlineVariant: "#3A404B",
      }
    : {
        surface: "#F8F9FA",
        surfaceContainerLow: "#F3F6FC",
        surfaceContainer: "#EDF2FA",
        surfaceContainerHigh: "#E8EEF7",
        surfaceContainerHighest: "#E1E7F2",
        primaryContainer: "#D3E3FD",
        onPrimaryContainer: "#041E49",
        secondaryContainer: "#C2E7FF",
        onSecondaryContainer: "#001D35",
        outlineVariant: "#DDE3EA",
      };

  const primaryMain = isDark ? "#A8C7FA" : "#0B57D0";
  const primaryDark = isDark ? "#7CACF8" : "#0842A0";
  const primaryContrast = isDark ? "#062E6F" : "#FFFFFF";
  const onSurface = isDark ? "#E3E3E3" : "#1F1F1F";
  const onSurfaceVariant = isDark ? "#9AA0A6" : "#444746";

  return createTheme({
    palette: {
      mode,
      primary: {
        main: primaryMain,
        dark: primaryDark,
        contrastText: primaryContrast,
      },
      background: {
        default: md3.surface,
        paper: isDark ? "#191C22" : "#FFFFFF",
      },
      text: {
        primary: onSurface,
        secondary: onSurfaceVariant,
      },
      divider: md3.outlineVariant,
      md3,
    },
    shape: {
      borderRadius: 4,
    },
    typography: {
      fontFamily: SANS_STACK,
      h5: {
        fontWeight: 500,
        letterSpacing: "-0.015em",
      },
      h6: {
        fontWeight: 500,
        letterSpacing: "-0.01em",
      },
      button: {
        textTransform: "none",
        fontWeight: 500,
        letterSpacing: "0.01em",
      },
    },
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          html: {
            WebkitFontSmoothing: "antialiased",
            MozOsxFontSmoothing: "grayscale",
            scrollbarGutter: "stable",
          },
          body: {
            backgroundColor: md3.surface,
            color: onSurface,
          },
        },
      },
      MuiMenu: {
        defaultProps: {
          disableScrollLock: true,
        },
      },
      MuiPopover: {
        defaultProps: {
          disableScrollLock: true,
        },
      },
      MuiSelect: {
        defaultProps: {
          MenuProps: {
            disableScrollLock: true,
          },
        },
      },
      MuiPaper: {
        defaultProps: {
          elevation: 0,
        },
        styleOverrides: {
          rounded: {
            borderRadius: 12,
          },
        },
      },
      MuiButton: {
        defaultProps: {
          disableElevation: true,
        },
        styleOverrides: {
          root: {
            borderRadius: 20,
            paddingLeft: 18,
            paddingRight: 18,
          },
          sizeSmall: {
            paddingLeft: 12,
            paddingRight: 12,
            minHeight: 32,
          },
          outlined: {
            borderColor: md3.outlineVariant,
          },
        },
      },
      MuiChip: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            fontWeight: 500,
          },
          filledPrimary: {
            backgroundColor: md3.primaryContainer,
            color: md3.onPrimaryContainer,
            "&:hover": {
              backgroundColor: md3.primaryContainer,
              color: md3.onPrimaryContainer,
              filter: "brightness(0.95)",
            },
          },
          outlined: {
            borderColor: md3.outlineVariant,
          },
        },
      },
      MuiTabs: {
        styleOverrides: {
          indicator: {
            height: 3,
            borderTopLeftRadius: 3,
            borderTopRightRadius: 3,
          },
        },
      },
      MuiTab: {
        styleOverrides: {
          root: {
            textTransform: "none",
            fontWeight: 500,
            minHeight: 48,
          },
        },
      },
      MuiTableCell: {
        styleOverrides: {
          root: {
            borderColor: md3.outlineVariant,
            fontVariantNumeric: "tabular-nums",
          },
          alignCenter: {
            "& .MuiTableSortLabel-root": {
              position: "relative",
              display: "inline-flex",
              justifyContent: "center",
            },
            "& .MuiTableSortLabel-icon": {
              position: "absolute",
              left: "100%",
              marginLeft: 2,
              marginRight: 0,
            },
          },
          head: {
            fontWeight: 500,
            fontSize: "0.78rem",
            color: onSurfaceVariant,
            backgroundColor: md3.surfaceContainerLow,
            whiteSpace: "nowrap",
          },
        },
      },
      MuiTableRow: {
        styleOverrides: {
          root: {
            "&.MuiTableRow-hover:hover": {
              backgroundColor: isDark
                ? "rgba(168, 199, 250, 0.06)"
                : "rgba(11, 87, 208, 0.04)",
            },
          },
        },
      },
      MuiTooltip: {
        styleOverrides: {
          tooltip: {
            fontSize: "0.8125rem",
            lineHeight: 1.5,
            padding: "8px 12px",
            maxWidth: 320,
            borderRadius: 8,
            backgroundColor: isDark ? "#E3E3E3" : "#1F1F1F",
            color: isDark ? "#1F1F1F" : "#FFFFFF",
          },
        },
      },
    },
  });
}
