import LockOpenOutlinedIcon from "@mui/icons-material/LockOpenOutlined";
import LockOutlinedIcon from "@mui/icons-material/LockOutlined";
import {
  Box,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
  Typography,
  useTheme,
} from "@mui/material";
import { useTranslation } from "react-i18next";
import { MONO_STACK } from "../theme";

export type EncryptionFilterValue = "all" | "unencrypted" | "encrypted";

export function parseTupleEncryption(enc?: string): {
  encrypted?: boolean;
  encKey?: string;
} {
  if (!enc) return {};
  if (enc === "0") return { encrypted: false };
  if (enc === "1") return { encrypted: true };
  return { encrypted: true, encKey: enc };
}

export function encryptionSortRank(
  encrypted?: boolean,
  encKey?: string
): string {
  if (encrypted === false) return "0";
  if (encrypted === true) return `1:${encKey || ""}`;
  return "2";
}

interface EncryptionBadgeProps {
  encrypted?: boolean;
  encKey?: string;
}

export function EncryptionBadge({ encrypted, encKey }: EncryptionBadgeProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";
  const unencryptedColor = isDark ? "#81C995" : "#188038";
  const encryptedColor = isDark ? "#F28B82" : "#D93025";

  if (encrypted === undefined) {
    return (
      <Typography variant="caption" color="text.secondary" sx={{ fontFamily: MONO_STACK }}>
        —
      </Typography>
    );
  }

  if (!encrypted) {
    const label = t("unencrypted");
    return (
      <Tooltip title={label} placement="top">
        <Box
          component="span"
          aria-label={label}
          sx={{
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            verticalAlign: "middle",
            lineHeight: 0,
            color: unencryptedColor,
          }}
        >
          <LockOpenOutlinedIcon sx={{ fontSize: 18 }} />
        </Box>
      </Tooltip>
    );
  }

  const label = encKey ? `${t("encrypted")} (${encKey})` : t("encrypted");
  return (
    <Tooltip title={label} placement="top">
      <Box
        component="span"
        aria-label={label}
        sx={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          verticalAlign: "middle",
          lineHeight: 0,
          color: encryptedColor,
        }}
      >
        <LockOutlinedIcon sx={{ fontSize: 18 }} />
      </Box>
    </Tooltip>
  );
}

interface EncryptionFilterToggleProps {
  value: EncryptionFilterValue;
  onChange: (value: EncryptionFilterValue) => void;
}

export function EncryptionFilterToggle({
  value,
  onChange,
}: EncryptionFilterToggleProps) {
  const { t } = useTranslation();
  const theme = useTheme();
  const md3 = theme.palette.md3;
  const isDark = theme.palette.mode === "dark";
  const unencryptedColor = isDark ? "#81C995" : "#188038";
  const encryptedColor = isDark ? "#F28B82" : "#D93025";

  return (
    <ToggleButtonGroup
      exclusive
      size="small"
      value={value === "all" ? null : value}
      onChange={(_e, next: EncryptionFilterValue | null) => {
        onChange(next ?? "all");
      }}
      aria-label={t("colEncryption")}
      sx={{
        flexShrink: 0,
        height: 28,
        "& .MuiToggleButton-root": {
          height: 28,
          minWidth: 34,
          px: 1,
          borderRadius: "8px",
          borderColor: md3.outlineVariant,
          "&:hover": {
            bgcolor: md3.surfaceContainerHigh,
          },
          "&.Mui-selected": {
            bgcolor: md3.primaryContainer,
            borderColor: md3.outlineVariant,
            "&:hover": {
              bgcolor: md3.primaryContainer,
              filter: "brightness(0.95)",
            },
          },
        },
      }}
    >
      <ToggleButton
        value="unencrypted"
        aria-label={t("unencrypted")}
        sx={{
          color: unencryptedColor,
          "&.Mui-selected": { color: unencryptedColor },
        }}
      >
        <Tooltip title={t("unencrypted")} placement="top">
          <Box component="span" sx={{ display: "inline-flex", alignItems: "center" }}>
            <LockOpenOutlinedIcon sx={{ fontSize: 16 }} />
          </Box>
        </Tooltip>
      </ToggleButton>
      <ToggleButton
        value="encrypted"
        aria-label={t("encrypted")}
        sx={{
          color: encryptedColor,
          "&.Mui-selected": { color: encryptedColor },
        }}
      >
        <Tooltip title={t("encrypted")} placement="top">
          <Box component="span" sx={{ display: "inline-flex", alignItems: "center" }}>
            <LockOutlinedIcon sx={{ fontSize: 16 }} />
          </Box>
        </Tooltip>
      </ToggleButton>
    </ToggleButtonGroup>
  );
}
