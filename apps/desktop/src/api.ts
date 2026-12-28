import type {
  ApiAuth,
  CapabilitiesInfo,
  CompileInfo,
  HealthInfo,
  JobInfo,
  JobOptions,
  TexEditorInfo,
  TexSource,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

let authPromise: Promise<ApiAuth> | null = null;

async function resolveAuth(): Promise<ApiAuth> {
  if (typeof window !== "undefined" && "__TAURI_INTERNALS__" in window) {
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      const auth = await invoke<ApiAuth>("api_auth");
      return { url: auth.url.replace(/\/$/, ""), token: auth.token };
    } catch (error) {
      console.error("No se pudo obtener la configuración local de Tauri", error);
      throw new Error("No se pudo contactar con el motor local de la aplicación.");
    }
  }
  const url = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
  return { url, token: import.meta.env.VITE_API_TOKEN || "" };
}

export function getAuth(): Promise<ApiAuth> {
  if (authPromise === null) {
    authPromise = resolveAuth().catch((error: unknown) => {
      authPromise = null;
      throw error;
    });
  }
  return authPromise;
}

export function resetAuth(): void {
  authPromise = null;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const auth = await getAuth();
  const headers = new Headers(init.headers);
  if (auth.token) {
    headers.set("X-LaTeXScanner-Token", auth.token);
  }
  let response: Response;
  try {
    response = await fetch(`${auth.url}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("No se pudo conectar con el motor local.", 0);
  }
  if (!response.ok) {
    let detail = `Error local (${response.status})`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof (body as { detail: unknown }).detail === "string"
      ) {
        detail = (body as { detail: string }).detail;
      }
    } catch {
      // Keep the generic message when the body is not JSON.
    }
    throw new ApiError(detail, response.status);
  }
  return response;
}

export async function getHealth(): Promise<HealthInfo> {
  const response = await request("/api/health");
  return (await response.json()) as HealthInfo;
}

export async function getCapabilities(): Promise<CapabilitiesInfo> {
  const response = await request("/api/capabilities");
  return (await response.json()) as CapabilitiesInfo;
}

export async function listJobs(): Promise<JobInfo[]> {
  const response = await request("/api/jobs");
  return (await response.json()) as JobInfo[];
}

export async function getJob(jobId: string): Promise<JobInfo> {
  const response = await request(`/api/jobs/${jobId}`);
  return (await response.json()) as JobInfo;
}

export async function createJobFromFile(
  file: File,
  options: JobOptions,
): Promise<JobInfo> {
  const form = new FormData();
  form.append("file", file, file.name);
  form.append("mode", options.mode);
  form.append("engine", options.engine);
  form.append("dpi", String(options.dpi));
  form.append("verify", options.verify ? "true" : "false");
  const response = await request("/api/jobs", { method: "POST", body: form });
  return (await response.json()) as JobInfo;
}

export async function cancelJob(jobId: string): Promise<JobInfo> {
  const response = await request(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  return (await response.json()) as JobInfo;
}

export async function resumeJob(jobId: string): Promise<JobInfo> {
  const response = await request(`/api/jobs/${jobId}/resume`, { method: "POST" });
  return (await response.json()) as JobInfo;
}

export async function deleteJob(jobId: string): Promise<void> {
  await request(`/api/jobs/${jobId}`, { method: "DELETE" });
}

export async function getSource(jobId: string): Promise<TexEditorInfo> {
  const response = await request(`/api/jobs/${jobId}/source`);
  return (await response.json()) as TexEditorInfo;
}

export async function saveSource(jobId: string, source: TexSource): Promise<JobInfo> {
  const response = await request(`/api/jobs/${jobId}/source`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(source),
  });
  return (await response.json()) as JobInfo;
}

export async function restoreSource(jobId: string): Promise<TexEditorInfo> {
  const response = await request(`/api/jobs/${jobId}/source/restore`, { method: "POST" });
  return (await response.json()) as TexEditorInfo;
}

export async function compileSource(jobId: string): Promise<CompileInfo> {
  const response = await request(`/api/jobs/${jobId}/compile`, { method: "POST" });
  return (await response.json()) as CompileInfo;
}

export async function fetchPreview(
  jobId: string,
  kind: "original" | "compiled",
  page: number,
): Promise<Blob> {
  const response = await request(`/api/jobs/${jobId}/preview/${kind}/${page}`);
  return await response.blob();
}

function filenameFromDisposition(header: string | null): string | null {
  if (!header) {
    return null;
  }
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      return encoded[1];
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain?.[1] ?? null;
}

export async function downloadArtifact(
  jobId: string,
  kind: "tex" | "zip" | "pdf",
): Promise<void> {
  const path =
    kind === "tex"
      ? `/api/jobs/${jobId}/tex?download=true`
      : kind === "zip"
        ? `/api/jobs/${jobId}/project.zip`
        : `/api/jobs/${jobId}/pdf`;
  const response = await request(path);
  const blob = await response.blob();
  const fallback = kind === "tex" ? "main.tex" : kind === "zip" ? "proyecto-latex.zip" : "main.pdf";
  const filename = filenameFromDisposition(response.headers.get("Content-Disposition")) ?? fallback;
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(objectUrl);
}
