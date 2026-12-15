# Arquitectura

## Principio rector

Todo el sistema gira alrededor de un **IR (Intermediate Representation)**
propio. Los motores de reconocimiento producen IR; el emisor LaTeX solo lo
consume. Esto permite cambiar de motor sin reescribir la salida, comparar
motores y exportar a otros formatos en el futuro.

```
Entrada (PDF / PNG / JPG / TIFF)
        │
[0] Ingesta y clasificación      ¿PDF digital o escaneado? tipo de documento
        │
[1] Preproceso                   render 300 dpi, deskew, denoise            (M1+)
        │
[2] Layout analysis              regiones + bboxes + orden de lectura       (M1+)
        │
[3] Router por región            texto→OCR | fórmula→modelo math | tabla→tabla | figura→recorte
        │
[4] Document IR                  bloques, estilos, confianza, bboxes        (M0 ✅)
        │
[5] Emisor LaTeX                 IR → main.tex + assets/                    (M0 parcial)
        │
[6] Verificación                 compilar con Tectonic + autofix            (M3)
        │
[7] Revisión                     UI local lado a lado                       (M4)
```

## Capas del código

| Capa | Módulo | Responsabilidad |
|---|---|---|
| Ingesta | `ingest/` | Detectar formato, extraer texto digital, clasificar |
| Preproceso | `preprocess/` | Renderizar, enderezar, limpiar |
| Motores | `engines/` | Docling, Tesseract, pix2tex, VLM local |
| IR | `ir/` | Modelo canónico Pydantic + orden de lectura |
| LaTeX | `latex/` | Escape, preámbulo, emisor, plantillas |
| Verificación | `verify/` | Compilar y reparar errores |
| Modelos | `models/` | Catálogo, descarga verificada, modo offline |
| API | `api/` | FastAPI para el shell de escritorio |
| CLI | `cli.py` | Interfaz de terminal |

## Modelo de datos (IR)

`ir/schema.py` define:

- `Document`: página + metadatos + tipo + origen.
- `Page`: índice, tamaño, bloques, rotación.
- `Block`: tipo semántico (`title`, `section`, `paragraph`, `list_item`,
  `table`, `figure`, `formula`, `caption`, `header`, `footer`, `page_number`),
  texto, `BBox`, `TextStyle`, nivel de sección, confianza y motor de origen.
- `BBox`: coordenadas en puntos PDF, origen arriba-izquierda.

La confianza por bloque es clave: permite enrutar solo los bloques dudosos a
modelos caros (VLM) y mantener el resto rápido.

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
- **Tectonic** como verificador: binario autocontenido, sin instalar TeX Live.
- **Tauri + FastAPI**: mismo backend sirve al escritorio (Windows) y al
  navegador (Linux/CI), sin duplicar lógica.

## Limitaciones conocidas (M0)

- Solo PDFs con capa de texto.
- Sin detección de columnas múltiples: el orden de lectura es
  arriba→abajo, izquierda→derecha.
- Sin figuras, tablas ni fórmulas en la salida.
- El modo `faithful` no está implementado.
