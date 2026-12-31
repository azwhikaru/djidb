import { Box, useTheme } from "@mui/material";
import { useState } from "react";
import { DjiLogo } from "./DjiLogo";

interface ProductThumbProps {
  productId: string;
  name: string;
  hasImage?: boolean;
  size?: number;
}

export function ProductThumb({
  productId,
  name,
  hasImage = false,
  size = 36,
}: ProductThumbProps) {
  const theme = useTheme();
  const md3 = theme.palette.md3;
  const [failed, setFailed] = useState(false);

  const showImg = hasImage && !failed;

  return (
    <Box
      sx={{
        width: size,
        height: size,
        flexShrink: 0,
        borderRadius: "8px",
        bgcolor: md3.surfaceContainerLow,
        border: 1,
        borderColor: md3.outlineVariant,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
      }}
    >
      {showImg ? (
        <img
          src={`./images/${encodeURIComponent(productId)}.webp`}
          alt={name}
          width={size - 4}
          height={size - 4}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
          style={{
            width: size - 4,
            height: size - 4,
            objectFit: "contain",
            display: "block",
          }}
        />
      ) : (
        <Box sx={{ color: "text.disabled", opacity: 0.65 }}>
          <DjiLogo height={Math.max(12, Math.round(size * 0.42))} />
        </Box>
      )}
    </Box>
  );
}
