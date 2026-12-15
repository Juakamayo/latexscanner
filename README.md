# LaTeXScanner

**Convierte documentos (PDF, PNG, JPG, TIFF) en código LaTeX compilable, 100 % en local.**

LaTeXScanner está pensado para documentos delicados: no envía nada a la nube, no
usa APIs externas y está diseñado para funcionar en un portátil sin GPU.

> **Estado: M1 (alpha).** Convierte **PDFs digitales** (con capa de texto),
> **PDFs escaneados** e **imágenes** (PNG, JPG, TIFF, BMP, WebP) en `.tex`:
> títulos, secciones, párrafos, listas y escape correcto de caracteres
> especiales. Los motores de OCR y layout (RapidOCR y Docling CPU) producen el
> IR con bboxes, confianza y tipo de bloque. Tablas, figuras y fórmulas llegan
> en M2. Consulta el [roadmap](docs/roadmap.md).

## ¿Por qué otro conversor?

Las herramientas existentes (Docling, MinerU, Marker…) producen Markdown o
JSON. LaTeXScanner añade la pieza que falta: un **modelo intermedio propio**
(IR) y un **emisor LaTeX** con verificación por compilación. Eso permite:

- salida semántica y limpia, o fiel al layout original;
- motores intercambiables (Docling, OCR, VLM local) sin tocar la salida;
- validar que el `.tex` generado realmente compila.

## Privacidad

- Sin red en tiempo de ejecución: la conversión nunca descarga nada.
- Sin telemetría.
- Modelos descargados solo de forma explícita (`latexscanner models download`),
  con manifiesto SHA-256 verificable e importación offline desde un ZIP.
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
```

Los modelos de Docling (~730 MB) no se descargan al instalar:

```bash
# Una sola vez, con red (única operación que usa la red)
uv run latexscanner models download docling

# Alternativa air-gapped: copiar un ZIP de modelos e importarlo sin conexión
uv run latexscanner models import modelos.zip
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

# Inspeccionar qué estructura se detecta (tipo, confianza, texto)
uv run latexscanner info escaneado.pdf

# Modo de salida (M1: hybrid == semantic)
uv run latexscanner convert documento.pdf -o salida/ --mode semantic

# Gestión de modelos locales
uv run latexscanner models list
uv run latexscanner models verify
uv run latexscanner models remove docling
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
└─ main.tex
```

Compilar el resultado (opcional, requiere [Tectonic](https://tectonic-typesetting.github.io/)):

```bash
tectonic -X compile salida/main.tex
```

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
compilable LaTeX. Current status: M1 (digital PDFs, scanned PDFs and images →
`.tex`, with local OCR and Docling CPU engines and an explicit model manager).
No network access at runtime; models are downloaded only on request with a
verifiable SHA-256 manifest or imported offline from a ZIP. Tables, figures and
formulas arrive in M2. See [docs/architecture.md](docs/architecture.md) for
details.
