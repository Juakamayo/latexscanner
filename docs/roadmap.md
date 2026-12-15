# Roadmap

Cada hito tiene un criterio de aceptación verificable.

| Hito | Entregable | Criterio de aceptación | Estado |
|---|---|---|---|
| **M0** | Scaffold, CLI, IR, PDF digital → `.tex`, tests, CI | `latexscanner convert x.pdf` genera un `.tex` que compila, en Windows y Linux | ✅ |
| **M1** | Docling CPU + clasificador + model manager | PDFs escaneados producen IR con bboxes y tipos de bloque | ⏳ |
| **M2** | Emisor híbrido: secciones, listas, tablas, figuras, fórmulas | ≥80 % de los fixtures compila; CER < 2 % en PDFs digitales | ⏳ |
| **M3** | Verificación con Tectonic + autofix + caché offline | Errores de compilación < 10 % tras autofix | ⏳ |
| **M4** | App Tauri + API + drag & drop + revisión lado a lado | Flujo completo sin terminal | ⏳ |
| **M5** | Tiers + fallback VLM + benchmark | Métricas publicadas por tier | ⏳ |
| **M6** | Instaladores MSI/AppImage + docs + demo | Instalación limpia sin Python | ⏳ |

## Detalle por hito

### M0 — Base (actual)

- Repo, licencia, CI (Windows + Ubuntu).
- IR Pydantic.
- Extractor de PDF digital (pdfplumber).
- Emisor LaTeX (títulos, secciones, párrafos, listas, escape).
- CLI `convert`, `info`, `version`.
- Tests unitarios + fixtures reproducibles.

### M1 — Motores y OCR

- Integración de Docling como motor estándar (CPU).
- Clasificación digital/escaneado y tipo de documento.
- Render de páginas a imagen (pypdfium2) + preproceso básico.
- Gestor de modelos: catálogo, hash, descarga reanudable, importación offline.
- OCR para PDFs escaneados (Tesseract o RapidOCR).

### M2 — Emisor completo

- Tablas (`booktabs`/`tabularx`) y figuras recortadas (`\includegraphics`).
- Fórmulas con modelo local (pix2tex/LaTeX-OCR) sobre recortes.
- Modos `semantic`, `hybrid` y `faithful`.
- Columnas múltiples y orden de lectura por layout.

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
