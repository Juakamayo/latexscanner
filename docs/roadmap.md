# Roadmap

Cada hito tiene un criterio de aceptación verificable.

| Hito | Entregable | Criterio de aceptación | Estado |
|---|---|---|---|
| **M0** | Scaffold, CLI, IR, PDF digital → `.tex`, tests, CI | `latexscanner convert x.pdf` genera un `.tex` que compila, en Windows y Linux | ✅ |
| **M1** | Docling CPU + clasificador + model manager | PDFs escaneados producen IR con bboxes y tipos de bloque | ✅ |
| **M2** | Emisor híbrido: secciones, listas, tablas, figuras, fórmulas | ≥80 % de los fixtures compila; CER < 2 % en PDFs digitales | ✅ |
| **M3** | Verificación con Tectonic + autofix + caché offline | Errores de compilación < 10 % tras autofix | ✅ |
| **M4** | App Tauri + API + drag & drop + revisión lado a lado | Flujo completo sin terminal | ✅ |
| **M5** | Tiers + fallback VLM + benchmark | Métricas publicadas por tier | ⏳ |
| **M6** | Instaladores NSIS/AppImage/deb + docs + demo | Instalación limpia sin Python | ⏳ |

## Detalle por hito

### M0 — Base ✅

- Repo, licencia, CI (Windows + Ubuntu).
- IR Pydantic.
- Extractor de PDF digital (pdfplumber).
- Emisor LaTeX (títulos, secciones, párrafos, listas, escape).
- CLI `convert`, `info`, `version`.
- Tests unitarios + fixtures reproducibles.

### M1 — Motores y OCR ✅

- Router de motores (`auto`, `digital`, `ocr`, `docling`) con clasificación
  digital/escaneado/mixto por página y tipo de documento.
- OCR ligero con RapidOCR (ONNX Runtime, modelos incluidos en el paquete, sin
  descargas ni PyTorch) para PDFs escaneados e imágenes (PNG, JPG, TIFF, BMP,
  WebP): líneas → párrafos, títulos, secciones, listas, encabezados y pies.
- Motor Docling (CPU) con layout, orden de lectura y TableFormer; usa solo los
  modelos locales de `<models_dir>/docling` y fuerza el modo offline de
  Hugging Face / Transformers.
- Render de páginas a imagen con pypdfium2 (`--dpi`, 72-600) y preproceso
  básico (carga normalizada a RGB).
- Gestor de modelos: catálogo con licencias y tamaño, descarga explícita,
  descarga de archivos reanudable con verificación SHA-256, manifiesto de
  integridad (`models verify`) e importación offline desde ZIP.
- CLI: `--engine`, `--dpi` y grupo `models list|status|download|verify|import|remove`.
- Tests de OCR, Docling, router y modelos (los motores opcionales se omiten si
  no están instalados).

### M2 — Emisor completo ✅

- Orden de lectura por layout (`ir/reading_order.py`): detecta columnas por
  canaleta vertical, separa títulos/anchos por banda horizontal y ordena
  recursivamente (aplicado a líneas digitales, OCR y bloques).
- Extractor digital: tablas con rejilla (`find_tables` → `data["rows"]`),
  figuras embebidas (`page.images` → bloque `figure`), leyendas por proximidad
  y detección heurística de fórmulas (fuentes matemáticas / línea centrada).
- Emisor:
  - `hybrid` (defecto): `figure`/`table` con `\caption`, `equation`,
    `tabularx` + `booktabs`, `\includegraphics` con recorte a `assets/`.
  - `semantic`: estructura lógica sin flotantes; `center` + leyenda en cursiva
    y `equation*`.
  - `faithful`: posicionamiento absoluto con `textpos` (`\TPGrid{1000}{1000}`)
    y saltos de página explícitos.
- Fórmulas: modelo local opcional pix2tex / LaTeX-OCR sobre recortes de página
  (`--extra formula` + `models download formula`, SHA-256 en el catálogo);
  si falta, se emite el texto como `\text{...}` seguro.
- Docling: las tablas exponen filas normalizadas (`data["rows"]`) además de
  HTML/markdown; figuras recortadas a `<salida>/assets/`.
- Tests: CER < 2 % en PDFs digitales, tablas/figuras/fórmulas, columnas
  múltiples, modos de salida y compilación con Tectonic (omitida si falta).

### M3 — Verificación ✅

- Compilador Tectonic (`verify/compiler.py`):
  - `compile_tex` ejecuta `tectonic -X compile` con la caché propia
    (`TECTONIC_CACHE_DIR`) y soporta `--offline` (`--only-cached`).
  - Parseo estructurado de errores (`CompileError`: archivo, línea, tipo,
    paquete/entorno/carácter) a partir de la salida de Tectonic/XeTeX.
  - Binario configurable con `LATEXSCANNER_TECTONIC` o `PATH`.
- Autofix iterativo (`verify/autofix.py`):
  - Añade paquetes faltantes según comandos/entornos usados (`graphicx`,
    `booktabs`, `tabularx`, `array`, `amsmath`, `textpos`, `geometry`,
    `hyperref`...).
  - Cierra entornos abiertos, corrige `\end` desparejados y elimina sobrantes.
  - Escapa `&`, `#`, `_`, `^` en la línea señalada por el error (respetando
    comentarios y matemáticas en línea), sustituye caracteres Unicode no
    soportados y desenvuelve entornos desconocidos.
  - Reintenta hasta `--max-rounds` (3 por defecto) y escribe el `.tex` corregido.
- CLI:
  - `latexscanner verify archivo.tex [--offline] [--max-rounds N]`.
  - `latexscanner convert ... --verify [--offline]`.
  - Grupo `latexscanner cache status|warm`: estado de la caché TeX y
    precalentado explícito (con red) para uso air-gapped.
  - Variable `LATEXSCANNER_OFFLINE=1` fuerza verificación sin red; la caché se
    puede ubicar con `LATEXSCANNER_TEX_CACHE`.
- `verify/cache.py`: plantillas que ejercitan todos los paquetes del emisor y
  un artículo plano con Computer Modern; el precalentado deja caché utilizable
  con `--only-cached`.
- Tests unitarios (sin Tectonic) + integración real con Tectonic (`-m latex`)
  que verifican autofix, compilación offline y CLI.

### M4 — Escritorio ✅

- Backend FastAPI local (`latexscanner.api`):
  - Solo loopback (`127.0.0.1`/`localhost`/`::1`), `uvicorn` lazy import,
    sin `/docs` ni `/openapi.json`, cabeceras de seguridad (`nosniff`,
    `no-referrer`) y CORS restringido a localhost y orígenes Tauri.
  - Token opcional por sesión (`X-LaTeXScanner-Token` /
    `LATEXSCANNER_API_TOKEN`); el shell Tauri genera uno aleatorio y arranca el
    backend en un puerto libre, cerrándolo al salir.
  - Trabajos persistentes en `jobs_dir()` (override `LATEXSCANNER_JOBS_DIR`):
    `job.json` atómico, entrada copiada, salida `main.tex`/`main.pdf`/`assets`,
    checkpoints `pages.jsonl` + `state.json` y caché de previews.
  - Estados `queued|running|cancelled|interrupted|completed|failed`; al
    reiniciar, los trabajos en curso pasan a `interrupted` reanudable.
  - Progreso por página y cancelación cooperativa mediante `RunContext`
    (`progress.py`); reanudación con reutilización de páginas en motores
    `digital` y `ocr` (Docling reporta progreso/cancelación y reinicia la
    extracción si se reanuda).
  - Endpoints: `/api/health`, `/api/capabilities`, `/api/jobs`,
    `/api/jobs/from-path`, `cancel`/`resume`, descargas `tex`/`pdf`/`project.zip`
    y previews `original`/`compiled` renderizadas con pypdfium2.
  - La verificación con Tectonic se fuerza siempre offline (`offline=True`);
    si falla, se conserva `.tex` + checkpoint y se exponen `latex_errors`,
    `warnings` y `fixes`.
- Frontend React + TypeScript (`apps/desktop`):
  - UI en español, arrastrar y soltar (HTML5), selector de modo/motor/DPI y
    verificación, historial de trabajos, progreso por página, cancelar y
    reanudar.
  - Revisión lado a lado página original vs PDF compilado, pestaña de código
    LaTeX con copiar/descargar, descarga de `.tex`, `.pdf` y proyecto `.zip`.
- Shell Tauri 2 (`apps/desktop/src-tauri`):
  - Arranque automático del backend (entorno del proyecto, `uv` o binario
    `latexscanner-backend`), CSP estricta limitada a `self`/loopback/IPC,
    iconos propios y permisos mínimos (`core:default`).
  - `npm run typecheck`, `npm run build` y `cargo check --locked` en CI.
- Tests: API (subida, estados, checkpoints, cancelar/reanudar, reinicio,
  token/CORS, from-path, descargas/previews y verificación offline real),
  progreso/cancelación/reanudación digital y rechazo de bindings no loopback.

### M5 — IA local selectiva

- Router por confianza: VLM solo en bloques dudosos.
- Granite-Docling 258M (GGUF int8) para CPU; PaddleOCR-VL/dots.ocr para GPU.
- Benchmark reproducible (CER, TEDS, % compila, s/página):
  - [x] Fixtures sintéticos versionados en `benchmarks/fixtures/` (CC0-1.0, español
    e inglés; digital, escaneado, tabla, fórmula y mixto), con ground truth,
    manifiesto SHA-256 y generador determinista.
  - [x] Métricas versionadas en `latexscanner.benchmark`: `cer_v1`,
    `teds_struct_v1`, `compile_offline_v1` y `spp_v1`.
  - [ ] Comando `latexscanner benchmark`, reporte JSON y tabla por tier.

### M6 — Distribución

- [x] Instaladores NSIS (Windows) y AppImage/deb (Linux) con el motor incluido,
  construidos y probados en CI.
- [ ] Firma de los instaladores.
- Documentación de usuario y demo con documentos de muestra.
