import { useEffect, useState } from "react";
import { fetchPreview } from "../api";

interface OriginalCropProps {
  jobId: string;
  page: number;
  box: [number, number, number, number];
}

const HEIGHT = 84;

/** Piece of the original page around a doubtful word. */
export function OriginalCrop({ jobId, page, box }: OriginalCropProps) {
  const [url, setUrl] = useState<string | null>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);

  useEffect(() => {
    let active = true;
    let created: string | null = null;
    setSize(null);
    fetchPreview(jobId, "original", page)
      .then((blob) => {
        if (active) {
          created = URL.createObjectURL(blob);
          setUrl(created);
        }
      })
      .catch(() => {
        if (active) {
          setUrl(null);
        }
      });
    return () => {
      active = false;
      if (created) {
        URL.revokeObjectURL(created);
      }
    };
  }, [jobId, page]);

  if (!url) {
    return null;
  }
  // Some context around the word makes it easier to find and to understand.
  const x0 = Math.max(0, box[0] - 0.06);
  const x1 = Math.min(1, box[2] + 0.06);
  const y0 = Math.max(0, box[1] - 0.006);
  const y1 = Math.min(1, box[3] + 0.006);
  const pixels = size
    ? { width: (x1 - x0) * size.width, height: (y1 - y0) * size.height }
    : { width: 1, height: 1 };
  const zoom = Math.min(HEIGHT / pixels.height, 420 / pixels.width);
  return (
    <div
      className="original-crop"
      style={size ? { width: pixels.width * zoom, height: pixels.height * zoom } : { width: 0 }}
    >
      <img
        src={url}
        alt={`Recorte del original, página ${page}`}
        onLoad={(event) =>
          setSize({
            width: event.currentTarget.naturalWidth,
            height: event.currentTarget.naturalHeight,
          })
        }
        style={
          size
            ? {
                width: size.width * zoom,
                left: -x0 * size.width * zoom,
                top: -y0 * size.height * zoom,
              }
            : undefined
        }
      />
    </div>
  );
}
