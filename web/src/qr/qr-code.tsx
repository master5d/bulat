import { useMemo } from "react";
import { qrMatrix } from "./qr-matrix";

export interface QrCodeProps {
  text: string;
  label: string;
  className?: string;
}

export function QrCode({ text, label, className }: QrCodeProps) {
  const { size, path } = useMemo(() => {
    const mat = qrMatrix(text);
    const count = mat.length;
    const quiet = 4;
    const sz = count + quiet * 2;
    const parts: string[] = [];

    for (let r = 0; r < count; r++) {
      const row = mat[r];
      if (!row) continue;
      for (let c = 0; c < count; c++) {
        if (row[c]) {
          parts.push(`M${c + quiet},${r + quiet}h1v1h-1z`);
        }
      }
    }

    return { size: sz, path: parts.join(" ") };
  }, [text]);

  return (
    <svg
      role="img"
      aria-label={label}
      data-qr-text={text}
      viewBox={`0 0 ${size} ${size}`}
      fill="currentColor"
      shapeRendering="crispEdges"
      className={className}
    >
      <path d={path} />
    </svg>
  );
}
