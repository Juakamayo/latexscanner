import type { EngineName, JobStatus, OutputMode } from "./types";

export const MODE_LABELS: Record<OutputMode, string> = {
  hybrid: "Híbrido (recomendado)",
  semantic: "Semántico",
  faithful: "Fiel al diseño",
};

export const ENGINE_LABELS: Record<EngineName, string> = {
  auto: "Automático",
  digital: "Digital (capa de texto)",
  ocr: "OCR rápido",
  docling: "Docling (diseño + tablas)",
};

export const STATUS_LABELS: Record<JobStatus, string> = {
  queued: "En cola",
  running: "Procesando",
  cancelled: "Cancelado",
  interrupted: "Interrumpido",
  completed: "Completado",
  failed: "Con errores",
};

export const STAGE_LABELS: Record<string, string> = {
  queued: "En cola",
  classify: "Analizando documento",
  extract: "Extrayendo páginas",
  formulas: "Reconociendo fórmulas",
  emit: "Generando LaTeX",
  verify: "Compilando y verificando",
  done: "Completado",
  interrupted: "Interrumpido",
};

export function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? stage;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("es-ES", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return "Error inesperado.";
}

export function isActiveStatus(status: JobStatus): boolean {
  return status === "queued" || status === "running";
}
