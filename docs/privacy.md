# Privacidad

LaTeXScanner nace para documentos delicados de empresas. La privacidad no es
una opción: es el comportamiento por defecto y la única configuración soportada
en esta etapa.

## Garantías

1. **Sin red en tiempo de ejecución.** El pipeline de conversión no realiza
   peticiones HTTP, ni de telemetría, ni de licencias, ni de modelos.
2. **Sin servicios cloud.** No se usa ninguna API externa (OpenAI, Google,
   Azure, etc.).
3. **Modelos locales y explícitos.** Cualquier modelo se descarga solo cuando
   el usuario lo pide, se verifica por hash SHA-256 y queda en disco local.
4. **Importación offline.** Los modelos se pueden copiar desde un USB o un
   servidor interno sin conexión a Internet.
5. **Logs sin contenido.** Los mensajes de error no incluyen texto del
   documento, solo identificadores de bloque y códigos.
6. **Temporales limpios.** Los renders intermedios se escriben en una carpeta
   temporal propia y se eliminan al terminar (configurable).
7. **Sin phoning home.** No hay actualizaciones automáticas ni chequeos de
   versión en background.

## Superficie de red (inventario)

| Componente | Red en runtime | Notas |
|---|---|---|
| Extracción digital (M0) | No | pdfplumber/pypdfium2 son locales |
| Docling (M1) | No* | *descarga de modelos solo si el usuario la pide |
| Tectonic (M3) | Sí, la primera vez | descarga paquetes TeX; se puede pre-poblar |
| Tauri (M4) | No | shell local, sin updater automático |

## Checklist air-gapped

- [ ] Instalar el paquete con dependencias ya presentes (wheelhouse o instalador).
- [ ] Pre-descargar los modelos en una máquina con red y copiarlos a
      `%LOCALAPPDATA%\latexscanner\models` (Windows) o
      `~/.local/share/latexscanner/models` (Linux).
- [ ] Pre-poblar la caché de Tectonic (`tectonic -X compile` una vez con red).
- [ ] Verificar con `latexscanner doctor` que no falta nada (M5).
- [ ] Ejecutar con `--offline` (por defecto) y comprobar que no hay tráfico.

## Datos que se guardan en disco

| Ruta | Contenido | Se puede borrar |
|---|---|---|
| `<salida>/main.tex` | Resultado de la conversión | Sí |
| `<salida>/assets/` | Figuras recortadas (M2) | Sí |
| `%LOCALAPPDATA%\latexscanner\cache` | Renders temporales | Sí |
| `%LOCALAPPDATA%\latexscanner\models` | Modelos descargados | Sí (se re-descargan) |

No se crea ningún archivo fuera de la carpeta de salida y las rutas de datos de
la aplicación.
