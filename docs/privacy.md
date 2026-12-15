# Privacidad

LaTeXScanner nace para documentos delicados de empresas. La privacidad no es
una opción: es el comportamiento por defecto y la única configuración soportada
en esta etapa.

## Garantías

1. **Sin red en tiempo de ejecución.** El pipeline de conversión no realiza
   peticiones HTTP, ni de telemetría, ni de licencias, ni de modelos. La única
   operación que usa la red es `latexscanner models download`, que el usuario
   ejecuta explícitamente.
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
| Tectonic (M3) | Sí, la primera vez | descarga paquetes TeX; se puede pre-poblar |
| Tauri (M4) | No | shell local, sin updater automático |

## Checklist air-gapped

- [ ] Instalar el paquete con dependencias ya presentes (wheelhouse o instalador).
- [ ] Pre-descargar los modelos en una máquina con red
      (`latexscanner models download docling`) y copiar la carpeta
      `%LOCALAPPDATA%\latexscanner\models` (Windows) o
      `~/.local/share/latexscanner/models` (Linux) al equipo aislado, o
      empaquetarla en un ZIP e importarla con `latexscanner models import`.
- [ ] Comprobar la integridad con `latexscanner models verify`.
- [ ] Pre-poblar la caché de Tectonic (`tectonic -X compile` una vez con red).
- [ ] Verificar con `latexscanner doctor` que no falta nada (M5).
- [ ] Ejecutar sin red y comprobar que la conversión funciona (incluida una
      prueba con `HF_HUB_OFFLINE=1`, que Docling ya fuerza).

## Datos que se guardan en disco

| Ruta | Contenido | Se puede borrar |
|---|---|---|
| `<salida>/main.tex` | Resultado de la conversión | Sí |
| `<salida>/assets/` | Figuras recortadas (y leyendas/imágenes asociadas) | Sí |
| `%LOCALAPPDATA%\latexscanner\cache` | Renders temporales | Sí |
| `%LOCALAPPDATA%\latexscanner\models` | Modelos descargados e importados (`manifest.json` incluido) | Sí (se re-descargan) |

No se crea ningún archivo fuera de la carpeta de salida y las rutas de datos de
la aplicación.
