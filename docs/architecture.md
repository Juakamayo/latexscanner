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
[1] Preproceso                   render configurable (--dpi), normalización RGB      (M1 parcial)
        │
[2] Layout analysis              Docling: regiones + bboxes + orden de lectura       (M1 ✅)
        │
[3] Router por motor             digital → pdfplumber | escaneado/imagen → Docling u OCR (M1 ✅)
        │
[4] Document IR                  bloques, estilos, confianza, bboxes                 (M1 ✅)
        │
[5] Emisor LaTeX                 IR → main.tex + assets/                             (M0 parcial)
        │
[6] Verificación                 compilar con Tectonic + autofix                     (M3)
        │
[7] Revisión                     UI local lado a lado                                (M4)
```

## Capas del código

| Capa | Módulo | Responsabilidad |
|---|---|---|
| Ingesta | `ingest/` | Clasificar formato, extraer texto digital (pdfplumber), punto de entrada `extract()` |
| Preproceso | `preprocess/` | Renderizar PDFs (pypdfium2), cargar imágenes, DPI |
| Motores | `engines/` | Router (`auto`/`digital`/`ocr`/`docling`), Docling CPU, RapidOCR, extractor digital |
| IR | `ir/` | Modelo canónico Pydantic + orden de lectura |
| LaTeX | `latex/` | Escape, preámbulo, emisor, plantillas |
| Verificación | `verify/` | Compilar y reparar errores (M3) |
| Modelos | `models/` | Catálogo, descarga verificada, manifiesto SHA-256, modo offline |
| API | `api/` | FastAPI para el shell de escritorio (M4) |
| CLI | `cli.py` | Interfaz de terminal (`convert`, `info`, `version`, `models …`) |

## Motores

| Motor | Cuándo se elige en `auto` | Modelos | Salida |
|---|---|---|---|
| `digital` | PDF con capa de texto en ≥80 % de páginas y ≥80 caracteres de media | Ninguno | Texto exacto, fuentes y tamaños reales |
| `docling` | PDF escaneado/mixto o imagen, si Docling está instalado y hay modelos locales | `<models_dir>/docling` (~730 MB) | Layout, títulos, secciones, listas, tablas (markdown + HTML) y figuras recortadas |
| `ocr` | PDF escaneado/mixto o imagen, si Docling no está disponible y RapidOCR sí | Incluidos en el wheel de RapidOCR | Líneas OCR agrupadas en párrafos; título/secciones/listas por heurística de tamaño y marcadores |

Notas de implementación:

- `--engine digital|ocr|docling` fuerza un motor concreto; `--dpi` controla el
  render de PDFs para los motores que trabajan sobre imagen (200 por defecto).
- Docling devuelve bboxes con origen abajo-izquierda; el motor las convierte a
  puntos PDF con origen arriba-izquierda antes de crear el IR.
- Las figuras de Docling se pueden recortar a `<salida>/assets/` pasando
  `assets_dir` al motor (M2 las inserta en el `.tex`). Las tablas y figuras se
  omiten por ahora en la salida LaTeX con un aviso.
- Cada bloque lleva `source` (`digital` u `ocr`) y `confidence` para que M5
  pueda enrutar solo los bloques dudosos a un VLM.
- El motor Docling nunca descarga modelos: fija `HF_HUB_OFFLINE=1` y
  `TRANSFORMERS_OFFLINE=1`, apunta `artifacts_path` a `<models_dir>/docling` y
  desactiva servicios remotos y enriquecimientos que no se usan.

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

## Limitaciones conocidas (M1)

- Tablas y figuras se detectan y quedan en el IR, pero el emisor aún las omite
  con un aviso (M2).
- Sin fórmulas ni modo `faithful` (M2).
- El OCR ligero no detecta columnas múltiples: agrupa líneas por geometría en
  orden arriba→abajo. Para layouts complejos se recomienda Docling.
- La heurística de títulos/secciones del OCR se basa en la altura relativa de
  las líneas; puede fallar en diseños muy decorativos.
