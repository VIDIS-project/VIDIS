# ADR · Alternativas de extracción clínica con IA y evaluación

- **Bloque** · `2 · CLI-001`
- **Tipo** · ADR
- **Estado** · Puerto, arnés y adaptador integrados. Validación clínica pendiente.
- **Relacionado con** · [CLI-001](../specs/extraccion-datos-clinicos.md) · Investigación LLM y OpenRouter

## Contexto

La evaluación de este ADR corresponde a la Entrega 2 (cuando la spec recogía 25 criterios `CA01`–`CA25`; posteriormente se añadieron `CA26`–`CA28` en la PR #15). El contrato clínico posterior (`1.1`, PR #19 y PR #21) añade el cotejo literal de citas (H1, `#12`) y el desenlace de búsqueda (H2, `#13`). Las cifras de aquella evaluación se conservan como referencia histórica.

CLI-001 debe localizar menciones relevantes para las variables solicitadas, interpretar su contexto (afirmación, negación, sospecha, antecedente, sujeto, temporalidad) y producir candidatos respaldados por evidencia documental. La spec vigente define 28 criterios de aceptación (`CLI-001-CA01`…`CA28`) y cinco estados de evaluación. El contrato clínico ya está modelado en Pydantic v2 y dataclasses, con constructores de casos sintéticos (`D1`–`D7` en la PoC anterior, `S1`–`S12` en el nuevo catálogo).

El equipo necesita decidir qué familia de motor usar para el prototipo y cómo evaluarla. La issue #4 pide comparar enfoques, proponer casos sintéticos, métricas y una recomendación condicionada.

## Decisión y evolución

Se mantiene `MotorExtraccion` como puerto y `MotorReglas` como referencia sintética. El arnés S1–S12 compara las reglas con modelos locales y distingue errores de valor, estado y evidencia. El flujo asistido del MVP usa Ollama con las definiciones V2. La inferencia externa está deshabilitada. Comparativa sintética #70 · Resultados de V2

El contrato clínico 1.1 añadió cotejo literal de citas (H1) y desenlace de búsqueda (H2). CA23 y CA24 son evaluables a nivel de contrato. Quedan abiertos el estado documental de casillas (H3) y la temporalidad estructurada (H4).

## Alternativas consideradas en la Entrega 2

| Enfoque | Exactitud verificable | Coste | Trazabilidad | Privacidad | Complejidad |
|---|---|---|---|---|---|
| **Reglas / NLP clásico (propuesto)** | Alta en vocabulario controlado; baja en lenguaje libre | Muy bajo (CPU, sin dependencias pesadas) | Total: cada decisión es una regla inspeccionable | Total: ejecución local, sin red | Baja: once familias de regex sobre texto normalizado |
| **LLM local** | Potencialmente alta en lenguaje natural | Depende del modelo, la cuantización y la memoria disponible | Media: requiere logging de prompts/respuestas y atención | Inferencia local si el entorno evita transmisiones externas | Alta: cuantización, serving, prompts, validación de salida |
| **LLM alojado** | Potencialmente más alta (modelos mayores) | Coste por token / suscripción | Media: depende de logging del proveedor | **No** sin autorización explícita de la entidad; material clínico no sale del entorno autorizado | Media: adaptador, reintentos, gestión de claves |
| **Híbrido (reglas + LLM contextual)** | Combina lo anterior | Suma de ambos | Media: frontera reglas/LLM debe ser explícita | Depende de la rama LLM | Alta: dos pipelines, fusión de resultados, criterios de paso |

**Justificación de la elección:**

- El motor de reglas cubre casos sintéticos para 20 de los 25 criterios históricos con el vocabulario controlado (afección Alfa, Delta, fármaco Beta, marcador Gamma, prueba Épsilon, abreviatura AX).
- No requiere hardware especial ni autorizaciones; puede ejecutarse localmente.
- Es totalmente trazable: cada clasificación proviene de una familia de regex documentada y ordenada (la sospecha se evalúa antes que la negación para no convertir «no se descarta» en negación).
- Sirve como suelo de referencia honesto: los enfoques con modelo deben demostrar mejora clara sobre este suelo para justificar su complejidad y coste.
- Los 5 criterios no evaluables (`CA06`, `CA07`, `CA18`, `CA23`, `CA24`) dependen de campos ausentes en el contrato de aquella entrega (`desenlace_busqueda`, `estado_casilla`, `temporalidad` estructurada). Se documentan como límites conocidos (H2, H3, H4).

## Evidencia histórica de la Entrega 2

Las tablas y recuentos de esta sección describen el corte anterior a H1 y H2. Las métricas describen el diseño original del arnés.

### Catálogo de casos sintéticos (`S1`–`S12`)

Doce documentos ficticios con el vocabulario de la spec, construidos con `documento()`, `pagina()`, `bloque()`, `entrada()` e `incidencia()` para evitar duplicación literal (evita H5). Cubren:

- **S1**: Afirmación diagnóstica, administración de Beta, valor de Gamma
- **S2**: Negación explícita y repetición de administración
- **S3**: Sospecha («pendiente de estudio»)
- **S4**: Hipótesis («no se descarta»)
- **S5**: Antecedente histórico + negación actual
- **S6**: Mención en familiar (madre)
- **S7**: Valor de Gamma 2024 + abreviatura AX sin resolver
- **S8**: Formulario con casilla sin marcar + abreviatura resuelta en otra página
- **S9**: Tres bloques de tratamiento con Beta (prescripción, administración, antecedente)
- **S10**: Negación con misma fecha que afirmación de S9
- **S11**: Fecha del hecho distinta de fecha del informe + prueba Épsilon
- **S12**: Fecha remitida a otro documento + página con error

### Catálogo histórico de 25 criterios (20 evaluables, 5 no evaluables)

| Dimensión | Criterios | Evaluable | Motivo si no |
|---|---|---|---|
| Afirmación | CA01 | Sí | — |
| Negación | CA02, CA13 | Sí | — |
| Familiar / sujeto | CA05 | Sí | — |
| Sospecha | CA03 | Sí | — |
| Temporalidad | CA04, CA10, CA11, CA12, CA20 | Sí | — |
| Contradicción | CA09 | Sí | — |
| Ausencia | CA13 | Sí | — |
| Ausencia documental | CA06, CA23, CA24 | **No** | H3 (falta `estado_casilla` en contrato DOC→CLI), H2 (falta `desenlace_busqueda`) |
| Ambigüedad y cobertura | CA14, CA15 | Sí | — |
| Ambigüedad y cobertura | CA07, CA23, CA24 | **No** | H3, H2 |
| Evidencia entre documentos | CA16 | Sí | — |
| Repetición | CA08, CA20 | Sí | — |
| Abreviaturas | CA19 | Sí | — |
| Tratamiento | CA18 | **No** | H4 (`temporalidad` es texto libre, no distinguen prescripción/administración/antecedente) |
| Alcance de la selección | CA17, CA21, CA25 | Sí | — |
| Bloqueo de etapa | CA22 | Sí | — |

### Métricas (todas por dimensión, sin agregado global)

| Métrica | Qué mide |
|---|---|
| `acierto_estado` | Proporción de casos por dimensión cuyo estado coincide con el esperado (5 estados de §4 spec) |
| `acierto_polaridad` | Acierto de polaridad por mención, separado del estado |
| `acierto_sujeto` | Acierto de sujeto (paciente/familiar/otra_persona/no_determinado) por mención |
| `acierto_temporal` | Fecha del hecho correcta, precisión conservada, `seleccion_temporal_pendiente` cuando corresponde |
| `citas_verificables` | **Medida por el arnés**: proporción de menciones cuyo `fragmento` es subcadena literal del bloque citado. Sustituye a «resolución de evidencias» (valía 100 % por construcción) |
| `abstencion_correcta` | Casos donde el esperado es insuficiencia o no encontrado y el motor no inventa candidato |
| `cobertura_declarada` | Documentos y páginas declarados frente a esperados. Parcial: sin `desenlace_busqueda` no se comprueba fin de búsqueda (H2) |

**Referencia correcta:** para el conjunto sintético, el resultado esperado declarado al construir cada caso, revisado por otro integrante. Para documentación real haría falta conjunto etiquetado autorizado, definiciones clínicas y temporales validadas, criterios de anotación acordados: **no existe** y depende de la issue #7.

**Distinción obligatoria:** estas métricas miden comportamiento contra un conjunto controlado. **No son umbrales clínicos de aceptación.** La spec §7 y §8 los reserva a la tutora. No se inventa ningún «90 % de precisión».

### Resultados del motor de reglas (suelo de referencia)

El `MotorReglas` implementa once familias de reglas explícitas (indeterminada, sospecha, negación, sujeto familiar, otra persona, fechas, contradicción, ausencia, repetición, abreviaturas, evidencia entre documentos) sobre texto normalizado (minúsculas sin diacríticos). Clasifica por cláusula (segmentos separados por `.;`) no por bloque entero, para no arrastrar contexto de frases vecinas.

- Pasa `comprobar_integridad` para todas las entradas de `casos_sinteticos` (PoC anterior y nuevo catálogo).
- No usa NLP, no abre red, no descarga pesos, no usa Pydantic.
- 21 pruebas suite principal + 61 pruebas PoC contratos = 82 pruebas en verde.

### Tabla de madurez

| Enfoque | Diseñado | Probado con dobles | Evaluado con modelo real | Qué falta |
|---|---|---|---|---|
| Reglas / NLP clásico | Sí | — | Comprobaciones históricas con sintéticos | Arnés reproducible (#30) |
| LLM local | Sí (interfaz `MotorExtraccion`) | No | No | Evaluar rendimiento y compatibilidad en el hardware objetivo |
| LLM alojado | Sí (interfaz `MotorExtraccion`) | No | No | Autorización de la entidad |
| Híbrido | Sí (interfaz `MotorExtraccion`) | No | Solo la parte de reglas | Motor real en la rama contextual |

Con la decisión «puerto + reglas», los tres enfoques con modelo quedan en **diseñado**, no en «probado con dobles». El ADR lo dice explícitamente y **no** los presenta como recomendados.

## Alcance de la publicación

- Solo material sintético en el repositorio, en las pruebas y en los ejemplos del ADR.
- Nada de historias clínicas reales, capturas, transcripciones, anotaciones con texto real, extracciones brutas, registros ni resultados con datos personales.
- Ningún envío de material clínico a servicios externos. El adaptador del LLM alojado no se implementa en esta entrega; si se implementa, solo se ejecutará sobre material sintético mientras no haya autorización de la entidad.
- Nada de credenciales en el repositorio.
- Diagnósticos seguros: códigos y motivos predefinidos, rutas de esquema conocidas y referencias opacas. Nunca trazas, mensajes de excepción ni contenido de entrada.
- `data/` está en `.gitignore` y `local_path()` rechaza rutas fuera de él. No se sortea.
- Los materiales presentados como anonimizados y sus derivados pueden contener información identificativa.

## Consecuencias

### Positivas

- Puerto estable (`MotorExtraccion`) que permite comparar familias sin cambiar el arnés ni los casos.
- Suelo de referencia honesto y ejecutable hoy (CPU, sin dependencias nuevas).
- 20 criterios con casos sintéticos en el corte histórico.
- Límites conocidos documentados explícitamente (H1–H6 en la Entrega 2).
- Métricas por dimensión que discriminan fallos clínicamente relevantes (negación convertida en afirmación no se compensa con aciertos en ausencia).

### Negativas y costes

- El motor de reglas no entiende lenguaje natural fuera del vocabulario controlado; su exactitud cae fuera de los términos declarados.
- CA06, CA07 y CA18 siguen limitados por H3 y H4.
- La Entrega 2 se limitó a reglas. Los resultados posteriores de modelos locales se conservan en el [índice de evaluaciones](../docs/README.md#evaluaciones).

### Trabajo pendiente

#### Acuerdos con la entidad

- Autorización para evaluar un LLM alojado con casos de procedencia sintética comprobada y acuerdo específico para cualquier futuro tratamiento clínico externo, hardware objetivo y evaluación del LLM local, definiciones clínicas y temporales validadas, conjunto etiquetado autorizado y umbrales de aceptación (ver [cuestiones pendientes](../README.md#pendiente-de-validación); la issue `#7` cerró la primera entrega de prioridades de Ceres).

#### Contrato clínico

- ~~Verificar cita textual en el contrato (H1)~~ — implementado (`#12`, PR #19 y PR #21).
- ~~Añadir `desenlace_busqueda` a `ResultadoClinico` (H2)~~ — implementado en versión `1.1` (`#13`, PR #19 y PR #21).
- Añadir `estado_casilla` al contrato DOC→CLI (H3).
- Estructurar `temporalidad` como enumeración (`prescripcion`/`administracion`/`antecedente`) (H4).
- Distinguir `CitaNoVerificada` en el arnés de evaluación.

## Referencias

- [Spec CLI-001](../specs/extraccion-datos-clinicos.md) — Estados, comportamiento, 28 criterios de aceptación
- [Contrato clínico (Pydantic)](../src/cu04/contracts/clinico.py) — `ResultadoClinico`, `Mencion`, `Evidencia`, `Cobertura`
- Contrato clínico (dataclasses) — Mismo modelo sin Pydantic
- Casos sintéticos PoC anterior — `D1`–`D7`
- Nuevo catálogo S1–S12 — Constructores parametrizables
- Motor de reglas — `MotorReglas`, once familias, `MOTORES`
- Puerto del motor — `MotorExtraccion`, `EstadoEjecucion`, `NoComprobado`
- [ADR estrategia de lectura PDF](../decisions/estrategia-lectura-pdf.md) — Estrategia propuesta
- [ADR formato intermedio](../decisions/formato-intermedio.md) — Pydantic v2, JSON, validadores propios
- [Arquitectura CU-04](../ARCHITECTURE.md) — Componentes, flujo, contratos, trazabilidad
- [PaddleOCR pipeline](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html) — Referencia PP-OCRv6
- [Tesseract CLI](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) — Referencia contingencia CPU
- [PyMuPDF text extraction](https://pymupdf.readthedocs.io/en/latest/app1.html) — Referencia texto digital
