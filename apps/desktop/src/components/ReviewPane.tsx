import { useEffect, useState } from "react";
import { downloadArtifact } from "../api";
import type { JobInfo } from "../types";
import {
  ENGINE_LABELS,
  MODE_LABELS,
  STATUS_LABELS,
  errorMessage,
  isActiveStatus,
  stageLabel,
} from "../format";
import { PageImage } from "./PageImage";

interface ReviewPaneProps {
  job: JobInfo;
  tex: string;
  actionBusy: "cancel" | "resume" | "delete" | null;
  actionError: string | null;
  onCancel: () => void;
  onResume: () => void;
  onDelete: () => void;
}

type Tab = "review" | "tex";
type DownloadKind = "tex" | "zip" | "pdf";

const STAGE_STEPS = [
  { key: "extract", label: "Extracción" },
  { key: "emit", label: "Emisión LaTeX" },
  { key: "verify", label: "Compilación" },
];

const STAGE_ORDER = ["queued", "classify", "extract", "formulas", "emit", "verify", "done"];

function stageIndex(stage: string): number {
  const index = STAGE_ORDER.indexOf(stage);
  return index === -1 ? 0 : index;
}

function compiledPlaceholder(job: JobInfo): string {
  if (!job.options.verify) {
    return "La verificación está desactivada para este trabajo. Actívala para generar el PDF compilado.";
  }
  if (isActiveStatus(job.status)) {
    return job.stage === "verify"
      ? "Compilando el PDF con Tectonic…"
      : "El PDF compilado aparecerá al terminar la extracción y la verificación.";
  }
  if (job.status === "failed") {
    return "No se generó un PDF compilado. Revisa los errores de LaTeX.";
  }
  if (job.status === "cancelled" || job.status === "interrupted") {
    return "Reanuda el trabajo para completar la compilación.";
  }
  return "PDF compilado no disponible.";
}

async function copyWithFallback(text: string): Promise<boolean> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to the selection-based fallback.
    }
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  textarea.remove();
  return ok;
}

export function ReviewPane({
  job,
  tex,
  actionBusy,
  actionError,
  onCancel,
  onResume,
  onDelete,
}: ReviewPaneProps) {
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState<Tab>("review");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [copied, setCopied] = useState(false);
  const [downloading, setDownloading] = useState<DownloadKind | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  useEffect(() => {
    setPage(1);
    setTab("review");
    setCopied(false);
  }, [job.id]);

  const originalPages = job.summary?.page_count ?? job.page_count ?? 0;
  const pdfPages = job.has_pdf ? (job.pdf_page_count ?? 0) : 0;
  const maxPage = Math.max(1, originalPages, pdfPages);
  const safePage = Math.min(page, maxPage);
  const active = isActiveStatus(job.status);
  const total = job.progress.total;
  const current = job.progress.current;
  const percent = total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0;
  const index = stageIndex(job.stage);
  const compiledPageMissing = job.has_pdf && pdfPages > 0 && safePage > pdfPages;

  async function handleDownload(kind: DownloadKind): Promise<void> {
    setDownloading(kind);
    setDownloadError(null);
    try {
      await downloadArtifact(job.id, kind);
    } catch (caught: unknown) {
      setDownloadError(errorMessage(caught));
    } finally {
      setDownloading(null);
    }
  }

  function handleCopy(): void {
    void copyWithFallback(tex).then((ok) => {
      if (ok) {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1800);
      }
    });
  }

  return (
    <section className="job-view">
      <header className="job-header">
        <div className="job-header__title">
          <span className="eyebrow">Trabajo actual</span>
          <div className="job-header__name-row">
            <h1 title={job.source_name}>{job.source_name}</h1>
            <span className={`status-badge status-badge--${job.status}`}>
              {STATUS_LABELS[job.status]}
            </span>
          </div>
          <p className="job-header__meta">
            {MODE_LABELS[job.options.mode]} · Motor:{" "}
            {job.engine
              ? (ENGINE_LABELS[job.engine as keyof typeof ENGINE_LABELS] ?? job.engine)
              : job.options.engine}{" "}
            · DPI {job.options.dpi}
            {job.checkpoint_pages > 0 && job.can_resume
              ? ` · ${job.checkpoint_pages} página(s) guardadas`
              : ""}
          </p>
        </div>
        <div className="job-header__actions">
          {active && (
            <button
              type="button"
              className="button button--danger-ghost"
              onClick={onCancel}
              disabled={actionBusy !== null}
            >
              {actionBusy === "cancel" ? "Cancelando…" : "Cancelar"}
            </button>
          )}
          {!active && job.can_resume && (
            <button
              type="button"
              className="button button--primary"
              onClick={onResume}
              disabled={actionBusy !== null}
            >
              {actionBusy === "resume"
                ? "Reanudando…"
                : job.status === "failed"
                  ? "Reintentar"
                  : "Reanudar"}
            </button>
          )}
          {job.has_tex && !active && !confirmingDelete && (
            <>
              <button
                type="button"
                className="button button--primary"
                onClick={() => void handleDownload("zip")}
                disabled={downloading !== null}
                title="main.tex, figuras y PDF compilado"
              >
                {downloading === "zip" ? "Preparando…" : "Descargar proyecto"}
              </button>
              <button
                type="button"
                className="button button--secondary"
                onClick={() => void handleDownload("tex")}
                disabled={downloading !== null}
              >
                {downloading === "tex" ? "Preparando…" : ".tex"}
              </button>
              {job.has_pdf && (
                <button
                  type="button"
                  className="button button--secondary"
                  onClick={() => void handleDownload("pdf")}
                  disabled={downloading !== null}
                >
                  {downloading === "pdf" ? "Preparando…" : "PDF"}
                </button>
              )}
            </>
          )}
          {!active && !confirmingDelete && (
            <button
              type="button"
              className="button button--ghost"
              onClick={() => setConfirmingDelete(true)}
              disabled={actionBusy !== null}
            >
              Eliminar
            </button>
          )}
          {!active && confirmingDelete && (
            <div className="confirm-delete" role="group" aria-label="Confirmar eliminación">
              <span>Se borrarán la copia del documento y sus resultados.</span>
              <button
                type="button"
                className="button button--danger-ghost"
                onClick={onDelete}
                disabled={actionBusy !== null}
              >
                {actionBusy === "delete" ? "Eliminando…" : "Eliminar"}
              </button>
              <button
                type="button"
                className="button button--ghost"
                onClick={() => setConfirmingDelete(false)}
                disabled={actionBusy !== null}
                autoFocus
              >
                Conservar
              </button>
            </div>
          )}
        </div>
      </header>

      {actionError && (
        <p className="form-error" role="alert">
          {actionError}
        </p>
      )}

      {downloadError && (
        <p className="form-error" role="alert">
          {downloadError}
        </p>
      )}

      {job.status !== "completed" && (
        <div className="progress-card">
          <div className="progress-card__head">
            <div>
              <span className="progress-stage">{stageLabel(job.stage)}</span>
              <p className="progress-message">
                {job.progress.message || "Preparando el trabajo…"}
              </p>
            </div>
            {total > 0 && (
              <div className="page-counter" aria-live="polite">
                <strong>{current}</strong>
                <span>/ {total} páginas</span>
              </div>
            )}
          </div>
          <div
            className={`progress-bar${
              job.status === "failed"
                ? " progress-bar--failed"
                : job.status === "cancelled" || job.status === "interrupted"
                  ? " progress-bar--muted"
                  : ""
            }${active && total === 0 ? " progress-bar--indeterminate" : ""}`}
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={total || 100}
            aria-valuenow={total > 0 ? current : undefined}
            aria-label="Progreso de la conversión"
          >
            <span style={{ width: total > 0 ? `${percent}%` : "35%" }} />
          </div>
          <div className="stage-track" aria-label="Etapas">
            {STAGE_STEPS.filter((step) => step.key !== "verify" || job.options.verify).map(
              (step, stepPosition) => {
                const stepStages =
                  step.key === "extract"
                    ? ["classify", "extract", "formulas"]
                    : step.key === "emit"
                      ? ["emit"]
                      : ["verify"];
                const stepIndex = Math.min(...stepStages.map(stageIndex));
                const nextStep = STAGE_STEPS[stepPosition + 1];
                const nextIndex = nextStep
                  ? Math.min(
                      ...(nextStep.key === "emit"
                        ? ["emit"]
                        : nextStep.key === "verify"
                          ? ["verify"]
                          : ["done"]
                      ).map(stageIndex),
                    )
                  : stageIndex("done");
                const done =
                  !active && job.status !== "failed" ? index > stepIndex : index >= nextIndex;
                const currentStep =
                  active &&
                  !done &&
                  (step.key === "extract"
                    ? ["classify", "extract", "formulas"].includes(job.stage)
                    : step.key === "emit"
                      ? job.stage === "emit"
                      : job.stage === "verify");
                return (
                  <span
                    key={step.key}
                    className={`stage-pill${done ? " stage-pill--done" : ""}${
                      currentStep ? " stage-pill--active" : ""
                    }`}
                  >
                    <span className="stage-pill__dot" aria-hidden="true" />
                    {step.label}
                  </span>
                );
              },
            )}
          </div>
        </div>
      )}

      <div className="tabs" role="tablist" aria-label="Resultado">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "review"}
          className={`tab${tab === "review" ? " tab--active" : ""}`}
          onClick={() => setTab("review")}
        >
          Revisión lado a lado
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "tex"}
          className={`tab${tab === "tex" ? " tab--active" : ""}`}
          onClick={() => setTab("tex")}
        >
          Código LaTeX
        </button>
      </div>

      {tab === "review" ? (
        <div className="review-tab">
          <div className="review-toolbar">
            <div className="page-nav">
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setPage(Math.max(1, safePage - 1))}
                disabled={safePage <= 1}
              >
                ← Anterior
              </button>
              <span className="page-indicator">
                Página <strong>{safePage}</strong> de {maxPage}
              </span>
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setPage(Math.min(maxPage, safePage + 1))}
                disabled={safePage >= maxPage}
              >
                Siguiente →
              </button>
            </div>
            <span className="review-toolbar__hint">
              Compara la página original con el PDF compilado.
            </span>
          </div>

          <div className="review-grid">
            <article className="page-panel">
              <header className="page-panel__header">
                <div>
                  <h3>Original</h3>
                  <span>{job.source_name}</span>
                </div>
                <span className="page-panel__tag">Entrada</span>
              </header>
              <div className="page-panel__canvas">
                <PageImage
                  jobId={job.id}
                  kind="original"
                  page={safePage}
                  enabled={true}
                />
              </div>
            </article>

            <article className="page-panel">
              <header className="page-panel__header">
                <div>
                  <h3>PDF compilado</h3>
                  <span>main.pdf</span>
                </div>
                <span className="page-panel__tag page-panel__tag--accent">Salida</span>
              </header>
              <div className="page-panel__canvas">
                {job.has_pdf ? (
                  compiledPageMissing ? (
                    <div className="page-placeholder page-placeholder--muted">
                      <span>
                        El PDF compilado tiene {pdfPages} página(s); esta página no está en el
                        PDF.
                      </span>
                    </div>
                  ) : (
                    <PageImage
                      jobId={job.id}
                      kind="compiled"
                      page={safePage}
                      enabled={true}
                      refreshKey={`${job.updated_at}-${job.pdf_page_count ?? 0}`}
                    />
                  )
                ) : (
                  <div className="page-placeholder page-placeholder--muted">
                    <span>{compiledPlaceholder(job)}</span>
                  </div>
                )}
              </div>
            </article>
          </div>

          {(job.summary ||
            job.warnings.length > 0 ||
            job.fixes.length > 0 ||
            job.error ||
            job.latex_errors.length > 0) && (
            <div className="result-grid">
              {job.summary && (
                <article className="card">
                  <h3>Resumen del documento</h3>
                  <dl className="summary-list">
                    <div>
                      <dt>Páginas</dt>
                      <dd>{job.summary.page_count}</dd>
                    </div>
                    <div>
                      <dt>Bloques</dt>
                      <dd>{job.summary.block_count}</dd>
                    </div>
                    <div>
                      <dt>Caracteres</dt>
                      <dd>{job.summary.char_count}</dd>
                    </div>
                    <div>
                      <dt>Motor</dt>
                      <dd>{job.summary.engine}</dd>
                    </div>
                    <div>
                      <dt>Idioma</dt>
                      <dd>{job.summary.language}</dd>
                    </div>
                    <div>
                      <dt>Tipo</dt>
                      <dd>{job.summary.doc_type}</dd>
                    </div>
                    <div>
                      <dt>Capa de texto</dt>
                      <dd>{job.summary.is_digital ? "Sí (digital)" : "No (OCR)"}</dd>
                    </div>
                  </dl>
                </article>
              )}

              {(job.error || job.latex_errors.length > 0) && (
                <article className="card card--danger">
                  <h3>Errores</h3>
                  {job.error && <p className="card__lead">{job.error}</p>}
                  {job.latex_errors.length > 0 && (
                    <ul className="issue-list issue-list--error">
                      {job.latex_errors.map((error, errorIndex) => (
                        <li key={`${error.message}-${error.line ?? "s"}-${errorIndex}`}>
                          {error.line !== null && (
                            <span className="issue-line">Línea {error.line}</span>
                          )}
                          {error.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </article>
              )}

              {job.fixes.length > 0 && (
                <article className="card card--info">
                  <h3>Correcciones automáticas ({job.fixes.length})</h3>
                  <ul className="issue-list">
                    {job.fixes.map((fix, fixIndex) => (
                      <li key={`${fix}-${fixIndex}`}>{fix}</li>
                    ))}
                  </ul>
                </article>
              )}

              {job.warnings.length > 0 && (
                <article className="card card--warning">
                  <h3>Avisos ({job.warnings.length})</h3>
                  <ul className="issue-list">
                    {job.warnings.map((warning, warningIndex) => (
                      <li key={`${warning}-${warningIndex}`}>{warning}</li>
                    ))}
                  </ul>
                </article>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="tex-tab">
          <div className="tex-toolbar">
            <div>
              <h3>main.tex</h3>
              <span>Generado localmente con el emisor {job.options.mode}.</span>
            </div>
            <div className="tex-toolbar__actions">
              <button
                type="button"
                className="button button--secondary button--small"
                onClick={handleCopy}
                disabled={!tex}
              >
                {copied ? "Copiado" : "Copiar LaTeX"}
              </button>
              <button
                type="button"
                className="button button--secondary button--small"
                onClick={() => void handleDownload("tex")}
                disabled={!job.has_tex || downloading !== null}
              >
                Descargar .tex
              </button>
            </div>
          </div>
          {job.has_tex && tex ? (
            <pre className="code-view">
              <code>{tex}</code>
            </pre>
          ) : (
            <div className="page-placeholder page-placeholder--muted tex-empty">
              <span>
                {job.has_tex
                  ? "Cargando el código LaTeX…"
                  : "El código LaTeX aparecerá cuando termine la generación."}
              </span>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
