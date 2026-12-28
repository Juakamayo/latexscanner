import { useRef, useState } from "react";
import type { ChangeEvent, DragEvent, FormEvent } from "react";
import type { CapabilitiesInfo, EngineName, JobOptions, OutputMode } from "../types";
import { ENGINE_LABELS, MODE_LABELS, formatBytes } from "../format";

const DPI_CHOICES = [
  { value: 150, label: "Rápida (150 ppp)" },
  { value: 200, label: "Normal (200 ppp)" },
  { value: 300, label: "Alta (300 ppp)" },
  { value: 400, label: "Muy alta (400 ppp), más lenta" },
];

const SUPPORTED_EXTENSIONS = [
  ".pdf",
  ".png",
  ".jpg",
  ".jpeg",
  ".tif",
  ".tiff",
  ".bmp",
  ".webp",
];

interface UploadPanelProps {
  capabilities: CapabilitiesInfo | null;
  uploading: boolean;
  uploadError: string | null;
  onCreate: (file: File, options: JobOptions) => void;
}

function hasSupportedExtension(name: string): boolean {
  const lower = name.toLowerCase();
  return SUPPORTED_EXTENSIONS.some((extension) => lower.endsWith(extension));
}

export function UploadPanel({
  capabilities,
  uploading,
  uploadError,
  onCreate,
}: UploadPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const [mode, setMode] = useState<OutputMode>("hybrid");
  const [engine, setEngine] = useState<EngineName>("auto");
  const [dpi, setDpi] = useState(200);
  const [verify, setVerify] = useState(true);

  const tectonicReady =
    capabilities !== null &&
    capabilities.tectonic.available &&
    capabilities.tectonic.cache_ready;

  function engineAvailable(name: EngineName): boolean {
    if (name === "auto" || name === "digital") {
      return true;
    }
    const found = capabilities?.engines.find((item) => item.name === name);
    if (!found || !found.available) {
      return false;
    }
    if (name === "docling" && !found.models_ready) {
      return false;
    }
    return true;
  }

  function engineOptionLabel(name: EngineName): string {
    const base = ENGINE_LABELS[name];
    if (engineAvailable(name)) {
      return base;
    }
    if (name === "docling") {
      return `${base} — no disponible o faltan modelos`;
    }
    return `${base} — no instalado`;
  }

  function chooseFile(candidate: File | null): void {
    if (!candidate) {
      return;
    }
    if (!hasSupportedExtension(candidate.name)) {
      setLocalError("Formato no soportado. Usa PDF, PNG, JPG, TIFF, BMP o WebP.");
      return;
    }
    if (candidate.size === 0) {
      setLocalError("El archivo está vacío.");
      return;
    }
    setLocalError(null);
    setFile(candidate);
  }

  function onInputChange(event: ChangeEvent<HTMLInputElement>): void {
    chooseFile(event.target.files?.[0] ?? null);
    event.target.value = "";
  }

  function onDragOver(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    setDragging(true);
  }

  function onDragLeave(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault();
    setDragging(false);
  }

  function onDrop(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault();
    setDragging(false);
    chooseFile(event.dataTransfer.files?.[0] ?? null);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    if (!file) {
      setLocalError("Selecciona o arrastra un documento primero.");
      return;
    }
    onCreate(file, { mode, engine, dpi, verify: verify && tectonicReady });
  }

  const shownError = localError ?? uploadError;

  return (
    <section className="upload-layout">
      <div className="hero">
        <span className="eyebrow">Conversión local a LaTeX</span>
        <h1>De PDF o imagen a LaTeX compilable, sin salir de tu equipo.</h1>
        <p>
          Arrastra un documento, elige cómo quieres la salida y revisa el resultado página a
          página frente al PDF compilado. Sin nube, sin telemetría y sin conexiones en tiempo de
          ejecución.
        </p>
      </div>

      <form className="upload-card" onSubmit={onSubmit}>
        <div
          className={`dropzone${dragging ? " dropzone--active" : ""}${
            file ? " dropzone--filled" : ""
          }`}
          onDragOver={onDragOver}
          onDragLeave={onDragLeave}
          onDrop={onDrop}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              inputRef.current?.click();
            }
          }}
          role="button"
          tabIndex={0}
          aria-label="Seleccionar documento"
        >
          <input
            ref={inputRef}
            className="sr-only"
            type="file"
            accept={SUPPORTED_EXTENSIONS.join(",")}
            onChange={onInputChange}
          />
          {file ? (
            <div className="chosen-file" onClick={(event) => event.stopPropagation()}>
              <div className="chosen-file__icon" aria-hidden="true">
                PDF
              </div>
              <div className="chosen-file__meta">
                <strong>{file.name}</strong>
                <span>{formatBytes(file.size)}</span>
              </div>
              <button
                type="button"
                className="button button--ghost button--small"
                onClick={() => setFile(null)}
                disabled={uploading}
              >
                Cambiar
              </button>
            </div>
          ) : (
            <div className="dropzone__content">
              <div className="dropzone__badge" aria-hidden="true">
                PDF
              </div>
              <strong>Arrastra aquí tu documento</strong>
              <span>o haz clic para elegirlo</span>
              <small>PDF, PNG, JPG, TIFF, BMP o WebP · hasta 512 MB</small>
            </div>
          )}
        </div>

        <div className="options-grid">
          <label className="field">
            <span>Modo de salida</span>
            <select
              value={mode}
              onChange={(event) => setMode(event.target.value as OutputMode)}
              disabled={uploading}
            >
              {(Object.keys(MODE_LABELS) as OutputMode[]).map((value) => (
                <option key={value} value={value}>
                  {MODE_LABELS[value]}
                </option>
              ))}
            </select>
          </label>

          <details className="advanced">
            <summary>Opciones avanzadas</summary>
            <div className="advanced__grid">
              <label className="field">
                <span>Motor de extracción</span>
                <select
                  value={engine}
                  onChange={(event) => setEngine(event.target.value as EngineName)}
                  disabled={uploading}
                >
                  {(Object.keys(ENGINE_LABELS) as EngineName[]).map((value) => (
                    <option key={value} value={value} disabled={!engineAvailable(value)}>
                      {engineOptionLabel(value)}
                    </option>
                  ))}
                </select>
              </label>

              <label className="field">
                <span>Resolución para escaneados</span>
                <select
                  value={dpi}
                  onChange={(event) => setDpi(Number(event.target.value))}
                  disabled={uploading}
                >
                  {DPI_CHOICES.map((choice) => (
                    <option key={choice.value} value={choice.value}>
                      {choice.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </details>

          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={verify && tectonicReady}
              onChange={(event) => setVerify(event.target.checked)}
              disabled={uploading || !tectonicReady}
            />
            <span>
              <strong>Compilar y verificar con Tectonic</strong>
              <small>
                {tectonicReady
                  ? "Compilación 100 % offline usando la caché TeX local."
                  : capabilities?.tectonic.available
                    ? "Falta preparar la caché TeX: ejecuta «latexscanner cache warm» una vez. Mientras tanto obtendrás el .tex sin PDF."
                    : "Tectonic no está instalado. Obtendrás el .tex, pero sin PDF compilado."}
              </small>
            </span>
          </label>
        </div>

        {shownError && (
          <p className="form-error" role="alert">
            {shownError}
          </p>
        )}

        <div className="upload-actions">
          <p className="privacy-note">
            <span className="dot" aria-hidden="true" />
            Procesamiento local: los archivos nunca salen de este equipo.
          </p>
          <button
            type="submit"
            className="button button--primary button--large"
            disabled={uploading || !file}
          >
            {uploading ? (
              <>
                <span className="spinner spinner--light" aria-hidden="true" /> Subiendo documento…
              </>
            ) : (
              "Convertir a LaTeX"
            )}
          </button>
        </div>
      </form>
    </section>
  );
}
