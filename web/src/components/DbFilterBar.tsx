import { Box, Chip } from "@mui/material";
import { useTranslation } from "react-i18next";

interface DbFilterBarProps {
  seriesList: string[];
  activeSeries: string;
  onSeriesChange: (series: string) => void;
}

export function DbFilterBar({
  seriesList,
  activeSeries,
  onSeriesChange,
}: DbFilterBarProps) {
  const { t } = useTranslation();

  return (
    <Box
      sx={{
        display: "flex",
        flexWrap: "wrap",
        gap: 0.75,
        alignItems: "center",
      }}
    >
      <Chip
        size="small"
        label={t("all")}
        color={activeSeries === "__all__" ? "primary" : "default"}
        variant={activeSeries === "__all__" ? "filled" : "outlined"}
        onClick={() => onSeriesChange("__all__")}
        sx={{ height: 28 }}
      />
      {seriesList.map((s) => (
        <Chip
          key={s}
          size="small"
          label={s}
          color={activeSeries === s ? "primary" : "default"}
          variant={activeSeries === s ? "filled" : "outlined"}
          onClick={() => onSeriesChange(activeSeries === s ? "__all__" : s)}
          sx={{ height: 28 }}
        />
      ))}
    </Box>
  );
}
