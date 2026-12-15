# Roadmap

Cada hito tiene un criterio de aceptación verificable.

| Hito | Entregable | Criterio de aceptación | Estado |
|---|---|---|---|
| **M0** | Scaffold, CLI, IR, PDF digital → `.tex`, tests, CI | `latexscanner convert x.pdf` genera un `.tex` que compila, en Windows y Linux | ✅ |
| **M1** | Docling CPU + clasificador + model manager | PDFs escaneados producen IR con bboxes y tipos de bloque | ✅ |
| **M2** | Emisor híbrido: secciones, listas, tablas, figuras, fórmulas | ≥80 % de los fixtures compila; CER < 2 % en PDFs digitales | ✅ |
| **M3** | Verificación con Tectonic + autofix + caché offline | Errores de compilación < 10 % tras autofix | ⏳ |
| **M4** | App Tauri + API + drag & drop + revisión lado a lado | Flujo completo sin terminal | ⏳ |
| **M5** | Tiers + fallback VLM + benchmark | Métricas publicadas por tier | ⏳ |
| **M6** | Instaladores MSI/AppImage + docs + demo | Instalación limpia sin Python | ⏳ |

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

### M3 — Verificación

- Compilar con Tectonic y parsear errores.
- Autofix: paquetes faltantes, escapes, entornos sin cerrar.
- Caché de paquetes TeX pre-poblada para uso air-gapped.

### M4 — Escritorio

- Backend FastAPI + shell Tauri 2 + React.
- Drag & drop, progreso por página, cancelar/reanudar.
- Vista lado a lado: página original vs PDF compilado.

### M5 — IA local selectiva

- Router por confianza: VLM solo en bloques dudosos.
- Granite-Docling 258M (GGUF int8) para CPU; PaddleOCR-VL/dots.ocr para GPU.
- Benchmark reproducible (CER, TEDS, % compila, s/página).

### M6 — Distribución

- Instaladores MSI (Windows) y AppImage/deb (Linux).
- Documentación de usuario y demo con documentos de muestra.
