import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { setDiagnostics } from "@codemirror/lint";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { compileSource, getSource, restoreSource, saveSource } from "../api";
import { dismissDoubt, listDoubts, loadDoubts, replaceDoubt } from "../editor/doubts";
import { latexSetup } from "../editor/setup";
import { errorMessage } from "../format";
import type { DoubtInfo, DoubtLevel, JobInfo, LatexErrorInfo } from "../types";
import { OriginalCrop } from "./OriginalCrop";
import { PageImage } from "./PageImage";

interface LatexEditorProps {
  job: JobInfo;
  /** Lets the parent save pending changes before a download. */
  flushRef: RefObject<(() => Promise<void>) | null>;
  onJobChange: (job: JobInfo) => void;
}

const LEVELS: Array<{ level: DoubtLevel; label: string; help: string }> = [
  { level: "error", label: "Probable error", help: "Poca seguridad o palabra que no existe" },
  { level: "check", label: "Conviene revisar", help: "Nombres, cifras o lectura con dudas" },
  { level: "handwriting", label: "Manuscrito", help: "Se conserva como imagen, sin transcribir" },
];

const ERROR_LABELS: Record<string, string> = {
  undefined_control_sequence: "Comando desconocido",
  undefined_environment: "Entorno desconocido",
  unclosed_environment: "Un entorno se abre y no se cierra bien",
  unescaped_character: "Carácter especial sin escapar (&, #, _, $…)",
  missing_file: "No se encuentra un archivo",
  unicode: "Carácter que la fuente no admite",
};

const SAVE_DELAY = 800;

type SaveState = "saved" | "pending" | "error";
type Pane = "compiled" | "original";

export function LatexEditor({ job, flushRef, onJobChange }: LatexEditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const dirty = useRef(false);
  const saving = useRef<Promise<void>>(Promise.resolve());
  const compileRef = useRef<() => void>(() => undefined);
  const jobChange = useRef(onJobChange);
  jobChange.current = onJobChange;

  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [edited, setEdited] = useState(job.edited);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [doubts, setDoubts] = useState<DoubtInfo[]>([]);
  const [cursor, setCursor] = useState(0);
  const [compiling, setCompiling] = useState(false);
  const [errors, setErrors] = useState<LatexErrorInfo[]>(job.latex_errors);
  const [compiledAt, setCompiledAt] = useState(0);
  const [duration, setDuration] = useState<number | null>(null);
  const [stale, setStale] = useState(false);
  const [pane, setPane] = useState<Pane>("compiled");
  const [page, setPage] = useState(1);
  const [confirmingRestore, setConfirmingRestore] = useState(false);

  const flush = useCallback((): Promise<void> => {
    window.clearTimeout(timer.current);
    // One save after another, so that an old one never overwrites a new one.
    const next = saving.current
      .catch(() => undefined)
      .then(async () => {
        const editor = view.current;
        if (!editor || !dirty.current) {
          return;
        }
        dirty.current = false;
        try {
          const updated = await saveSource(job.id, {
            tex: editor.state.doc.toString(),
            doubts: listDoubts(editor.state),
          });
          jobChange.current(updated);
          setEdited(updated.edited);
          if (!dirty.current) {
            setSaveState("saved");
          }
        } catch (caught: unknown) {
          dirty.current = true;
          setSaveState("error");
          setMessage(errorMessage(caught));
          throw caught;
        }
      });
    saving.current = next;
    return next;
  }, [job.id]);

  const compile = useCallback(async (): Promise<void> => {
    setCompiling(true);
    setMessage(null);
    try {
      await flush();
      const result = await compileSource(job.id);
      jobChange.current(result.job);
      setErrors(result.errors);
      setDuration(result.duration_s);
      if (result.ok) {
        setCompiledAt((value) => value + 1);
        setPane("compiled");
        setStale(dirty.current);
      }
    } catch (caught: unknown) {
      setMessage(errorMessage(caught));
    } finally {
      setCompiling(false);
    }
  }, [flush, job.id]);

  compileRef.current = () => {
    if (!compiling) {
      void compile();
    }
  };

  // The editor lives as long as this component; React only observes it.
  useEffect(() => {
    let active = true;
    const createState = (tex: string) =>
      EditorState.create({
        doc: tex,
        extensions: [
          latexSetup(() => compileRef.current()),
          EditorView.updateListener.of((update) => {
            const found = listDoubts(update.state);
            const doubtsChanged =
              JSON.stringify(found) !== JSON.stringify(listDoubts(update.startState));
            if (update.docChanged || doubtsChanged) {
              setDoubts(found);
            }
            if (update.docChanged || update.selectionSet) {
              setCursor(update.state.selection.main.head);
            }
            if (update.docChanged) {
              setStale(true);
            }
            if (update.docChanged || (doubtsChanged && view.current)) {
              dirty.current = true;
              setSaveState("pending");
              window.clearTimeout(timer.current);
              timer.current = window.setTimeout(() => {
                void flush().catch(() => undefined);
              }, SAVE_DELAY);
            }
          }),
        ],
      });
    getSource(job.id)
      .then((source) => {
        if (!active || !host.current) {
          return;
        }
        const editor = new EditorView({ state: createState(source.tex), parent: host.current });
        // Assigned after loading the doubts: that is not a change of the user.
        loadDoubts(editor, source.doubts);
        view.current = editor;
        setEdited(source.edited);
        setReady(true);
      })
      .catch((caught: unknown) => {
        if (active) {
          setMessage(errorMessage(caught));
        }
      });
    const leave = () => void flush().catch(() => undefined);
    window.addEventListener("blur", leave);
    window.addEventListener("pagehide", leave);
    return () => {
      active = false;
      window.removeEventListener("blur", leave);
      window.removeEventListener("pagehide", leave);
      const editor = view.current;
      void flush()
        .catch(() => undefined)
        .finally(() => {
          editor?.destroy();
        });
    };
  }, [flush, job.id]);

  useEffect(() => {
    flushRef.current = flush;
    return () => {
      flushRef.current = null;
    };
  }, [flush, flushRef]);

  // Show the errors of the last compilation beside their lines.
  useEffect(() => {
    const editor = view.current;
    if (!editor || !ready) {
      return;
    }
    const lines = editor.state.doc.lines;
    const diagnostics = errors.flatMap((error) => {
      if (error.line === null || error.line < 1 || error.line > lines) {
        return [];
      }
      const line = editor.state.doc.line(error.line);
      return [
        {
          from: line.from,
          to: line.to,
          severity: "error" as const,
          message: describe(error),
        },
      ];
    });
    editor.dispatch(setDiagnostics(editor.state, diagnostics));
  }, [errors, ready]);

  const current = doubts.find((doubt) => doubt.start <= cursor && cursor <= doubt.end) ?? null;
  const position = current ? doubts.indexOf(current) : -1;

  function goTo(from: number, to: number): void {
    const editor = view.current;
    if (editor) {
      editor.dispatch({
        selection: { anchor: from, head: to },
        effects: EditorView.scrollIntoView(from, { y: "center" }),
      });
      editor.focus();
    }
  }

  function step(direction: 1 | -1): void {
    const next =
      direction === 1
        ? (doubts.find((doubt) => doubt.start > cursor && doubt !== current) ?? doubts[0])
        : ([...doubts].reverse().find((doubt) => doubt.end < cursor && doubt !== current) ??
          doubts[doubts.length - 1]);
    if (next) {
      goTo(next.start, next.end);
      if (next.page !== null) {
        setPage(next.page);
      }
    }
  }

  function goToLine(number: number): void {
    const editor = view.current;
    if (editor && number >= 1 && number <= editor.state.doc.lines) {
      const line = editor.state.doc.line(number);
      goTo(line.from, line.to);
    }
  }

  async function restore(): Promise<void> {
    setConfirmingRestore(false);
    setMessage(null);
    try {
      await flush();
      const source = await restoreSource(job.id);
      const editor = view.current;
      if (editor) {
        editor.dispatch({
          changes: { from: 0, to: editor.state.doc.length, insert: source.tex },
        });
        loadDoubts(editor, source.doubts);
        // Already stored by the engine.
        window.clearTimeout(timer.current);
        dirty.current = false;
        setSaveState("saved");
      }
      setEdited(false);
      setErrors([]);
      jobChange.current({ ...job, edited: false });
    } catch (caught: unknown) {
      setMessage(errorMessage(caught));
    }
  }

  const originalPages = job.summary?.page_count ?? job.page_count ?? 1;
  const pages = Math.max(1, pane === "compiled" ? (job.pdf_page_count ?? 1) : originalPages);
  const shownPage = Math.min(page, pages);

  return (
    <div className="latex-editor">
      <div className="latex-editor__bar">
        <button
          type="button"
          className="button button--primary button--small"
          onClick={() => void compile()}
          disabled={!ready || compiling}
          title="Ctrl + Intro"
        >
          {compiling ? "Compilando…" : "Compilar"}
        </button>
        <span className={`save-state save-state--${saveState}`} role="status">
          {saveState === "saved"
            ? "Guardado"
            : saveState === "pending"
              ? "Guardando…"
              : "Sin guardar"}
        </span>
        <span className="latex-editor__space" />
        {LEVELS.map(({ level, label, help }) => {
          const count = doubts.filter((doubt) => doubt.level === level).length;
          return (
            <span key={level} className={`doubt-key doubt-key--${level}`} title={help}>
              {label} <strong>{count}</strong>
            </span>
          );
        })}
        <button
          type="button"
          className="button button--ghost button--small"
          onClick={() => step(-1)}
          disabled={doubts.length === 0}
          aria-label="Duda anterior"
        >
          ←
        </button>
        <button
          type="button"
          className="button button--secondary button--small"
          onClick={() => step(1)}
          disabled={doubts.length === 0}
        >
          Siguiente duda →
        </button>
      </div>

      {message && (
        <p className="form-error" role="alert">
          {message}
        </p>
      )}

      <div className="latex-editor__grid">
        <div className="latex-editor__code">
          {current && (
            <div className={`doubt-card doubt-card--${current.level}`} role="status">
              {current.page !== null && current.box && (
                <OriginalCrop jobId={job.id} page={current.page} box={current.box} />
              )}
              <div className="doubt-card__text">
                <strong>
                  Duda {position + 1} de {doubts.length}
                </strong>
                <span>{current.reason}</span>
              </div>
              <div className="doubt-card__actions">
                {current.suggestion && (
                  <button
                    type="button"
                    className="button button--secondary button--small"
                    onClick={() => {
                      const editor = view.current;
                      if (editor && current.suggestion) {
                        replaceDoubt(editor, current, current.suggestion);
                      }
                    }}
                  >
                    {current.level === "handwriting"
                      ? "Escribirlo como texto"
                      : `Cambiar por «${current.suggestion}»`}
                  </button>
                )}
                <button
                  type="button"
                  className="button button--ghost button--small"
                  onClick={() => {
                    const editor = view.current;
                    if (editor) {
                      dismissDoubt(editor, current);
                      editor.focus();
                    }
                  }}
                >
                  Está bien
                </button>
              </div>
            </div>
          )}
          <div className="latex-editor__host" ref={host}>
            {!ready && !message && (
              <div className="page-placeholder page-placeholder--muted">
                <span>Cargando el código LaTeX…</span>
              </div>
            )}
          </div>
          {errors.length > 0 && (
            <div className="compile-errors" role="alert">
              <strong>
                No se pudo compilar{job.has_pdf ? ": se muestra el último PDF correcto" : ""}
              </strong>
              <ul>
                {errors.slice(0, 20).map((error, index) => (
                  <li key={`${error.line ?? "s"}-${index}`}>
                    {error.line !== null && (
                      <button
                        type="button"
                        className="link-button"
                        onClick={() => goToLine(error.line ?? 1)}
                      >
                        Línea {error.line}
                      </button>
                    )}{" "}
                    {describe(error)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <article className="page-panel latex-editor__preview">
          <header className="page-panel__header">
            <div className="pane-switch" role="group" aria-label="Página mostrada">
              <button
                type="button"
                aria-pressed={pane === "compiled"}
                onClick={() => setPane("compiled")}
              >
                PDF
              </button>
              <button
                type="button"
                aria-pressed={pane === "original"}
                onClick={() => setPane("original")}
              >
                Original
              </button>
            </div>
            <div className="page-nav">
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setPage(Math.max(1, shownPage - 1))}
                disabled={shownPage <= 1}
                aria-label="Página anterior"
              >
                ←
              </button>
              <span>
                {shownPage} / {pages}
              </span>
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setPage(Math.min(pages, shownPage + 1))}
                disabled={shownPage >= pages}
                aria-label="Página siguiente"
              >
                →
              </button>
            </div>
          </header>
          <div className="page-panel__canvas">
            {pane === "original" || job.has_pdf ? (
              <PageImage
                jobId={job.id}
                kind={pane}
                page={shownPage}
                enabled={true}
                refreshKey={pane === "compiled" ? String(compiledAt) : undefined}
              />
            ) : (
              <div className="page-placeholder page-placeholder--muted">
                <span>Pulsa «Compilar» para generar el PDF.</span>
              </div>
            )}
          </div>
          <footer className="latex-editor__status">
            {pane === "compiled" && job.has_pdf && (stale || errors.length > 0)
              ? "Hay cambios que aún no están en el PDF."
              : duration !== null && errors.length === 0
                ? `Compilado en ${duration.toFixed(1).replace(".", ",")} s, sin red.`
                : "Todo se compila en este equipo, sin red."}
          </footer>
        </article>
      </div>

      {edited && (
        <div className="latex-editor__restore">
          {confirmingRestore ? (
            <>
              <span>Se perderán todos tus cambios en el código.</span>
              <button
                type="button"
                className="button button--danger-ghost button--small"
                onClick={() => void restore()}
              >
                Recuperar el original
              </button>
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setConfirmingRestore(false)}
                autoFocus
              >
                Conservar mis cambios
              </button>
            </>
          ) : (
            <button
              type="button"
              className="link-button"
              onClick={() => setConfirmingRestore(true)}
            >
              Volver al código que generó la conversión
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function describe(error: LatexErrorInfo): string {
  const label = ERROR_LABELS[error.kind];
  return label ? `${label}: ${error.message}` : error.message;
}
