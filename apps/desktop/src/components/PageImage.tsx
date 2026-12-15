import { useEffect, useState } from "react";
import { fetchPreview } from "../api";
import { errorMessage } from "../format";

interface PageImageProps {
  jobId: string;
  kind: "original" | "compiled";
  page: number;
  enabled: boolean;
  refreshKey?: string;
}

export function PageImage({ jobId, kind, page, enabled, refreshKey }: PageImageProps) {
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      setImageUrl(null);
      setLoading(false);
      setError(null);
      return;
    }
    let active = true;
    let objectUrl: string | null = null;
    setLoading(true);
    setError(null);
    fetchPreview(jobId, kind, page)
      .then((blob) => {
        if (!active) {
          return;
        }
        objectUrl = URL.createObjectURL(blob);
        setImageUrl(objectUrl);
      })
      .catch((caught: unknown) => {
        if (!active) {
          return;
        }
        setImageUrl(null);
        setError(errorMessage(caught));
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [jobId, kind, page, enabled, refreshKey]);

  if (!enabled) {
    return null;
  }
  if (loading) {
    return (
      <div className="page-placeholder">
        <span className="spinner" aria-hidden="true" />
        <span>Cargando página…</span>
      </div>
    );
  }
  if (error || !imageUrl) {
    return (
      <div className="page-placeholder page-placeholder--muted">
        <span>No se pudo cargar esta página.</span>
        {error && <small>{error}</small>}
      </div>
    );
  }
  return (
    <img
      className="page-image"
      src={imageUrl}
      alt={`${kind === "original" ? "Página original" : "Página del PDF compilado"} ${page}`}
    />
  );
}
