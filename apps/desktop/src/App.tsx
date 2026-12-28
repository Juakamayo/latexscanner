import { useCallback, useEffect, useState } from "react";
import {
  cancelJob,
  createJobFromFile,
  deleteJob,
  getCapabilities,
  getHealth,
  getJob,
  getTex,
  listJobs,
  resetAuth,
  resumeJob,
} from "./api";
import type { CapabilitiesInfo, JobInfo, JobOptions } from "./types";
import { errorMessage, isActiveStatus } from "./format";
import { JobSidebar } from "./components/JobSidebar";
import { ReviewPane } from "./components/ReviewPane";
import { UploadPanel } from "./components/UploadPanel";

type BackendState = "connecting" | "ready" | "error";

function upsertJob(jobs: JobInfo[], job: JobInfo): JobInfo[] {
  if (jobs.some((item) => item.id === job.id)) {
    return jobs.map((item) => (item.id === job.id ? job : item));
  }
  return [job, ...jobs];
}

export default function App() {
  const [backendState, setBackendState] = useState<BackendState>("connecting");
  const [backendError, setBackendError] = useState<string | null>(null);
  const [retryNonce, setRetryNonce] = useState(0);
  const [capabilities, setCapabilities] = useState<CapabilitiesInfo | null>(null);
  const [jobs, setJobs] = useState<JobInfo[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [job, setJob] = useState<JobInfo | null>(null);
  const [tex, setTex] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState<"cancel" | "resume" | "delete" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pollNonce, setPollNonce] = useState(0);

  // Initial handshake with the local FastAPI backend (retries while Tauri spawns it).
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    resetAuth();

    const attemptConnect = async (attempt: number): Promise<void> => {
      if (cancelled) {
        return;
      }
      setBackendState("connecting");
      setBackendError(null);
      try {
        await getHealth();
        const [caps, list] = await Promise.all([getCapabilities(), listJobs()]);
        if (cancelled) {
          return;
        }
        setCapabilities(caps);
        setJobs(list);
        setBackendState("ready");
      } catch (caught: unknown) {
        if (cancelled) {
          return;
        }
        if (attempt < 40) {
          timer = window.setTimeout(() => void attemptConnect(attempt + 1), 700);
        } else {
          setBackendError(errorMessage(caught));
          setBackendState("error");
        }
      }
    };
    void attemptConnect(0);
    return () => {
      cancelled = true;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [retryNonce]);

  // Poll the selected job and fetch its LaTeX whenever available.
  useEffect(() => {
    if (selectedJobId === null) {
      setJob(null);
      setTex("");
      setLoadError(null);
      return;
    }
    let cancelled = false;
    let timer: number | undefined;
    const jobId = selectedJobId;

    const load = async (): Promise<void> => {
      try {
        const data = await getJob(jobId);
        if (cancelled) {
          return;
        }
        setLoadError(null);
        setJob(data);
        setJobs((previous) => upsertJob(previous, data));
        if (data.has_tex) {
          try {
            const source = await getTex(jobId);
            if (!cancelled) {
              setTex(source);
            }
          } catch {
            if (!cancelled && !data.has_tex) {
              setTex("");
            }
          }
        } else {
          setTex("");
        }
        if (isActiveStatus(data.status)) {
          timer = window.setTimeout(() => void load(), 650);
        } else {
          setActionBusy(null);
          try {
            const list = await listJobs();
            if (!cancelled) {
              setJobs(list);
            }
          } catch {
            // Keep the locally merged list if refreshing history fails.
          }
        }
      } catch (caught: unknown) {
        if (cancelled) {
          return;
        }
        setLoadError(errorMessage(caught));
        timer = window.setTimeout(() => void load(), 1500);
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [selectedJobId, pollNonce]);

  const handleCreate = useCallback(async (file: File, options: JobOptions): Promise<void> => {
    setUploading(true);
    setUploadError(null);
    setActionError(null);
    try {
      const created = await createJobFromFile(file, options);
      setJobs((previous) => upsertJob(previous, created));
      setJob(created);
      setTex("");
      setActionBusy(null);
      setSelectedJobId(created.id);
    } catch (caught: unknown) {
      setUploadError(errorMessage(caught));
    } finally {
      setUploading(false);
    }
  }, []);

  const handleNew = useCallback((): void => {
    setSelectedJobId(null);
    setJob(null);
    setTex("");
    setActionError(null);
    setActionBusy(null);
    setUploadError(null);
    setLoadError(null);
  }, []);

  const handleSelect = useCallback(
    (jobId: string): void => {
      if (jobId === selectedJobId) {
        return;
      }
      const found = jobs.find((item) => item.id === jobId) ?? null;
      setSelectedJobId(jobId);
      setJob(found);
      setTex("");
      setActionError(null);
      setActionBusy(null);
      setLoadError(null);
    },
    [jobs, selectedJobId],
  );

  const handleCancel = useCallback(async (): Promise<void> => {
    if (!job) {
      return;
    }
    setActionBusy("cancel");
    setActionError(null);
    try {
      const updated = await cancelJob(job.id);
      setJob(updated);
      setJobs((previous) => upsertJob(previous, updated));
      if (!isActiveStatus(updated.status)) {
        setActionBusy(null);
      }
    } catch (caught: unknown) {
      setActionBusy(null);
      setActionError(errorMessage(caught));
    }
  }, [job]);

  const handleResume = useCallback(async (): Promise<void> => {
    if (!job) {
      return;
    }
    setActionBusy("resume");
    setActionError(null);
    try {
      const updated = await resumeJob(job.id);
      setJob(updated);
      setJobs((previous) => upsertJob(previous, updated));
      setPollNonce((value) => value + 1);
    } catch (caught: unknown) {
      setActionBusy(null);
      setActionError(errorMessage(caught));
    }
  }, [job]);

  const handleDelete = useCallback(async (): Promise<void> => {
    if (!job) {
      return;
    }
    setActionBusy("delete");
    setActionError(null);
    try {
      await deleteJob(job.id);
      setJobs((previous) => previous.filter((item) => item.id !== job.id));
      handleNew();
    } catch (caught: unknown) {
      setActionBusy(null);
      setActionError(errorMessage(caught));
    }
  }, [handleNew, job]);

  if (backendState === "connecting" && capabilities === null) {
    return (
      <div className="splash">
        <div className="splash__card">
          <div className="brand-mark" aria-hidden="true">
            TeX
          </div>
          <h1>LaTeXScanner</h1>
          <p>Iniciando el motor local…</p>
          <span className="spinner" aria-hidden="true" />
          <small>Todo el procesamiento ocurre en este equipo.</small>
        </div>
      </div>
    );
  }

  if (backendState === "error") {
    return (
      <div className="splash">
        <div className="splash__card splash__card--error">
          <div className="brand-mark" aria-hidden="true">
            TeX
          </div>
          <h1>No se pudo iniciar el motor local</h1>
          <p>{backendError ?? "Comprueba que el backend local esté disponible."}</p>
          <button
            type="button"
            className="button button--primary"
            onClick={() => {
              setRetryNonce((value) => value + 1);
            }}
          >
            Reintentar conexión
          </button>
          <small>
            En desarrollo también puedes ejecutar{" "}
            <code>uv run latexscanner serve</code> en la raíz del proyecto.
          </small>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar__brand">
          <div className="brand-mark brand-mark--small" aria-hidden="true">
            TeX
          </div>
          <div>
            <strong>LaTeXScanner</strong>
            <span>Documentos a LaTeX, 100 % en local</span>
          </div>
        </div>
        <div className="topbar__status">
          <span className="offline-pill">
            <span className="dot" aria-hidden="true" />
            Sin red · sin telemetría
          </span>
          {capabilities && (
            <span className="version-pill" title={`Versión ${capabilities.version}`}>
              v{capabilities.version}
            </span>
          )}
        </div>
      </header>

      <div className="workspace">
        <JobSidebar
          jobs={jobs}
          selectedJobId={selectedJobId}
          onSelect={handleSelect}
          onNew={handleNew}
        />
        <main className="content" key={selectedJobId ?? "new"}>
          {selectedJobId === null ? (
            <UploadPanel
              capabilities={capabilities}
              uploading={uploading}
              uploadError={uploadError}
              onCreate={(file, options) => void handleCreate(file, options)}
            />
          ) : job ? (
            <ReviewPane
              key={job.id}
              job={job}
              tex={tex}
              actionBusy={actionBusy}
              actionError={actionError ?? loadError}
              onCancel={() => void handleCancel()}
              onResume={() => void handleResume()}
              onDelete={() => void handleDelete()}
            />
          ) : (
            <div className="content-placeholder">
              <span className="spinner" aria-hidden="true" />
              <p>{loadError ?? "Cargando trabajo…"}</p>
              {loadError && (
                <button
                  type="button"
                  className="button button--secondary"
                  onClick={() => setPollNonce((value) => value + 1)}
                >
                  Reintentar
                </button>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
