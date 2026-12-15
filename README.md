# LaTeXScanner

**Convierte documentos (PDF, PNG, JPG, TIFF) en código LaTeX compilable, 100 % en local.**

LaTeXScanner está pensado para documentos delicados: no envía nada a la nube, no
usa APIs externas y está diseñado para funcionar en un portátil sin GPU.

> **Estado: M0 (alpha).** Actualmente convierte **PDFs digitales** (con capa de
> texto) en `.tex`: títulos, secciones, párrafos, listas y escape correcto de
> caracteres especiales. OCR, tablas, figuras y fórmulas llegan en M1/M2.
> Consulta el [roadmap](docs/roadmap.md).

## ¿Por qué otro conversor?

Las herramientas existentes (Docling, MinerU, Marker…) producen Markdown o
JSON. LaTeXScanner añade la pieza que falta: un **modelo intermedio propio**
(IR) y un **emisor LaTeX** con verificación por compilación. Eso permite:

- salida semántica y limpia, o fiel al layout original;
- motores intercambiables (Docling, OCR, VLM local) sin tocar la salida;
- validar que el `.tex` generado realmente compila.

## Privacidad

- Sin red en tiempo de ejecución.
- Sin telemetría.
- Modelos descargados de forma explícita, con hash y posibilidad de importarlos
  desde un USB.
- Ver [docs/privacy.md](docs/privacy.md).

## Instalación (desarrollo)

Requiere [uv](https://docs.astral.sh/uv/) y Python 3.12 (uv lo instala solo).

```bash
git clone git@github.com:Juakamayo/latexscanner.git
cd latexscanner
uv sync
```

## Uso

```bash
# Convertir un PDF digital a un proyecto LaTeX
uv run latexscanner convert documento.pdf -o salida/

# Inspeccionar qué estructura se detecta
uv run latexscanner info documento.pdf

# Modo de salida (M0: hybrid == semantic)
uv run latexscanner convert documento.pdf -o salida/ --mode semantic
```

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
Entrada → Ingesta → IR (JSON) → Emisor LaTeX → main.tex → verificación
```

Detalle completo en [docs/architecture.md](docs/architecture.md).

## Desarrollo

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

## Licencia

[Apache-2.0](LICENSE). Ver también [NOTICE](NOTICE).

---

## English summary

**LaTeXScanner** is an offline, privacy-first tool that turns documents into
compilable LaTeX. Current status: M0 (digital PDFs → `.tex`). No network
access at runtime; OCR and local vision models are opt-in downloads.
See [docs/architecture.md](docs/architecture.md) for details.
