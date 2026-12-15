# LaTeXScanner

**Convierte documentos (PDF, PNG, JPG, TIFF) en código LaTeX compilable, 100 % en local.**

LaTeXScanner está pensado para documentos delicados: no envía nada a la nube, no
usa APIs externas y está diseñado para funcionar en un portátil sin GPU.

> **Estado: M3 (alpha).** Convierte **PDFs digitales** (con capa de texto),
> **PDFs escaneados** e **imágenes** (PNG, JPG, TIFF, BMP, WebP) en `.tex`:
> títulos, secciones, párrafos, listas, **tablas** (`booktabs`/`tabularx`),
> **figuras** recortadas (`\includegraphics`), **leyendas** y **fórmulas**
> (`equation`, con OCR local opcional pix2tex). Tres modos de salida
> (`hybrid`, `semantic`, `faithful`), orden de lectura para columnas múltiples
> y **verificación con Tectonic + autofix + caché TeX offline**. Consulta el
> [roadmap](docs/roadmap.md).

## ¿Por qué otro conversor?

Las herramientas existentes (Docling, MinerU, Marker…) producen Markdown o
JSON. LaTeXScanner añade la pieza que falta: un **modelo intermedio propio**
(IR) y un **emisor LaTeX** con verificación por compilación. Eso permite:

- salida semántica y limpia, o fiel al layout original;
- motores intercambiables (Docling, OCR, VLM local) sin tocar la salida;
- validar que el `.tex` generado realmente compila.

## Privacidad

- Sin red en tiempo de ejecución: la conversión nunca descarga nada. La
  verificación con Tectonic usa una caché local propia; `--offline` (o
  `LATEXSCANNER_OFFLINE=1`) impide cualquier descarga de paquetes TeX.
- Sin telemetría.
- Modelos descargados solo de forma explícita (`latexscanner models download`),
  con manifiesto SHA-256 verificable e importación offline desde un ZIP.
- La caché TeX se precalienta explícitamente con `latexscanner cache warm`
  para equipos air-gapped.
- El motor Docling fuerza `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` y usa
  únicamente los modelos locales.
- Ver [docs/privacy.md](docs/privacy.md).

## Instalación (desarrollo)

Requiere [uv](https://docs.astral.sh/uv/) y Python 3.12 (uv lo instala solo).

```bash
git clone git@github.com:Juakamayo/latexscanner.git
cd latexscanner

# Núcleo: PDFs digitales
uv sync

# OCR ligero para escaneados e imágenes (RapidOCR, sin PyTorch, modelos incluidos)
uv sync --extra ocr

# Stack CPU completo: OCR + Docling (layout y tablas)
uv sync --extra cpu

# Reconocimiento opcional de fórmulas (pix2tex / LaTeX-OCR)
uv sync --extra formula
```

Los modelos de Docling (~730 MB) no se descargan al instalar:

```bash
# Una sola vez, con red (única operación que usa la red)
uv run latexscanner models download docling

# Alternativa air-gapped: copiar un ZIP de modelos e importarlo sin conexión
uv run latexscanner models import modelos.zip

# Modelo opcional de fórmulas (~117 MB, requiere --extra formula)
uv run latexscanner models download formula
```

## Uso

```bash
# PDF digital: extracción exacta de la capa de texto
uv run latexscanner convert documento.pdf -o salida/

# PDF escaneado o imagen: el motor automático usa Docling si está instalado
# con sus modelos, o RapidOCR en caso contrario
uv run latexscanner convert escaneado.pdf -o salida/
uv run latexscanner convert foto.png -o salida/

# Forzar motor y resolución de render
uv run latexscanner convert escaneado.pdf -o salida/ --engine docling --dpi 250
uv run latexscanner convert foto.jpg -o salida/ --engine ocr

# Verificar con Tectonic y aplicar autofix (requiere tectonic en PATH)
uv run latexscanner convert documento.pdf -o salida/ --verify

# Verificación completamente offline con la caché TeX precalentada
uv run latexscanner convert documento.pdf -o salida/ --verify --offline

# Reparar y compilar un .tex existente
uv run latexscanner verify salida/main.tex --offline

# Inspeccionar qué estructura se detecta (tipo, confianza, texto)
uv run latexscanner info escaneado.pdf

# Modo de salida: hybrid (defecto), semantic o faithful
uv run latexscanner convert documento.pdf -o salida/ --mode semantic
uv run latexscanner convert documento.pdf -o salida/ --mode faithful

# Gestión de modelos locales
uv run latexscanner models list
uv run latexscanner models verify
uv run latexscanner models remove docling

# Caché TeX para air-gapped: precalentar una vez con red y consultar estado
uv run latexscanner cache warm
uv run latexscanner cache status
```

Motores disponibles con `--engine`:

| Motor | Uso | Requisitos |
|---|---|---|
| `auto` (defecto) | Elige `digital` para PDFs con texto; `docling` u `ocr` para escaneados e imágenes | — |
| `digital` | Solo PDFs con capa de texto | Núcleo |
| `ocr` | PDFs escaneados e imágenes; OCR ligero | `--extra ocr` (o `cpu`) |
| `docling` | PDFs escaneados e imágenes; layout + tablas + OCR | `--extra cpu` + `models download docling` |

Si `docling` está instalado pero faltan los modelos, `auto` recurre a `ocr`.

Salida:

```
salida/
├─ main.tex
├─ assets/          # figuras recortadas (si las hay)
└─ main.pdf         # si se verifica con --verify
```

Verificación y autofix (requiere [Tectonic](https://tectonic-typesetting.github.io/) en `PATH` o en `LATEXSCANNER_TECTONIC`):

- `--verify` / `latexscanner verify` compila y corrige paquetes faltantes,
  entornos sin cerrar o desparejados, escapes problemáticos (`&`, `#`, `_`, `^`)
  y caracteres Unicode no soportados, reintentando hasta 3 rondas
  (`--max-rounds`).
- La caché de paquetes TeX es propia (`%LOCALAPPDATA%\latexscanner\cache\tectonic`
  o `~/.local/share/latexscanner/cache/tectonic`, override
  `LATEXSCANNER_TEX_CACHE`). `latexscanner cache warm` la precalienta con red;
  `--offline` o `LATEXSCANNER_OFFLINE=1` compilan con `--only-cached`.
- Sin verificar, el `.tex` generado también se puede compilar a mano:

```bash
tectonic -X compile salida/main.tex
```

Modos de salida:

| Modo | Comportamiento |
|---|---|
| `hybrid` (defecto) | Estructura semántica + flotantes `figure`/`table` con `\caption` y ecuaciones numeradas |
| `semantic` | Sin flotantes: bloques `center` con leyenda en cursiva y `equation*` |
| `faithful` | Posición absoluta de cada bloque con `textpos` sobre el tamaño de página original (`\TPGrid{1000}{1000}`) |

## Arquitectura

```
Entrada → Ingesta/clasificación → Motor (digital | Docling | OCR) → IR (JSON)
        → Emisor LaTeX → main.tex → verificación
```

Detalle completo en [docs/architecture.md](docs/architecture.md).

## Desarrollo

```bash
uv sync                      # núcleo (los tests de OCR/Docling se omiten)
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest

# Suite completa con motores (los tests de Docling necesitan models download docling)
uv sync --extra cpu
uv run pytest
```

## Licencia

[Apache-2.0](LICENSE). Ver también [NOTICE](NOTICE).

---

## English summary

**LaTeXScanner** is an offline, privacy-first tool that turns documents into
compilable LaTeX. Current status: M3 (digital PDFs, scanned PDFs and images →
`.tex` with sections, lists, tables, figures, captions and formulas; local OCR
and Docling CPU engines; `hybrid`, `semantic` and `faithful` output modes;
multi-column reading order; Tectonic verification with iterative autofix and a
pre-warmable offline TeX package cache). No network access at runtime; models
(including the optional pix2tex formula model) are downloaded only on request
with a verifiable SHA-256 manifest or imported offline from a ZIP, and
`--offline`/`cache warm` cover air-gapped TeX verification. See
[docs/architecture.md](docs/architecture.md) for details.
