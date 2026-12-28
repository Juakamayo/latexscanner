# LaTeXScanner

**Convierte documentos (PDF, PNG, JPG, TIFF) en código LaTeX compilable, 100 % en local.**

LaTeXScanner está pensado para documentos delicados: no envía nada a la nube, no
usa APIs externas y está diseñado para funcionar en un portátil sin GPU.

> **Estado: M4 (alpha).** Convierte **PDFs digitales** (con capa de texto),
> **PDFs escaneados** e **imágenes** (PNG, JPG, TIFF, BMP, WebP) en `.tex`:
> títulos, secciones, párrafos, listas, **tablas** (`booktabs`/`tabularx`),
> **figuras** recortadas (`\includegraphics`), **leyendas** y **fórmulas**
> (en PDF digitales, también dentro del texto; en escaneados, con pix2tex
> opcional). Tres modos de salida
> (`hybrid`, `semantic`, `faithful`), orden de lectura para columnas múltiples,
> **verificación con Tectonic + autofix + caché TeX offline** y una
> **aplicación de escritorio** (Tauri 2 + React + backend FastAPI local) con
> arrastrar y soltar, progreso por página, cancelar/reanudar y revisión lado a
> lado original vs PDF compilado. Consulta el [roadmap](docs/roadmap.md).

## Escaneos

De una página escaneada o fotografiada, LaTeXScanner recupera la forma del
documento y no solo sus palabras: endereza la página y corrige las sombras,
rehace las tablas con sus líneas, proporciones, celdas combinadas y filas vacías,
y conserva negritas, centrados, reglas, márgenes y pies de página.

**Lo manuscrito no se transcribe.** Nombres, números, firmas y timbres se recortan
del original y se colocan en su sitio; la lectura automática queda solo como
comentario en el `.tex` y la conversión avisa para que la revises. Un nombre o un
número mal leído sería peor que su imagen.

## Revisar y editar

La pestaña **Código LaTeX** es un editor que compila en tu equipo, sin red
(`Ctrl`+`Intro`), con el PDF al lado. Colorea lo que conviene mirar:

- **rojo:** probable error; se leyó con poca seguridad o la palabra no existe;
- **ámbar:** nombres, cifras y lecturas con alguna duda;
- **azul:** texto manuscrito que se conservó como imagen.

Al situarte en una duda ves el recorte del original y, si la hay, una sugerencia.
Nada se corrige solo. Los colores ayudan a encontrar errores, pero **no los
detectan todos**: una palabra equivocada que también existe, o una cifra leída
con seguridad, no se marcan.

Los cambios se guardan solos y siempre puedes volver al código original. Sin red
solo se pueden usar los paquetes incluidos: los habituales, como `xcolor`,
`enumitem`, `tikz`, `siunitx` o `tcolorbox`.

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

## Instalar la aplicación

Descarga el instalador desde
[Releases](https://github.com/Juakamayo/latexscanner/releases). Incluye todo lo
necesario: no hace falta Python, LaTeX ni conexión a internet para convertir.

- **Windows 10/11:** `LaTeXScanner_*_x64-setup.exe`. No está firmado, así que
  SmartScreen avisará: *Más información → Ejecutar de todas formas*.
- **Linux (cualquiera):** `LaTeXScanner_*_amd64.AppImage`. Dale permiso con
  `chmod +x` y ábrelo.
- **Debian/Ubuntu 22.04 o posterior:** `sudo apt install ./LaTeXScanner_*_amd64.deb`.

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

# Backend local de la app de escritorio (FastAPI + uvicorn)
uv sync --extra desktop
```

Para la aplicación de escritorio también necesitas Node.js 20+ y Rust estable
(para compilar el shell Tauri 2). En Linux, instala las dependencias del
webview según la documentación de Tauri (`libwebkit2gtk-4.1-dev`,
`libgtk-3-dev`, `libsoup-3.0-dev`, `librsvg2-dev`, `patchelf`).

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

# API local (solo 127.0.0.1) para la app de escritorio o desarrollo web
uv run latexscanner serve --port 8765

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

## Aplicación de escritorio

La app combina un **shell Tauri 2** con una interfaz **React** en español y un
**backend FastAPI** que solo escucha en loopback (`127.0.0.1`). Tauri arranca
el backend automáticamente con un puerto libre y un token aleatorio por sesión
(`X-LaTeXScanner-Token`), y lo detiene al cerrar la ventana. La verificación
con Tectonic siempre se ejecuta en modo offline (`offline=True`).

```bash
# 1) Dependencias Python (incluye backend de escritorio)
uv sync --extra cpu --extra formula --extra desktop

# 2) Una sola vez con red: caché TeX offline y, si quieres, modelos locales
uv run latexscanner cache warm
uv run latexscanner models download docling   # opcional (permite --extra cpu)

# 3) Dependencias y shell de escritorio
npm --prefix apps/desktop install
npm --prefix apps/desktop run tauri dev
```

Flujo sin terminal: arrastra un PDF o imagen, elige modo, motor, DPI y
verificación, y pulsa **Convertir a LaTeX**. La vista muestra el progreso por
página, permite **Cancelar** y **Reanudar** (los checkpoints se guardan por
página en el directorio local de trabajos), y presenta **Revisión lado a lado**
(original vs. PDF compilado), avisos, correcciones automáticas, errores de
LaTeX con línea, el código `.tex` con copiar/descargar y el proyecto `.zip`.
**Eliminar** borra del equipo la copia del documento y todos sus resultados.

- API local: `GET /api/health`, `GET /api/capabilities`, `GET/POST /api/jobs`,
  `POST /api/jobs/from-path`, `POST /api/jobs/{id}/cancel|resume`,
  `DELETE /api/jobs/{id}`,
  `GET /api/jobs/{id}/tex|pdf|project.zip`,
  `GET /api/jobs/{id}/preview/{original|compiled}/{page}`. Sin docs públicas
  (`/docs` deshabilitado) y CORS limitado a orígenes localhost/Tauri.
- El frontend también funciona en navegador para desarrollo:
  `uv run latexscanner serve` + `npm --prefix apps/desktop run dev`
  (`http://127.0.0.1:5173`). Opcionalmente define `LATEXSCANNER_API_TOKEN` y
  `VITE_API_TOKEN`.
- Datos locales: `%LOCALAPPDATA%\latexscanner\jobs` (Windows) o
  `~/.local/share/latexscanner/jobs` (Linux), override
  `LATEXSCANNER_JOBS_DIR`. Los trabajos interrumpidos al cerrar la app se
  marcan como reanudables.

### Construir un instalador

El instalador incluye el motor, el OCR, Tectonic y la caché TeX: la app
instalada no necesita Python ni red. Se construye en el mismo sistema para el
que se instala (Linux o Windows, x86-64) y requiere Node, Rust y red.

```bash
export UV_PROJECT_ENVIRONMENT="$PWD/apps/desktop/src-tauri/target/backend-env"
uv sync --python 3.12 --no-dev --no-editable --group packaging \
  --extra ocr --extra desktop --reinstall-package latexscanner
uv run --no-sync python packaging/build_backend.py
unset UV_PROJECT_ENVIRONMENT

cd apps/desktop && npm ci
npx tauri build --config src-tauri/tauri.bundle.conf.json --bundles deb,appimage  # Windows: nsis
```

El resultado queda en `apps/desktop/src-tauri/target/release/bundle`.
En Arch y otras distribuciones recientes, define `NO_STRIP=true` para el AppImage.
`python packaging/smoke_test.py <motor>` convierte dos documentos con el motor
empaquetado para comprobarlo. Docling y pix2tex no se incluyen.

## Arquitectura

```
Entrada → Ingesta/clasificación → Motor (digital | Docling | OCR) → IR (JSON)
        → Emisor LaTeX → main.tex → verificación
```

Detalle completo en [docs/architecture.md](docs/architecture.md).

## Desarrollo

```bash
uv sync                      # núcleo + dev (los tests de OCR/Docling se omiten)
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest

# Suite completa con motores (los tests de Docling necesitan models download docling)
uv sync --extra cpu --extra formula --extra desktop
uv run pytest

# Regenerar los fixtures del benchmark (sube FIXTURE_SET_VERSION si cambian)
uv run python benchmarks/fixtures/generate_fixtures.py

# Comprobaciones del escritorio
npm --prefix apps/desktop ci
npm --prefix apps/desktop run typecheck
npm --prefix apps/desktop run build
cargo check --locked --manifest-path apps/desktop/src-tauri/Cargo.toml
```

## Licencia

[Apache-2.0](LICENSE). Ver también [NOTICE](NOTICE).

---

## English summary

**LaTeXScanner** is an offline, privacy-first tool that turns documents into
compilable LaTeX. Current status: M4 (digital PDFs, scanned PDFs and images →
`.tex` with sections, lists, tables, figures, captions and formulas; local OCR
and Docling CPU engines; `hybrid`, `semantic` and `faithful` output modes;
multi-column reading order; Tectonic verification with iterative autofix and a
pre-warmable offline TeX package cache; Tauri 2 + React desktop app with a
loopback-only FastAPI backend, drag & drop, per-page progress, cancel/resume,
and side-by-side original vs compiled PDF review). No network access at runtime;
models (including the optional pix2tex formula model) are downloaded only on
request with a verifiable SHA-256 manifest or imported offline from a ZIP, and
`--offline`/`cache warm` cover air-gapped TeX verification. Desktop verification
is always forced offline. See [docs/architecture.md](docs/architecture.md) for
details.
