# Arquitectura

## Principio rector

Todo el sistema gira alrededor de un **IR (Intermediate Representation)**
propio. Los motores de reconocimiento producen IR; el emisor LaTeX solo lo
consume. Esto permite cambiar de motor sin reescribir la salida, comparar
motores y exportar a otros formatos en el futuro.

```
Entrada (PDF / PNG / JPG / TIFF / BMP / WebP)
        │
[0] Ingesta y clasificación      ¿PDF digital, escaneado o mixto? tipo de documento  (M1 ✅)
        │
[1] Preproceso                   render configurable (--dpi), normalización RGB, recortes (M2 ✅)
        │
[2] Layout analysis              orden XY-cut (columnas), Docling: regiones + bboxes (M2 ✅)
        │
[3] Router por motor             digital → pdfplumber | escaneado/imagen → Docling u OCR (M1 ✅)
        │
[4] Document IR                  bloques, estilos, confianza, bboxes, tablas/figuras/fórmulas (M2 ✅)
        │
[5] Emisor LaTeX                 IR → main.tex + assets/ (semantic | hybrid | faithful) (M2 ✅)
        │
[6] Verificación                 compilar con Tectonic + autofix + caché offline       (M3 ✅)
        │
[7] Revisión                     UI local lado a lado                                (M4 ✅)
```

## Capas del código

| Capa | Módulo | Responsabilidad |
|---|---|---|
| Ingesta | `ingest/` | Clasificar formato, extraer texto digital (pdfplumber), punto de entrada `extract()` |
| Preproceso | `preprocess/` | Renderizar PDFs (pypdfium2), cargar imágenes, DPI |
| Motores | `engines/` | Router (`auto`/`digital`/`ocr`/`docling`), Docling CPU, RapidOCR, enriquecimiento de fórmulas local (opcional) |
| IR | `ir/` | Modelo canónico Pydantic + orden de lectura |
| LaTeX | `latex/` | Escape, preámbulo, emisor, plantillas |
| Verificación | `verify/` | Compilación con Tectonic, parseo de errores, autofix, caché TeX offline |
| Modelos | `models/` | Catálogo, descarga verificada, manifiesto SHA-256, modo offline |
| API | `api/` | FastAPI loopback para el escritorio: trabajos persistentes, checkpoints, previews |
| Progreso | `progress.py` | `RunContext` con progreso por página, cancelación cooperativa y `on_page` |
| Escritorio | `apps/desktop/` | React + TypeScript (UI en español) y shell Tauri 2 en `src-tauri/` |
| CLI | `cli.py` | Interfaz de terminal (`convert`, `info`, `verify`, `serve`, `models`, `cache`) |

## Motores

| Motor | Cuándo se elige en `auto` | Modelos | Salida |
|---|---|---|---|
| `digital` | PDF con capa de texto en ≥80 % de páginas y ≥80 caracteres de media | Ninguno | Texto exacto, fuentes y tamaños reales |
| `docling` | PDF escaneado/mixto o imagen, si Docling está instalado y hay modelos locales | `<models_dir>/docling` (~730 MB) | Layout, títulos, secciones, listas, tablas (markdown + HTML) y figuras recortadas |
| `ocr` | PDF escaneado/mixto o imagen, si Docling no está disponible y RapidOCR sí | Incluidos en el wheel de RapidOCR | Página enderezada; tablas con sus líneas, negritas, alineación, firmas, timbres y manuscritos como imagen; párrafos, títulos y listas |

Notas de implementación:

- `--engine digital|ocr|docling` fuerza un motor concreto; `--dpi` controla el
  render de PDFs para los motores que trabajan sobre imagen (200 por defecto).
- Docling devuelve bboxes con origen abajo-izquierda; el motor las convierte a
  puntos PDF con origen arriba-izquierda antes de crear el IR.
- Las figuras se guardan en `<salida>/assets/` (Docling las exporta al pasar
  `assets_dir`; para PDFs digitales el emisor recorta la región con
  pypdfium2). Las tablas se emiten como `tabularx` + `booktabs` a partir de
  `data["rows"]`, con HTML/markdown como alternativa.
- Las fórmulas usan `data["latex"]`; si no existe y el extra `formula` con los
  pesos locales está instalado, `engines/formula.py` reconoce el recorte con
  pix2tex/LaTeX-OCR y marca el bloque con `source=formula_model`. Si no, se
  emite el texto como `\text{...}` seguro.
- Modos de salida: `hybrid` (flotantes + numeración), `semantic` (sin
  flotantes) y `faithful` (posición absoluta con `textpos`, páginas originales).
- Orden de lectura: `ir/reading_order.py` aplica un XY-cut simple (columnas por
  canaleta vertical y bloques anchos por banda horizontal) a líneas y bloques.
- En los escaneos, `engines/page_layout.py` analiza la imagen (luz, inclinación,
  líneas, trazos) y `engines/scan_blocks.py` la convierte en bloques. Lo
  manuscrito nunca se presenta como texto leído: se recorta de la página y la
  lectura del OCR queda solo como comentario en el `.tex`, porque un nombre o un
  número mal leído es peor que su imagen. `latex/forms.py` escribe tablas,
  firmas, márgenes y pies de página.
- `review.py` decide qué palabras de un escaneo conviene revisar. La confianza del
  OCR no basta (escribe «garantia» con seguridad 1,00), así que se combina con un
  vocabulario local con frecuencias. Las dudas viajan dentro del texto como
  caracteres de uso privado hasta que el `.tex` está completo; entonces se quitan
  y quedan sus posiciones, que el editor mantiene al cambiar el texto.
- Cada bloque lleva `source` (`digital` u `ocr`) y `confidence` para que M5
  pueda enrutar solo los bloques dudosos a un VLM.
- El motor Docling nunca descarga modelos: fija `HF_HUB_OFFLINE=1` y
  `TRANSFORMERS_OFFLINE=1`, apunta `artifacts_path` a `<models_dir>/docling` y
  desactiva servicios remotos y enriquecimientos que no se usan.

## Verificación y autofix (M3)

- `compile_tex()` ejecuta Tectonic en un subproceso con `TECTONIC_CACHE_DIR`
  apuntando a `<cache_dir>/tectonic` (override `LATEXSCANNER_TEX_CACHE`), por
  lo que la caché es independiente de la del sistema y se puede copiar o
  precalentar. Con `offline=True` pasa `--only-cached` y no usa la red.
- Los errores se normalizan a `CompileError` (archivo, línea, tipo, mensaje) y
  se muestran sin volcar el texto completo del documento.
- Autofix en dos fases: arreglos deterministas antes de compilar (paquetes
  según comandos/entornos, balanceo de entornos) y arreglos guiados por el
  diagnóstico de Tectonic (escapes en la línea afectada, Unicode no soportado,
  entornos desconocidos, paquetes implicados por comandos no definidos).
- Límite de rondas configurable (`--max-rounds`); si no compila, se conservan
  los diagnósticos estructurados y el `.tex` con los arreglos aplicados.
- `latexscanner cache warm` compila plantillas de calentamiento (todos los
  paquetes del emisor + artículo plano con Computer Modern) para preparar un
  equipo con red antes de pasar a uno aislado; `cache status` informa del
  tamaño y de Tectonic disponible.

## Modelo de datos (IR)

`ir/schema.py` define:

- `Document`: página + metadatos + tipo + motor que lo produjo.
- `Page`: índice, tamaño, bloques, rotación.
- `Block`: tipo semántico (`title`, `section`, `paragraph`, `list_item`,
  `table`, `figure`, `formula`, `caption`, `header`, `footer`, `page_number`),
  texto, `BBox`, `TextStyle`, nivel de sección, confianza, motor de origen y
  `data` para cargas específicas del motor (p. ej. HTML de tabla o nombre de
  imagen).
- `BBox`: coordenadas en puntos PDF, origen arriba-izquierda.

La confianza por bloque es clave: permite enrutar solo los bloques dudosos a
modelos caros (VLM) y mantener el resto rápido.

## Gestor de modelos

- `models/catalog.py`: catálogo con id, licencia, tier y tamaño aproximado.
- `models/manager.py`: estado, descarga explícita (Docling vía su descargador
  oficial de Hugging Face; el resto mediante `download_file` con reanudación
  por `Range` y `.part` + verificación SHA-256), manifiesto de integridad
  (`manifest.json` con SHA-256 por archivo), verificación e importación offline
  de ZIP con protección contra *path traversal*.
- Directorio: `%LOCALAPPDATA%\latexscanner\models` (Windows) o
  `~/.local/share/latexscanner/models` (Linux); se puede cambiar con
  `LATEXSCANNER_MODELS_DIR`.

## Tiers de hardware

| Tier | Hardware | Qué corre | Velocidad esperada |
|---|---|---|---|
| T0 | CPU 4 GB | PDF digital + Docling estándar + OCR ligero | 3-6 s/página |
| T1 | CPU 8 GB | T0 + Granite-Docling 258M para páginas difíciles + fórmulas | 8-15 s/página |
| T2 | GPU 6 GB+ | PaddleOCR-VL / dots.ocr | <1.5 s/página |

La detección es automática, con override manual en la configuración.

## Decisiones y sus motivos

- **pdfplumber** en lugar de PyMuPDF: PyMuPDF es AGPL; pdfplumber/pdfminer.six
  son MIT y suficientes para texto + coordenadas + fuentes.
- **Docling** como motor por defecto: licencia MIT (amigable para empresas).
  MinerU (AGPL) queda como plugin opcional.
- **RapidOCR** como motor OCR ligero: ONNX Runtime (sin PyTorch), modelos
  incluidos en el wheel (funciona offline nada más instalar el extra `ocr`) y
  buena precisión con español, acentos y `€`.
- **pypdfium2** para renderizar PDFs: licencia permisiva (Apache-2.0/BSD),
  rápido y sin dependencias de sistema.
- **Tectonic** como verificador: binario autocontenido, sin instalar TeX Live.
- **Tauri + FastAPI**: mismo backend sirve al escritorio (Windows) y al
  navegador (Linux/CI), sin duplicar lógica.

## Aplicación de escritorio (M4)

```
React + Vite (apps/desktop)  ⇄  Tauri 2 shell (src-tauri)  ⇄  FastAPI loopback
                                                               (127.0.0.1, token)
                                                                     │
                                       ingest → engines → IR → emitter → Tectonic offline
```

- **Aislamiento local:** el backend solo puede arrancar en loopback
  (`run_server` rechaza cualquier otro host); CORS admite únicamente orígenes
  `localhost`/`127.0.0.1`/Tauri y las rutas `/api/*` exigen el token de sesión
  cuando está configurado. El shell Tauri lanza el backend con un puerto libre
  y un token UUID por ejecución, y lo mata al cerrar la ventana.
- **Trabajos y checkpoints (`api/jobs.py`):** cada trabajo vive en
  `<jobs_dir>/<id>/` con `input/`, `output/`, `checkpoint/` y `previews/`.
  `job.json` se escribe de forma atómica. El worker ejecuta un hilo por
  trabajo; `RunContext` reporta `(stage, current, total, message)` y guarda
  cada página extraída en `checkpoint/pages.jsonl` + `state.json`. Cancelar
  marca el evento cooperativo y conserva el checkpoint; reanudar reutiliza las
  páginas ya extraídas en los motores `digital` y `ocr`. Los trabajos que
  quedaron `queued`/`running` al cerrarse la aplicación se recargan como
  `interrupted` con `can_resume=true`.
- **Verificación offline:** la API siempre llama a `verify_tex(..., offline=True)`,
  de modo que usa `--only-cached` y la caché TeX local precalentada. La caché
  guarda un manifiesto `.warm-manifest.json` con la versión de plantillas de
  calentamiento (`cache warm`) para detectar cachés desactualizadas.
- **Previews:** `/api/jobs/{id}/preview/original/{page}` renderiza la página
  del PDF original (o la imagen) y `/preview/compiled/{page}` renderiza el PDF
  compilado; se cachean como PNG en el directorio del trabajo.
- **Frontend:** `apps/desktop` usa Vite + React 19 sin recursos externos
  (sin CDN ni fuentes remotas), con polling local del trabajo seleccionado.
  Tauri se configura con `dragDropEnabled: false` para habilitar el drag & drop
  HTML5 y una CSP que solo permite `self`, `blob:`, loopback e IPC.
- **Empaquetado:** en desarrollo el shell busca `.venv`/`uv` y la raíz del
  proyecto; en releases futuras (M6) puede usar un sidecar
  `latexscanner-backend` junto al ejecutable o `LATEXSCANNER_BACKEND_BIN`.

## Limitaciones conocidas (M2)

- La detección de fórmulas del PDF digital es heurística; las ecuaciones en
  línea (dentro de un párrafo) no se separan. El reconocimiento con pix2tex
  depende de que el usuario instale `--extra formula` y descargue el bundle.
- La heurística de títulos/secciones del OCR se basa en la altura relativa de
  las líneas; puede fallar en diseños muy decorativos.
- El modo `faithful` reproduce posiciones y saltos de página, pero no fuentes
  ni colores exactos, y no soporta tablas o figuras que se salgan de la página.
- El autofix cubre errores estructurales/paquetes/escapes habituales; comandos
  desconocidos inventados por un OCR de fórmulas siguen requiriendo revisión
  manual (se informa del error estructurado).
