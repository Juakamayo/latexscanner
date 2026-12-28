export type JobStatus =
  | "queued"
  | "running"
  | "cancelled"
  | "interrupted"
  | "completed"
  | "failed";

export type OutputMode = "hybrid" | "semantic" | "faithful";
export type EngineName = "auto" | "digital" | "ocr" | "docling";

export interface JobOptions {
  mode: OutputMode;
  engine: EngineName;
  dpi: number;
  verify: boolean;
}

export interface ProgressInfo {
  stage: string;
  current: number;
  total: number;
  message: string;
}

export interface LatexErrorInfo {
  message: string;
  line: number | null;
  file: string | null;
  kind: string;
}

export type DoubtLevel = "error" | "check" | "handwriting";

/** Part of the LaTeX that may be wrong; offsets are those of a JS string. */
export interface DoubtInfo {
  start: number;
  end: number;
  level: DoubtLevel;
  reason: string;
  text: string;
  score: number | null;
  page: number | null;
  box: [number, number, number, number] | null;
  suggestion: string | null;
}

export interface TexSource {
  tex: string;
  doubts: DoubtInfo[];
}

export interface TexEditorInfo extends TexSource {
  edited: boolean;
}

export interface CompileInfo {
  ok: boolean;
  errors: LatexErrorInfo[];
  duration_s: number;
  job: JobInfo;
}

export interface DocumentSummary {
  title: string | null;
  language: string;
  doc_type: string;
  engine: string;
  page_count: number;
  block_count: number;
  char_count: number;
  is_digital: boolean;
}

export interface JobInfo {
  id: string;
  source_name: string;
  status: JobStatus;
  stage: string;
  progress: ProgressInfo;
  options: JobOptions;
  created_at: string;
  updated_at: string;
  engine: string | null;
  page_count: number | null;
  checkpoint_pages: number;
  can_resume: boolean;
  error: string | null;
  warnings: string[];
  fixes: string[];
  latex_errors: LatexErrorInfo[];
  summary: DocumentSummary | null;
  has_tex: boolean;
  has_pdf: boolean;
  pdf_page_count: number | null;
  edited: boolean;
}

export interface EngineCapability {
  name: string;
  available: boolean;
  models_ready: boolean;
}

export interface TectonicCapability {
  available: boolean;
  version: string | null;
  cache_ready: boolean;
  cache_files: number;
}

export interface CapabilitiesInfo {
  version: string;
  offline_only: boolean;
  engines: EngineCapability[];
  modes: string[];
  tectonic: TectonicCapability;
  formula_ready: boolean;
}

export interface ApiAuth {
  url: string;
  token: string;
}

export interface HealthInfo {
  status: "ok";
  version: string;
  offline_only: boolean;
}
