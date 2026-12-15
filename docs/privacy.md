# Privacidad

LaTeXScanner nace para documentos delicados de empresas. La privacidad no es
una opción: es el comportamiento por defecto y la única configuración soportada
en esta etapa.

## Garantías

1. **Sin red en tiempo de ejecución.** El pipeline de conversión no realiza
   peticiones HTTP, ni de telemetría, ni de licencias, ni de modelos. Las
   únicas operaciones que usan la red son explícitas del usuario:
   `latexscanner models download ...`, `latexscanner cache warm` y la primera
   verificación con Tectonic si algún paquete TeX no está en la caché local
   (evitable con `--offline` o `LATEXSCANNER_OFFLINE=1` tras `cache warm`).
   La aplicación de escritorio siempre verifica en modo offline.
2. **Sin servicios cloud.** No se usa ninguna API externa (OpenAI, Google,
   Azure, etc.).
3. **Modelos locales y explícitos.** Cualquier modelo se descarga solo cuando
   el usuario lo pide. La descarga de Docling se hace con el descargador
   oficial de Docling y al terminar se escribe un manifiesto SHA-256 por
   archivo (`models verify`); las descargas de archivos sueltos usan `.part`
   reanudable y verifican el SHA-256 antes de aceptar el archivo.
4. **Importación offline.** Los modelos se pueden copiar desde un USB o un
   servidor interno sin conexión a Internet (`latexscanner models import
   modelos.zip`).
5. **Logs sin contenido.** Los mensajes de error no incluyen texto del
   documento, solo identificadores de bloque y códigos. Los motores silencian
   los logs ruidosos de RapidOCR y Docling.
6. **Temporales limpios.** Los renders intermedios se escriben en una carpeta
   temporal propia y se eliminan al terminar (configurable).
7. **Sin phoning home.** No hay actualizaciones automáticas ni chequeos de
   versión en background.

## Superficie de red (inventario)

| Componente | Red en runtime | Notas |
|---|---|---|
| Extracción digital (pdfplumber) | No | local |
| Render (pypdfium2 / Pillow) | No | local |
| OCR RapidOCR | No | modelos ONNX incluidos en el wheel; sin descargas |
| Docling (CPU) | No | `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` y `enable_remote_services=False` forzados; usa solo `<models_dir>/docling` |
| `latexscanner models download docling` | Sí (explícito) | Usa Hugging Face a través de Docling; después escribe `manifest.json` con SHA-256 y `models verify` comprueba la integridad |
| `latexscanner models download formula` | Sí (explícito) | Descarga `weights.pth` e `image_resizer.pth` de GitHub Releases (pix2tex); verifica SHA-256 y escribe manifiesto |
| Reconocimiento de fórmulas (pix2tex) | No | Carga únicamente `<models_dir>/formula`; `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` y `no_cuda=True` |
| Tectonic (`verify`, `--verify`) | Solo si falta un paquete en caché | Tectonic descarga paquetes TeX la primera vez; `--offline` / `LATEXSCANNER_OFFLINE=1` pasa `--only-cached` y no toca la red |
| `latexscanner cache warm` | Sí (explícito) | Precalienta la caché TeX propia (`TECTONIC_CACHE_DIR=<cache_dir>/tectonic`) para uso air-gapped; después `cache status` informa del contenido |
| Diagnósticos de compilación | No | La CLI y la API muestran error, archivo y línea estructurados; no vuelcan el contenido del documento ni la salida cruda del motor |
| Backend de escritorio (FastAPI) | No | Escucha solo en loopback, CORS limitado a localhost/Tauri, token por sesión opcional; nunca sale a Internet |
| Shell Tauri 2 / frontend React | No | Sin updater automático, sin CDN ni fuentes/recursos remotos; CSP limitada a `self`, `blob:`, loopback e IPC; la verificación Tectonic se fuerza offline |

## Checklist air-gapped

- [ ] Instalar el paquete con dependencias ya presentes (wheelhouse o instalador).
- [ ] Pre-descargar los modelos en una máquina con red
      (`latexscanner models download docling`) y copiar la carpeta
      `%LOCALAPPDATA%\latexscanner\models` (Windows) o
      `~/.local/share/latexscanner/models` (Linux) al equipo aislado, o
      empaquetarla en un ZIP e importarla con `latexscanner models import`.
- [ ] Comprobar la integridad con `latexscanner models verify`.
- [ ] Pre-poblar la caché de paquetes TeX con red (`latexscanner cache warm` o
      `tectonic -X compile` de una plantilla) y copiar
      `%LOCALAPPDATA%\latexscanner\cache\tectonic` (Windows) o
      `~/.local/share/latexscanner/cache/tectonic` (Linux), o fijar
      `LATEXSCANNER_TEX_CACHE` a una ruta compartida.
- [ ] Verificar con `--offline` (o `LATEXSCANNER_OFFLINE=1`) para comprobar que
      no se requiere red.
- [ ] Verificar con `latexscanner doctor` que no falta nada (M5).
- [ ] Ejecutar sin red y comprobar que la conversión funciona (incluida una
      prueba con `HF_HUB_OFFLINE=1`, que Docling ya fuerza).

## Datos que se guardan en disco

| Ruta | Contenido | Se puede borrar |
|---|---|---|
| `<salida>/main.tex` | Resultado de la conversión | Sí |
| `<salida>/assets/` | Figuras recortadas (y leyendas/imágenes asociadas) | Sí |
| `%LOCALAPPDATA%\latexscanner\cache` | Renders temporales, caché TeX (`cache/tectonic`) y manifiesto de calentamiento | Sí |
| `%LOCALAPPDATA%\latexscanner\models` | Modelos descargados e importados (`manifest.json` incluido) | Sí (se re-descargan) |
| `%LOCALAPPDATA%\latexscanner\jobs` | Trabajos de escritorio: entrada copiada, salida, checkpoints, previews y `job.json` (override `LATEXSCANNER_JOBS_DIR`) | Sí; borrar un directorio de trabajo elimina su historial |

No se crea ningún archivo fuera de la carpeta de salida y las rutas de datos de
la aplicación.
