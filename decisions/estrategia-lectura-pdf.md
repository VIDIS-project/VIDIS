# ADR · Estrategia de lectura de PDF para DOC-001

- **Bloque** · `1 · DOC-001`
- **Tipo** · ADR
- **Estado** · Ratificado por el equipo (#22); evaluación baseline de `M1` completada (#24); integración sintética en `src/cu04/` implementada en #23
- **Relacionado con** · [DOC-001](../specs/ingesta-documentos.md) · Evaluación M1 · Piloto OCR pág. 186 · Benchmark OCR

## Contexto

Este ADR fija la decisión técnica revisable del equipo sobre lectura de PDF para `DOC-001` ([#22](https://github.com/lucasmtnz23/cu04-extraccion-clinica/issues/22)). El alcance propuesto de [DOC-001](../specs/ingesta-documentos.md) contempla también una entrada de solo texto pegado; esa modalidad preserva bloque, posición y fragmento y no requiere OCR. La combinación de ambas fuentes en una entrada es propuesta del equipo.

DOC-001 prevé recuperar texto de PDF digitales, escaneados y mixtos, conservando la procedencia, las limitaciones de lectura y el orden cuando puede determinarlo. La interpretación clínica corresponde a CLI-001. [Especificación DOC-001](../specs/ingesta-documentos.md)

## Decisión ratificada (#22)

El equipo ratifica **usar `PyMuPDF` para extraer texto digital visible y `PP-OCRv6 small` como motor OCR local principal para páginas escaneadas, con `Tesseract` como contingencia local automática en CPU y trazabilidad explícita por documento, página y región**.

> **Frontera de alcance (#22 → #23):** esta ratificación cerró la selección técnica de motor, entorno, parámetros y reglas de contingencia. [#23](https://github.com/lucasmtnz23/cu04-extraccion-clinica/issues/23) incorpora los motores al recorrido ejecutable sobre PDF escaneados sintéticos; no procesa documentos clínicos reales como parte de su verificación. Comandos del recorrido.

### 1. Motores, versiones y entorno local ratificados

| Función en `DOC-001` | Motor y modelo ratificado | Versiones de referencia verificadas | Entorno y requisitos locales | Parámetros operativos fijados |
| --- | --- | --- | --- | --- |
| **Texto digital visible** | `PyMuPDF` (`fitz`) | `pymupdf 1.27.2.3` (MuPDF `1.27.2`) | Entorno principal del repositorio (`Python >= 3.13`), sin red | `Page.get_text("words")` con cajas normalizadas, orden determinable y filtrado geométrico básico; nunca se sustituye una capa digital utilizable por OCR |
| **OCR principal (escaneados)** | `PP-OCRv6 small` (`PP-OCRv6_small_det` + `PP-OCRv6_small_rec`) | `paddlepaddle==3.3.1`, `paddleocr==3.7.0`, `paddlex==3.7.0` | Intérprete local aislado `Python 3.12` (p. ej. `.venv-paddle312`) invocado por subproceso sin red; pesos locales verificados por SHA-256 (bajo `data/ocr_benchmark/modelos/` o ruta local configurada) | Renderizado a `300 DPI`; dispositivo `gpu` si hay CUDA disponible o `cpu` con `enable_mkldnn=False`; `text_det_limit_side_len=960`; `text_det_unclip_ratio=1.8`; orientación y *unwarping* desactivados; timeout de `180 s` en arranque y por página |
| **OCR de contingencia** | `Tesseract OCR` | `tesseract 5.3.4` + datos `spa+glg+fra+eng` (`4.1.0-2`) | Binario local `tesseract` y paquetes de idioma instalados en el sistema (`spa`, `glg`, `fra`, `eng`), sin red | Renderizado a `300 DPI`; `PSM 3` en página completa (`PSM 6` solo en recortes aislados de bloque uniforme); salida TSV con cajas de palabras |

### 2. Regla de selección por página y activación de la contingencia

1. **Página con texto digital utilizable:** se extrae directamente con `PyMuPDF`, conservando caracteres, idioma original, coordenadas y orden de lectura cuando sea determinable (`DOC-001-CA01`).
2. **Página escaneada sin texto digital recuperable:** si la página contiene material visual susceptible de lectura, se renderiza a `300 DPI` y se ejecuta `PP-OCRv6 small`. Las páginas realmente en blanco se registran como `sin_texto_recuperado` sin error de motor (`DOC-001-CA02`, `CA05`).
3. **Cuándo aplica `Tesseract` como contingencia:** `DOC-001` recurre automáticamente a `Tesseract 5.3.4` (`spa+glg+fra+eng`, `PSM 3`, `300 DPI`) únicamente cuando concurre alguna de estas dos condiciones:
   - **Entorno principal no disponible:** el intérprete local `Python 3.12` de Paddle o los directorios locales de pesos `PP-OCRv6_small_det` / `PP-OCRv6_small_rec` no están instalados o configurados en la máquina.
   - **Fallo o timeout del motor principal:** el subproceso de `PP-OCRv6 small` falla al inicializar, devuelve error de inferencia/salida inválida o supera el límite de `180 s` en esa página.
4. **Incidencia conservada cuando falla o falta el motor principal:**
   - Si `Tesseract` recupera texto en contingencia, `DOC-001` **conserva los bloques y coordenadas obtenidos** para no bloquear innecesariamente el recorrido, marca la procedencia OCR de la página y **añade una `Incidencia` trazable en `EntradaDocumental.incidencias`** con `documento_id`, `pagina`, descripción sanitizada del motivo por el que no completó `PP-OCRv6 small` (indisponibilidad local, fallo de subproceso o agotamiento de `180 s`) y efecto (`lectura obtenida con contingencia OCR Tesseract; revisar posibles degradaciones en tablas, formularios o manuscritos`), dejando el documento en estado `procesado_con_incidencias`.
   - Si **también falla `Tesseract`** o ningún motor recupera texto legible en una página con contenido escaneado, la página queda en `sin_texto_recuperado` y se conserva la `Incidencia` con `documento_id`, `pagina`, causa y efecto documental, de modo que `CLI-001` y `REV-001` distingan una limitación de lectura de una ausencia clínica (`DOC-001-CA05`, `CA06`, `CA12`).
5. **Páginas mixtas y lecturas inciertas:**
   - **Texto e imágenes en la misma página:** examinar regiones de imagen, aplicar OCR donde corresponda, combinar bloques por posición y suprimir duplicados por superposición conservando repeticiones reales del original (pendiente de validación específica con `PP-OCRv6`).
   - **Lectura incierta y ocultaciones:** señalar manuscritos dudosos, casillas indeterminadas y relaciones inciertas campo/celda para revisión humana sin mezclar esas advertencias con el texto transcrito; conservar texto tachado legible con advertencia y omitir texto cubierto por ocultaciones opacas observables (`DOC-001-CA13`–`CA16`).

## Alternativas consideradas y justificación

### Texto digital

- **PyMuPDF, ratificado.** `Page.get_text("words")` devuelve palabras con cajas e índices de bloque y línea. Reutiliza la API que emplea el benchmark para renderizar recortes y llevar las posiciones del OCR a las coordenadas de página, teniendo en cuenta la rotación. En páginas digitales limpias de `M1` alcanza `< 0,6 %` `page_cer` en `0,15 s`, mientras que forzar OCR degrada la fidelidad. [API de páginas de PyMuPDF](https://pymupdf.readthedocs.io/en/latest/page.html) · [Formatos de extracción de texto](https://pymupdf.readthedocs.io/en/latest/app1.html)
- **pdfplumber, alternativa descartada por ahora.** Extrae texto y palabras con cajas y permite recortar y renderizar páginas para inspección visual. Su integración con el renderizado actual requeriría un adaptador adicional y comprobar la correspondencia de coordenadas, recortes, rotación y orden sin aportar ventaja funcional sobre `PyMuPDF`. [Documentación de pdfplumber](https://github.com/jsvine/pdfplumber#extracting-text)

### OCR

- **PP-OCRv6 small, ratificado como motor principal.** Combina detección (`PP-OCRv6_small_det`) y reconocimiento (`PP-OCRv6_small_rec`) devolviendo polígonos y cajas localizables por página y región. Supera de forma consistente a `Tesseract` tanto en GPU (Entrega 2) como en el mismo hardware CPU sin GPU dedicada (`M1`), con ventaja decisiva en formularios, tablas y texto manuscrito, manteniendo viabilidad en CPU (`12,73 s` de mediana por página a `300 DPI`) al acotar `text_det_limit_side_len=960` y `text_det_unclip_ratio=1.8`. Requiere un entorno aislado `Python 3.12` con pesos locales. [Pipeline OCR de PaddleOCR](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html)
- **Tesseract 5.3.4, ratificado como contingencia en CPU.** Funciona localmente con paquetes de idioma del sistema (`spa+glg+fra+eng`) y salida TSV con cajas de palabras, sin entorno adicional de aprendizaje profundo (`4,08 s` de mediana por página en CPU). Resuelve bien texto impreso escaneado limpio (`0,00 %` CER en recorte y `1,35 %` en página completa sobre `D03`), pero sufre degradación severa en tablas (`0/16` y `0/31` celdas exactas), formularios (`53,97 %` WER en `M1`) y manuscritos (`79,34 %` CER en `M1`), por lo que queda reservado a contingencia trazada con incidencia. [Documentación de Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html)
- **PaddleOCR-VL-1.6, descartado en CPU / evaluación pospuesta.** Combina análisis de diseño y reconocimiento multimodal, de interés potencial para estructura documental y tablas complejas, pero superó el límite de `180 s` por región/página en CPU. Solo se retomará si en el futuro se evalúa bajo aceleración GPU dedicada con métricas comparables. [Documentación de PaddleOCR-VL](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html)

## Evidencia experimental

### Pruebas sintéticas

La fixture mixta combina la cabecera digital «CABECERA DIGITAL», «SELLO COMÚN» presente en dos capas superpuestas y «ANEXO ESCANEADO 007» presente solo en una imagen. La referencia fija esas tres líneas en ese orden y cuenta el sello una vez. En la auditoría, el híbrido PyMuPDF/Tesseract obtuvo CER y WER del 0 % en esa región y registró la supresión de coincidencias solapadas. PyMuPDF por sí solo dejó sin recuperar el anexo. El caso comprueba la fusión de esas dos vías en un PDF controlado. La combinación con PP-OCRv6 sigue pendiente.

En otro PDF sintético de la auditoría, una imagen opaca cubría un marcador recuperable de la capa textual. El benchmark devolvió el marcador sin advertencia en ausencia de una exclusión anotada. El filtro actual examina capas invisibles y determinados rectángulos dibujados. Una prueba con exclusión anotada verifica el enmascaramiento suministrado y deja por demostrar la detección de esa ocultación. DOC-001 exige omitir el texto bajo ocultaciones opacas observables y mantenerlo fuera de las evidencias de CLI-001.

### Evaluación histórica de la Entrega 2 (GPU frente a CPU, 4 páginas)

La primera evaluación complementaria se realizó sobre cuatro páginas clínicas con **160 regiones de referencia validadas** (más 47 excluidas y una pendiente fuera de los denominadores) en WSL2 (`Intel i9-12900K` + `RTX 3060 12 GB`):

| Métrica (99 ROI escaneadas comunes) | Tesseract en CPU | PP-OCRv6 small en GPU |
| --- | ---: | ---: |
| CER | 5,64 % | 3,08 % |
| WER | 17,79 % | 14,06 % |
| Mediana por región | 187 ms | 20 ms |

- **Texto digital:** PyMuPDF obtuvo `0 %` CER/WER en 14 regiones frente a la propia capa textual.
- **Tabla:** PP-OCRv6 obtuvo `29/31` celdas exactas frente a `0/31` en Tesseract (`12` bloques sin asignar).
- **Manuscritos:** PP-OCRv6 registró `37,01 %` CER.
- **Casillas:** `16/16` aciertos entre las decisiones emitidas y `30/46` abstenciones (`indeterminada`).

### Evaluación local completa de la muestra `M1` en CPU (#24)

Para resolver la incógnita de rendimiento y precisión en el **mismo hardware CPU sin GPU dedicada** (`Intel Core i5-5200U`, 4 hilos lógicos, `7,67 GiB` RAM, `300 DPI`), tras el piloto inicial de la página 186 ([PR #25](https://github.com/lucasmtnz23/cu04-extraccion-clinica/pull/25)) y las mejoras de proyección desde página completa ([PR #38](https://github.com/lucasmtnz23/cu04-extraccion-clinica/pull/38)), se completó en [#24](https://github.com/lucasmtnz23/cu04-extraccion-clinica/issues/24) ([PR #58](https://github.com/lucasmtnz23/cu04-extraccion-clinica/pull/58)) la evaluación agregada de la muestra `M1` sobre sus **6 extractos (`D01`–`D06`, 11 páginas, 49 ROI validadas: 41 de texto con `2.370` caracteres / `375` palabras, 1 tabla de 16 celdas y 7 casillas)**:

| Métrica agregada en `M1` (mismo CPU, `300 DPI`) | PyMuPDF (digital) | Tesseract 5.3.4 | PP-OCRv6 small (`Python 3.12`) |
| --- | ---: | ---: | ---: |
| Cobertura de páginas (`11` pág.) y errores/timeouts | `9/11` con capa (`0` err.) | `11/11` (`0` err.) | `11/11` (`0` err.) |
| CER / WER en recortes ROI (`41` ROI) | — | `16,12 %` / `29,33 %` | **`7,00 %` / `12,53 %`** |
| `page_cer` / `page_wer` desde `FULL_PAGE` | `< 0,6 %` en `D01`, `D02`, `D06` | `19,66 %` / `30,40 %` | **`11,77 %` / `17,07 %`** |
| Escaneado impreso puro (`D03`, pág. 186) | Sin capa digital | `0,00 %` ROI / `1,35 %` pág. | **`0,00 %` ROI / `0,00 %` pág.** |
| Escaneado de quirófano con formulario y manuscrito (`D04`) | Sin capa digital | `56,03 %` CER ROI | **`17,24 %` CER ROI** |
| Formularios (`8` ROI) | — | `24,59 %` CER / `53,97 %` WER | **`18,44 %` CER / `19,05 %` WER** |
| Tabla (`16` celdas anotadas en `D05`) | `11/16` exactas (`23,64 %` CER) | `0/16` exactas (`100 %` CER) | **`10/16` exactas (`16,36 %` CER)** |
| Manuscritos (`7` ROI) | — | `79,34 %` CER | **`20,66 %` CER** |
| Mediana de latencia por página (`FULL_PAGE`) | **`0,15 s`** | `4,08 s` | `12,73 s` |

En las `7` casillas validadas de `M1`, el detector por densidad de tinta (`v1`) emitió `0/7` decisiones (`7/7` `indeterminada`, `0` falsos positivos).

### Límites conocidos e incertidumbres que requieren evaluación local adicional

1. **Manuscritos clínicos:** aunque `PP-OCRv6 small` reduce casi cuatro veces el CER frente a `Tesseract` en `M1` (`20,66 %` frente a `79,34 %`), una tasa de error del `20 %`–`37 %` impide asumir lectura fiable sin revisión humana (`REV-001`).
2. **Casillas y contrato `H3`:** el clasificador heurístico actual evita falsos positivos pero se abstiene masivamente en casillas reales (`7/7` en `M1`, `30/46` en E2). Queda pendiente calibrar la detección y cerrar la representación contractual `estado_casilla` (`H3`) entre `DOC-001` y `CLI-001`.
3. **Representatividad muestral e idiomas (`M2`–`M5`):** la evidencia local procede de cuatro páginas en la Entrega 2 y once páginas de un único paciente (`M1`). No fija umbrales clínicos generales; la ampliación a las muestras locales restantes (`M2`–`M5`, con mayor variedad de formularios hospitalarios, gallego, francés y calidades de escaneo) deberá ejecutarse en el entorno autorizado bajo `data/` usando las recetas `just ocr-*` cuando se requiera caracterizar cobertura adicional.
4. **Páginas mixtas y ocultaciones opacas:** falta validar experimentalmente la fusión `PyMuPDF + PP-OCRv6` por regiones en páginas mixtas reales/sintéticas y la detección sin exclusión manual de imágenes opacas sobre texto digital (`DOC-001-CA03`, `CA15`).

### Alcance de la publicación

La evidencia publicada en el repositorio consiste exclusivamente en casos sintéticos y métricas agregadas anonimizadas (`D01`–`D06`). Los documentos originales, recortes, transcripciones, anotaciones y resultados brutos se conservan bajo `data/` en el entorno autorizado. El uso de documentación clínica real requiere autorización de la entidad y está sujeto a sus condiciones de tratamiento y acceso. [Privacidad en DOC-001](../specs/ingesta-documentos.md#privacidad-y-decisiones-técnicas-pendientes)

## Consecuencias

### Positivas

- Decisión cerrada y verificable para desbloquear [#23](https://github.com/lucasmtnz23/cu04-extraccion-clinica/issues/23): motor principal (`PP-OCRv6 small`), entorno aislado `Python 3.12`, parámetros estables en CPU sin timeouts (`det_limit_side_len=960`, `det_unclip_ratio=1.8`, `mkldnn=False`) y contingencia automática (`Tesseract 5.3.4`, `PSM 3`) con incidencia trazable en `EntradaDocumental`.
- Reutilización de `PyMuPDF` para capa digital, renderizado a `300 DPI` y coordenadas normalizadas, evitando degradar páginas digitales limpias y conservando la procedencia por documento, página y región.
- Separación estricta entre lectura documental (`DOC-001`) e interpretación clínica (`CLI-001`).

### Negativas y costes

- Mayor coste operativo local para el motor principal: requiere mantener un segundo entorno `Python 3.12` con `PaddlePaddle 3.3.1` y caché local de modelos, con una latencia mediana en CPU (`12,73 s`/página) aproximadamente tres veces superior a `Tesseract` (`4,08 s`/página).
- Si una máquina carece del entorno opcional de Paddle y cae en la contingencia `Tesseract`, la lectura de texto impreso lineal se mantiene útil, pero se degradan tablas y formularios complejos, por lo que resulta indispensable conservar y exponer la `Incidencia` de contingencia.
- Calidad insuficiente para automatizar sin supervisión valores manuscritos y casillas reales.

### Trabajo pendiente

- **[#23](https://github.com/lucasmtnz23/cu04-extraccion-clinica/issues/23):** el recorrido local de escaneados sintéticos usa `PP-OCRv6 small`, contingencia `Tesseract` e `Incidencia` trazable en `EntradaDocumental`. La fusión de páginas mixtas y los casos de ocultación de `DOC-001-CA06` y `CA12` conservan sus propios criterios pendientes.
- Implementar y evaluar el híbrido `PyMuPDF + PP-OCRv6` en páginas mixtas sintéticas (orden de lectura, duplicados por superposición, tachaduras, fallos parciales y ocultaciones opacas sin exclusiones anotadas). [Criterios de aceptación de DOC-001](../specs/ingesta-documentos.md#7-criterios-de-aceptación)
- Extender cuando proceda la evaluación local autorizada a `M2`–`M5` (incluidos documentos con presencia de francés y resoluciones diversas) y acordar umbrales de aceptación con la entidad según el [contrato documental](../ARCHITECTURE.md#contratos-y-validación).
