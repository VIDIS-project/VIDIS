# Extracción clínica

El MVP se inicia con `just web-lotes`. Para ejecutar desde la raíz se necesitan `just`, `uv`, Python 3.13 o superior, Bun (el proyecto declara 1.3.1) y Node.js 24 en el `PATH`. Prepara ambos entornos con `just setup`; las recetas de pruebas y compilación reutilizan las dependencias instaladas.

## Demostración del MVP híbrido

La carga de PDF digitales y texto pegado funciona sin instalar OCR. Para escaneos o imágenes en páginas mixtas, el procedimiento de OCR indica cómo preparar los motores si todavía faltan.

En una terminal, arranca el daemon local. Si ya hay un daemon en el puerto, verifica que `GET http://127.0.0.1:11434/api/status` devuelve `cloud.disabled: true`.

```bash
OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 ollama serve
```

En otra terminal, desde la raíz del proyecto, comprueba la nube desactivada y prepara el modelo de la demostración. La descarga de pesos requiere red la primera vez.

```bash
curl -fsS http://127.0.0.1:11434/api/status   # cloud.disabled debe ser true
ollama pull qwen2.5:1.5b
CU04_OLLAMA_TIMEOUT=240 just web-lotes
```

Si estás en otro worktree y los recursos de Paddle están en el checkout principal, indícalos sin reinstalarlos:

```bash
cu04_ocr=/ruta/al/checkout-principal/data/ocr_benchmark
CU04_OCR_DEVICE=cpu CU04_OCR_PADDLE_PYTHON="$cu04_ocr/paddle/bin/python" CU04_OCR_MODELS="$cu04_ocr/modelos" just web-lotes
```

Para Tesseract instalado en el sistema, el backend lo busca en `PATH`. Si reutilizas el paquete local autónomo, apunta `CU04_OCR_TESSERACT_BIN` a su binario y `CU04_OCR_TESSDATA_PREFIX` a sus idiomas. Añade sus bibliotecas a `LD_LIBRARY_PATH` en la invocación cuando estas no se encuentren en el worktree de arranque. Rutas OCR

1. Abre `http://127.0.0.1:8000`. En Ajustes, elige Ollama local y el modelo instalado. Guarda. El ensayo de entrega usó `qwen2.5:1.5b` Q4_K_M en CPU.
2. En la bandeja añade `tests/fixtures/onco_digital_seguimiento.pdf` y la nota sintética «Paciente sintético del informe. Código OpenLis: DEMO-007.». Pulsa «Añadir texto». Si has preparado OCR, añade también `tests/fixtures/onco_escaneado_seguimiento.pdf`. Declara paciente único, limpia la selección inicial hasta ver «0 campos seleccionados» y marca explícitamente pocos campos, por ejemplo «Tipo tumor · 309» y «Código OpenLis · 2». Estos campos prueban una categoría del piloto y un texto del catálogo experimental.
3. En resultados, abre los contextos sugeridos y cambia de fuente con el selector. Cuando DOC-001 entrega geometría, el visor abre el PDF en la página y bloque correspondientes. Una pista textual abre la nota original sin marcar un intervalo. Los avisos junto al selector identifican fuentes con fallos de lectura o bloques excluidos por presupuesto.
4. Coteja «Tipo tumor · 309» con el PDF y «Código OpenLis · 2» con la nota. Confirma la sugerencia que corresponda o usa «Corregir» para introducir el valor documentado si el modelo se abstiene. Guarda cada decisión. En **Ver resumen**, abre **CSV de investigación**, pulsa **Previsualizar CSV** y luego **Descargar CSV de investigación** (`cu04-investigacion.csv`, con el estado de cada campo y valores solo donde hay decisión humana, sin adjuntar los originales). El CSV de destino sintético y REDCap institucional siguen bloqueados (`409 text_review_only` / no disponibles). Cierra la ejecución y recarga para abrir una sesión nueva: el PDF, el texto, la revisión y el CSV de la ejecución anterior dejan de estar accesibles.

Con varias variables, la extracción puede tardar minutos en CPU. `CU04_OLLAMA_TIMEOUT` controla el límite por variable. Contrato y resultados de verificación

## Arranque con FastAPI

Estas recetas arrancan el piloto de tres campos (309, 342 y 367). Para desarrollo usa las dos primeras en terminales separadas. Para servir la versión compilada basta la tercera.

```bash
just web-api        # Arranca FastAPI en http://127.0.0.1:8000
just web-dev        # En otra terminal: Vite en http://127.0.0.1:5173
just web-serve      # Alternativa: compila frontend/dist/ y sirve desde FastAPI
```

Si no usas `just`, ejecuta en Bash o PowerShell desde la raíz:

```bash
uv run --locked python -m src.cu04.web
```

Para desarrollo, en otra terminal:

```bash
cd frontend
bun install --frozen-lockfile
bun run dev
```

Abre `http://127.0.0.1:5173`. Vite reenvía `/api` al puerto 8000 en el mismo ordenador. El formulario informa si el servidor local no responde. Si el backend se reinicia, «Reintentar conexión» puede abrir una sesión nueva. Una extracción interrumpida requiere iniciarse de nuevo.

Para servir el frontend compilado, ejecuta `bun run build` en `frontend/` y arranca o reinicia FastAPI desde la raíz. Abre `http://127.0.0.1:8000`. El proceso sirve la API y los recursos de `frontend/dist/`. OpenAPI está en `/api/openapi.json`. Rutas y política provisional de sesión

Para usar tus documentos, selecciona en Ajustes un modelo de Ollama instalado en el daemon local con la nube desactivada. Dentro del entorno autorizado, selecciona o arrastra los PDF, quita los que sobren, elige las variables y declara que todos corresponden a un único paciente. «Usar un ejemplo» abre una de las dos fixtures históricas, también disponibles con reglas. Límites y política local

En resultados, el selector del visor cambia de documento y cada cita abre su documento y página. El identificador distingue archivos homónimos. La barra del PDF reúne la navegación, el zoom y el ajuste al ancho. Arrastra el separador o muévelo con las flechas para redimensionar los paneles. El visor resalta la cita si encuentra una coincidencia literal única en un tramo de texto del PDF. Las citas OCR se resaltan mediante la caja del bloque documental cuando abarca el fragmento completo. Sin una ubicación fiable, el visor conserva la cita y muestra la página. Preparación de OCR y recorrido de prueba Cerrar la ejecución elimina el resultado de la pestaña y la ejecución del servidor.

## Demo independiente

Desde la raíz, `just demo` abre la simulación sin backend (`just demo-build` y `just demo-preview` compilan y previsualizan `dist-demo/`). Sin `just`, en `frontend/`, utiliza `bun run dev:demo` para abrir la simulación sin backend, o `bun run build:demo` y luego `bun run preview:demo` para servir `dist-demo/`. Esta variante incluye Contradicción sintética, reglas ficticias en el resumen y ajustes simulados. PDF.js y el worker se sirven desde la propia aplicación.

## Revisión en los dos modos

Acepta o rechaza una variable con un clic. Aceptar sin propuesta confirma un vacío sin generar una asignación ni borrar valores en REDCap. Los códigos, identificadores y estados secundarios están bajo «Detalles técnicos». Para corregir, elige o indica un valor válido y guárdalo. En selección múltiple, acepta la propuesta completa o corrige cada opción con «Sí», «No» o «Sin determinar». La interfaz avanza a la siguiente variable pendiente y abre su evidencia si existe. Las decisiones permanecen al volver del resumen y pueden deshacerse. El botón de cierre pide confirmación si se perderán decisiones.

En el modo integrado, FastAPI conserva por separado el resultado automático y la revisión vigente. La interfaz envía cada decisión con la versión que se está mostrando. Si la revisión cambia mientras se edita, se actualiza al consultar el servidor y se conserva el borrador para que la persona decida si vuelve a guardarlo. Si cambia un valor del que depende otro campo, se muestran las aprobaciones invalidadas y su causa. El resumen presenta las asignaciones del conjunto revisado confirmado para esa versión. La incorporación está deshabilitada en el piloto. Contrato HTTP de revisión

En la demo independiente, usa **Contradicción sintética** para ver dos fechas alternativas y probar el filtro de incidencias. En **Seguimiento explícito**, el campo 367 se puede revisar por separado. Su incorporación propuesta requiere una decisión favorable en el campo 309 con código 1, según la regla ficticia de la demo. Cambiar esa decisión invalida la aprobación dependiente. La regla de la demo excluye el 342 de la incorporación propuesta. La aplicación conserva las citas originales al corregir un valor y solo muestra una vista previa de incorporación, sin CSV ni conexión con REDCap.

## Ajustes del modo integrado

Abre **Ajustes** desde la cabecera. La aplicación integrada descubre los modelos instalados en Ollama y admite el destino sintético `https://redcap-pruebas.invalid/api/`. **Guardar ajustes** conserva las preferencias entre reinicios. Configurar, sustituir o eliminar una credencial se aplica al momento y requiere un almacén nativo disponible. El campo se vacía al enviar el valor y, una vez guardado, muestra únicamente su estado.

En Linux, abre la aplicación desde una sesión de escritorio con Secret Service y una colección persistente desbloqueada. En Windows, usa una sesión de usuario con el Administrador de credenciales disponible. Si falla el almacén, puedes guardar las preferencias y volver a consultar el estado desde **Reintentar almacén**. **Comprobar configuración** verifica la URL sintética y el estado del token, sin enviar una petición a REDCap. Cerrar una extracción conserva los ajustes. Rutas y almacenamiento

## Ajustes de la demo independiente

En la demo independiente, abre **Ajustes** desde la cabecera. En Inteligencia artificial puedes alternar entre local y por API y elegir el motor de inferencia o proveedor y el modelo ficticio. OpenRouter se muestra como opción experimental. En Conexión con REDCap, escribe una URL ficticia HTTPS con dominio `.invalid` y ruta `/api`. Los controles enmascarados permiten configurar, sustituir y eliminar el token de REDCap y la clave de OpenRouter de forma simulada.

**Guardar ajustes** conserva las preferencias en memoria al cerrar la extracción. Recargar la aplicación las restablece. El estado de cada credencial se deriva de las operaciones simuladas. Escribe `token-demo` para configurar o sustituir el token de REDCap. Para OpenRouter, escribe `openrouter-demo`. Puedes mostrar u ocultar lo que estás escribiendo. Las claves de la demo se validan en el formulario y sus estados simulados quedan en memoria.

## Verificación

Desde la raíz con `just`:

```bash
just test-web       # Vitest y comprobación de tipos (tsc)
just check-web      # Vitest, tsc, build, build:demo y git diff --check
just check          # Verificación completa (Python, contratos, frontend y diff)
```

O manualmente desde `frontend/`:

```bash
bun run test
bun run typecheck
bun run build
bun run build:demo
```

Los casos de revisión HTTP reutilizan los intercambios sintéticos del contrato. Desde `frontend/`, ejecuta:

```bash
bun run test src/execution/revision-contract.test.ts src/execution/revision-ui.test.tsx src/review-flow.test.tsx
```

Para comprobar el piloto Python, desde la raíz y con Git disponible:

```bash
uv run --locked python -m unittest discover -s tests -p "test_cu04_*.py" -v
git diff --check
```

La prueba de checkout comprueba las huellas SHA-256 con `core.autocrlf` en `true`, `false` e `input`. La suite comprueba permisos POSIX o ACL según la plataforma de ejecución, exclusión entre procesos y limpieza en el reinicio después de terminar el servidor durante una sesión. Los tests HTTP de ajustes usan un almacén doble.

El lockfile fija las dependencias de desarrollo y compilación. Vite genera la aplicación estática en `dist/`.

## Validación nativa y distribución en Windows

El código usa Local AppData, DACL privada, bloqueo exclusivo y el Administrador de credenciales. Necesita un volumen local con ACL persistentes, como NTFS. Falta ejecutar la validación en Windows nativo con las fixtures y credenciales ficticias: arranque, visor, cierre y caducidad, exclusión y limpieza tras caída, persistencia de ajustes y alta, sustitución y borrado en WinCred. Ejecutar también las suites de arriba desde esa plataforma.

Preparar y evaluar un paquete portable para Windows queda pendiente. Los comandos de esta guía arrancan desde el repositorio. La tecnología de distribución se decidirá tras evaluar el entorno y las dependencias.

## Catálogo de variables

El selector lee el [inventario prioritario](../specs/variables-prioritarias-redcap.md) por formulario. El modo híbrido habilita 66 de las 77 entradas para fuentes propias. Los dos ejemplos históricos usan los tres campos de su configuración sintética. El buscador filtra lo visible sin modificar la selección. Las casillas por formulario y global actúan sobre todos los campos disponibles en su ámbito.

## Origen de las vistas sintéticas

Los PDF y la configuración se reutilizan desde [las fixtures del piloto](../tests/fixtures). [pilot-views.json](src/execution/pilot-views.json) contiene las vistas `campos` producidas al ejecutar `leer_pdf_digital`, `extraer` y `preparar` sobre esos PDF y su configuración. La aplicación carga esas vistas como ejemplos y las transforma al contrato de presentación de [ExecutionService](src/execution/service.ts). El cliente HTTP implementa esa interfaz y obtiene la presentación de FastAPI.

## Regresión de origen en Firefox y Chromium

Con Node y una instalación local de Playwright, compila el frontend y arranca el servidor sintético. Usa el puerto 5173 libre para esta prueba.

```bash
just web-build
UV_CACHE_DIR=/tmp/cu04-uv-cache uv run --locked --offline python -m tests.browser_origin_fixture
```

En otra terminal, desde la raíz, ejecuta la prueba con las rutas locales de Playwright y los navegadores. Las variables de ejecutable se pueden omitir si Playwright ya tiene instalados sus navegadores correspondientes.

```bash
CU04_PLAYWRIGHT_MODULE=/ruta/node_modules/playwright-core \
CU04_FIREFOX=/ruta/firefox CU04_CHROMIUM=/ruta/chromium \
node tests/browser_origin.mjs
```

La prueba comprueba la apertura, carga PDF, lectura autorizada, revisión, cierre y rechazo de orígenes ajenos y opacos. Añade `--text` al comando de Node para comprobar también el resaltado Unicode, la aceptación de una propuesta textual, la confirmación de una sugerencia y el bloqueo de CSV y REDCap. Para usar el puerto 8000, arranca el servidor de regresión con `--port 8000` y establece `CU04_BROWSER_URL=http://127.0.0.1:8000`.

En aquella comprobación, Chromium 140 presentó un fallo preexistente al renderizar el PDF en el visor, aunque la carga y la lectura autorizada del original respondieron correctamente. La prueba informa de la versión del navegador utilizado.

## Comprobación manual de texto pegado con un doble local

Desde la raíz, con las dependencias del piloto instaladas, compila y arranca la aplicación con el doble local.

```bash
just demo-texto
```

Abre `http://127.0.0.1:8000`, elige «Pegar texto» y copia las dos líneas de uno de los casos sintéticos que imprime el servidor. Selecciona solo la fila 367, declara paciente único e inicia la extracción. Abre la evidencia y comprueba el resaltado en «Texto original». Pulsa «Aceptar» para el primer caso o «Confirmar sugerencia 1» para el segundo. Consulta el resumen para verificar la decisión. El doble reconoce esos dos casos y funciona sin Ollama.
