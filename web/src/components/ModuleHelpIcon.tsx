import HelpOutlineRoundedIcon from "@mui/icons-material/HelpOutlineRounded";
import { IconButton, Popover, Tooltip, Typography } from "@mui/material";
import { useState, type MouseEvent } from "react";
import { useTranslation } from "react-i18next";

export function ModuleHelpIcon() {
  const { t } = useTranslation();
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const open = Boolean(anchorEl);
  const helpText = t("moduleDownloadHelp");

  const handleToggle = (event: MouseEvent<HTMLElement>) => {
    event.stopPropagation();
    setAnchorEl((prev) => (prev ? null : event.currentTarget));
  };

  return (
    <>
      <Tooltip title={open ? "" : helpText} arrow placement="top">
        <IconButton
          size="small"
          onClick={handleToggle}
          aria-label={helpText}
          sx={{
            p: 0.25,
            ml: 0.4,
            color: "text.secondary",
            "&:hover": { color: "primary.main" },
          }}
        >
          <HelpOutlineRoundedIcon sx={{ fontSize: 16 }} />
        </IconButton>
      </Tooltip>

      <Popover
        open={open}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: {
            sx: {
              maxWidth: 320,
              p: 1.75,
              borderRadius: "12px",
              border: 1,
              borderColor: "divider",
              boxShadow: "0 8px 28px rgba(0, 0, 0, 0.14)",
            },
          },
        }}
      >
        <Typography variant="body2" sx={{ lineHeight: 1.55 }}>
          {helpText}
        </Typography>
      </Popover>
    </>
  );
}
