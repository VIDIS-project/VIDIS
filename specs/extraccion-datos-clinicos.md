# CLI-001 — Extracción e interpretación de información clínica

## 1. Identificación y propósito

| Referencia | Descripción |
|---|---|
| Identificador | `CLI-001` |
| Proyecto | CU-04 — Extracción y estructuración de información clínica para REDCap |
| Propósito | Identificar información relevante para las variables solicitadas, interpretar su contexto y producir valores candidatos respaldados por evidencia documental. |
| Entrada documental | Representación intermedia de [DOC-001](ingesta-documentos.md), incluidas sus incidencias y limitaciones. |
| Destino funcional | Preparación posterior de resultados por RCP-001, sin anticipar su codificación en REDCap. |
| Marco de alcance | [README del proyecto](../README.md) |
| Referencia de evaluación | [Entrega 1](https://github.com/usc-gria/piia2-26/blob/main/evaluacion/entrega-1.md) |

Esta spec define la **propuesta funcional del equipo**. Las obligaciones descritas constituyen el contrato propuesto para su implementación, no decisiones clínicas ya validadas por Ceres Fernández Rozadilla. La selección de campos priorizados por Ceres figura en el [inventario único](variables-prioritarias-redcap.md); las definiciones clínicas, la cobertura implementada y evaluada, los ámbitos temporales y la resolución de discrepancias siguen pendientes.

El piloto digital ejecuta tres reglas y emite `SalidaClinica` `1.1` con los contratos promovidos en #29, incluidas las comprobaciones de cita literal y desenlace de búsqueda. El puerto integrado `MotorExtraccion` admite el motor de reglas y el adaptador con Ollama local. El MVP usa el perfil asistido V2, con propuestas y bloques de contexto para revisión humana. Estado de la implementación

## 2. Motivación y problema que resuelve

Una enfermedad puede aparecer en una historia clínica como diagnóstico, negación, sospecha, antecedente familiar u opción de un formulario. Detectar su nombre no basta para atribuírsela al paciente. Además, distintos informes pueden repetir un hecho o describir momentos diferentes de su evolución.

CLI-001 debe reducir la búsqueda e interpretación manual de la información solicitada, conservando las evidencias y los límites de cada extracción. Su resultado expresa lo que está documentado y con qué contexto; no establece por sí mismo la verdad clínica ni sustituye la revisión profesional.

Corresponde a CLI-001 interpretar los hechos y sus menciones, identificar sujeto y temporalidad y establecer las relaciones entre menciones. RCP-001 utiliza esos resultados interpretados al aplicar las reglas del estudio y conserva los conflictos o selecciones clínicas pendientes.

## 3. Alcance funcional

**Incluido en la propuesta:**

- Localización de menciones y datos pertinentes para una selección explícita de variables de investigación.
- Interpretación de afirmaciones, negaciones, sospechas, antecedentes, sujeto de la información y contexto de formularios.
- Diferenciación de tratamientos prescritos, administrados y mencionados como antecedentes.
- Conservación de fechas, repeticiones, discrepancias y evidencias documentales.
- Generación de candidatos y estados de interpretación, con límites de cobertura y lectura heredados de DOC-001.

**Fuera del alcance:**

- Lectura de PDF, procesamiento documental y determinación visual del estado de casillas, responsabilidades de DOC-001. No se reconstruye contenido oculto o ilegible.
- Extracción indiscriminada de toda la historia clínica, identificación de pacientes o mezcla de entradas de personas distintas.
- Diagnóstico médico, recomendaciones terapéuticas o inferencias clínicas no justificadas por la documentación y la definición de la variable.
- Elección de una fuente por prestigio, fecha, frecuencia de repetición u otra prioridad no acordada.
- Asignación de nombres de campo, tipos, opciones o códigos del diccionario de REDCap, responsabilidad de RCP-001; acceso directo a IANUS o REDCap.

## 4. Entradas y resultados esperados

### Entradas

1. **Resultado de [DOC-001](ingesta-documentos.md#5-comportamiento-funcional) para la entrada:** documentos, páginas, bloques textuales o elementos descritos, referencias de procedencia, estados e incidencias. Los estados «contenido disponible» o «procesado sin incidencias detectadas» no garantizan una lectura perfecta.
2. **Selección de variables de interés:** referencia y definición clínica suficiente para identificar qué dato se busca y a quién se refiere. Cuando exista, se aporta también el ámbito temporal, la información necesaria para reconocer el valor y cualquier regla de selección acordada para el estudio. Esta selección no exige que esté ya definido todo el libro de códigos ni convierte sus nombres en campos de salida de REDCap.

Se comprueba primero el resultado documental. Si falta una entrega documental válida o DOC-001 comunica **entrada no admitida**, CLI-001 queda bloqueado. El resumen de ejecución conserva el motivo y las referencias de las variables afectadas si se conocen. En ese caso no hay entrega clínica.

Con una entrada documental admitida, si falta la selección de variables, CLI-001 queda bloqueado por configuración incompleta. Una selección presente pero vacía produce una entrega válida con cero resultados y un aviso. Si hay variables seleccionadas, primero se verifica cada definición. Una definición insuficiente produce **no evaluable por definición insuficiente**, con el motivo, y se continúa con las variables definidas. Si DOC-001 comunica **sin contenido utilizable**, incluidas las entradas con todos los archivos rechazados individualmente, para esas variables definidas se entrega **información ambigua o insuficiente** por falta de contenido evaluable, sin iniciar la búsqueda.

### Resultados

Cuando CLI-001 emite una entrega válida, cada variable solicitada figura en ella, aunque no se obtenga un valor candidato. La representación funcional debe incluir:

| Información | Contenido exigido |
|---|---|
| Variable y ámbito | Referencia a la definición solicitada y al ámbito temporal aplicado, o indicación de que este no está definido. |
| Menciones y candidatos | Contenido extraído o valor candidato, distinguiendo menciones contextuales de afirmaciones aplicables a la variable. No se fuerza un único valor cuando faltan reglas para elegirlo. |
| Contexto | Afirmación, negación, sospecha o interpretación indeterminada; sujeto —paciente, familiar, otra persona o no determinado—; condición histórica o temporal cuando esté documentada. Para tratamientos, distinguir prescripción, administración y antecedente. |
| Fechas | Fecha documental y fecha o periodo del hecho, si constan, con su precisión original y sin confundirlas. Si no se conocen, indicarlo. |
| Evidencias | Para PDF, archivo, página física y bloque o elemento con fragmento; para texto pegado, bloque, intervalo de posición y fragmento literal. Si intervienen varias evidencias, mantener todas las referencias relevantes. |
| Relaciones | Menciones repetidas del mismo hecho, hechos distintos y discrepancias detectadas, manteniendo sus respectivas procedencias. |
| Estado y limitaciones | Estado de evaluación e interpretación, motivo, advertencias de lectura aplicables, desenlace de búsqueda y cobertura documental efectivamente evaluada. |

La interpretación se expresa en dimensiones separadas: una mención puede ser a la vez **afirmada**, **histórica** y referida a un **familiar**. «Sospechada» no equivale a «afirmada» ni se convierte en diagnóstico confirmado.

Se proponen estos estados para el resultado en el ámbito evaluado:

| Estado | Significado |
|---|---|
| Respaldado por evidencia | Hay un valor o afirmación aplicable sustentado por documentación interpretable. Debe conservar si se trata de sospecha, antecedente o acción terapéutica; este estado no confirma un diagnóstico. |
| Negación explícita documentada | Existe una negación aplicable al dato y ámbito solicitados, con su evidencia. No se deduce de silencios ni de casillas vacías. |
| No encontrado en la documentación disponible | La búsqueda terminó sobre el contenido evaluable pertinente y no se localizó un dato, afirmación, negación o sospecha aplicable. Se justifican las exclusiones según la sección 5.5. El resultado describe la cobertura indicada y no demuestra ausencia clínica. |
| Información ambigua o insuficiente | Hay una mención relevante que no permite determinar el dato, no existe contenido evaluable o la cobertura incompleta impide determinarlo. Debe indicarse el motivo. |
| Información contradictoria | Se conservan afirmaciones aparentemente incompatibles sobre el mismo dato y ámbito, sin una regla validada que permita resolverlas. Se muestran los candidatos y evidencias discrepantes. |

Cuando hay varios hechos o periodos diferenciados, se devuelven los candidatos con sus respectivos estados y contextos. Si falta una regla temporal, se indica **selección temporal pendiente** y no se fuerza un valor único. La falta de esa regla no obliga a descartar hechos que sí estén documentados.

## 5. Comportamiento funcional

### 5.1. Selección y evidencia

1. Validar la selección y buscar información únicamente para las variables definidas. El contexto necesario puede contener otros términos, pero no genera resultados adicionales de variables no solicitadas.
2. Obtener candidatos a partir de texto o elementos documentales aportados por DOC-001. Cada afirmación y cada transformación de una mención en candidato deben poder justificarse mediante evidencia identificable.
3. Conservar el texto de las abreviaturas. Si su significado está definido inequívocamente en el contexto documental, puede utilizarse esa equivalencia conservando ambas evidencias. Una abreviatura sin resolver solo se relaciona con la variable si existe evidencia adicional. Si falta esa relación y no hay otras menciones aplicables, se conserva la abreviatura en su contexto y se aplica el criterio de ausencia de la sección 5.5. La cobertura terminológica clínica deberá validarse.
4. No generar candidatos sin procedencia. Si falta una referencia necesaria, comunicar la limitación de trazabilidad; no inventar documento, página o fragmento.

### 5.2. Interpretación contextual

- Una afirmación explícita sobre el paciente produce una afirmación documentada, sin convertirla en un diagnóstico emitido por el sistema.
- Una negación conserva el concepto negado y su alcance. Por ejemplo, «no se descarta» expresa incertidumbre, no una negación de la enfermedad.
- Las sospechas e hipótesis se conservan como tales. La mera mención de una prueba solicitada no confirma el diagnóstico investigado.
- Los antecedentes históricos se distinguen de la situación actual; un hecho pasado no se presenta como vigente sin evidencia que lo sustente.
- Las menciones sobre familiares u otras personas no se atribuyen al paciente. Si el sujeto no puede determinarse, se indica la ambigüedad.
- Una opción de formulario sin marcar no se interpreta como enfermedad presente ni como negación. Un estado de casilla indeterminado o no soportado por DOC-001 no se resuelve mediante conjeturas. Una casilla marcada solo se relaciona con su etiqueta si DOC-001 conserva esa asociación y la definición permite interpretarla; no equivale por sí sola a diagnóstico confirmado.
- «Prescrito», «administrado» y «tratamiento previo» describen situaciones distintas. Una prescripción no demuestra administración ni cumplimiento del tratamiento.
- **Decisión del equipo para la [fila 367](variables-prioritarias-redcap.md):** CLI-001 solo propone una fecha para el último seguimiento de la primera línea de quimioterapia cuando la evidencia permite vincularla a ese seguimiento. Una mención explícita basta aunque se desconozca el número total de líneas y se conserva con su cita y procedencia. La mención acredita que hubo al menos una línea, pero no autoriza a asignar `1` como total de líneas recibidas. Una fecha genérica de última consulta sin vínculo documentado con ese seguimiento no justifica una propuesta para la fila 367.

### 5.3. Contexto temporal

- Conservar separadamente la fecha del informe y las fechas de los hechos. Una fecha documental no sustituye una fecha clínica ausente.
- Mantener la precisión disponible: un año no se transforma en día y mes concretos. Las expresiones relativas se conservan y solo se vinculan a una fecha si su referencia es inequívoca; cualquier resolución debe conservar la expresión y su justificación.
- Aplicar una selección temporal únicamente si está definida para la variable. No adoptar como regla general «el informe más reciente» ni «el valor más repetido».
- Dos valores de momentos diferentes pueden reflejar evolución; no se consideran contradictorios solo por diferir. Si faltan fechas o no puede compararse su ámbito, se conserva la discrepancia y se indica esa incertidumbre.

### 5.4. Repeticiones y discrepancias

- Agrupar como menciones del mismo hecho las referencias que lo identifiquen inequívocamente, conservando todas sus evidencias. No contar menciones como acontecimientos independientes ni equiparar repetición con corroboración independiente.
- Si no puede determinarse si dos menciones describen el mismo hecho, mantener la relación como incierta; no fusionarlas ni afirmar que hubo dos acontecimientos.
- Ante afirmaciones aparentemente incompatibles para el mismo sujeto, variable y ámbito temporal, mostrar ambas, señalar la discrepancia y no seleccionar arbitrariamente una. Si no hay evidencia suficiente para establecer que comparten ámbito, indicar **posible discrepancia con ámbito incierto**.
- La ausencia de un dato en un informe no contradice por sí sola una afirmación en otro. Resolver contradicciones exige el protocolo que se acuerde con la tutora.

### 5.5. Ausencia, lectura limitada y trazabilidad

- Por variable y ámbito solicitados, identificar el contenido efectivamente examinado mediante las referencias disponibles de documento, página, bloque o región. Registrar qué partes o documentos quedaron fuera y por qué, incluidas las incidencias de DOC-001. Para una región ilegible se indica si es pertinente, si hay fundamento para considerarla ajena o si su relevancia queda indeterminada.
- Indicar si la búsqueda **terminó** sobre el contenido previsto, **se interrumpió** antes de recorrerlo, **se truncó** por un límite o **falló**. Cuando no se inició, indicar la causa. Si la interrupción, el truncamiento o el fallo dejan una respuesta parcial comprobable, conservar las evidencias independientes, la cobertura y el motivo. Si el fallo impide emitir una entrega válida, el resumen de ejecución registra la etapa fallida y las etapas dependientes quedan bloqueadas.
- Usar **no encontrado en la documentación disponible** únicamente si se acredita el fin de la búsqueda sobre contenido evaluable pertinente y no hay mención aplicable. Una lista vacía de menciones no acredita la finalización. Una región no evaluada de relevancia justificada como ajena a la variable no impide ese estado. Si la región es pertinente o su relevancia no puede establecerse, y ello impide determinar el resultado, comunicar **información ambigua o insuficiente** con el motivo. Conservar cualquier candidato sustentado por evidencia legible e independiente junto con la limitación de cobertura.
- Si solo hay menciones familiares u opciones sin seleccionar, conservar su contexto y aplicar el criterio de ausencia anterior para el dato del paciente. Si la selección de una opción es indeterminada, comunicar información insuficiente para ese elemento.
- Cada candidato, negación o discrepancia debe remitir a sus evidencias y advertencias de DOC-001. Los estados sin candidato deben expresar el motivo y la cobertura, sin inventar un fragmento probatorio de la ausencia.
- Una conclusión que combine un valor, una fecha o una explicación de bloques distintos debe conservar las referencias que justifican cada parte. La arquitectura y el ADR de formato intermedio describen la propuesta técnica de intercambio.

**Incremento propuesto a partir de #87, no implementado:** evaluar la suficiencia de evidencia por variable, paciente declarado, episodio y hecho antes de convertir una dificultad de lectura en una revisión adicional. Una fuente legible que documenta una actuación realizada puede respaldar su categoría aunque otra hoja del mismo episodio sea difícil; una actuación prevista no basta para afirmar que se realizó. Una incidencia OCR en una imagen accesoria no debería degradar todas las variables sin comprobar su pertinencia. Si una etiqueta pertinente carece de valor recuperado y no existe otra fuente suficiente, conservar la limitación localizada para REV-001. Si una nota posterior puede cambiar el ámbito temporal, conservar ambas fuentes. Este diseño requiere reglas clínicas validadas y no infiere identidad entre documentos por proximidad en un PDF.

### Aceptación de propuestas asistidas

Con el perfil asistido v2, una selección mixta de campos de catálogo, incluidas las siete filas de #101, usa una solicitud de propuestas por variable en PDF, texto pegado y colecciones. Cada alias se valida respecto a los bloques de esa solicitud. Una pista de nota pegada localiza el bloque y deja la cobertura sin acreditar. Una respuesta vacía no establece ausencia clínica. Los criterios de respaldo por variable se expresan en el catálogo. Las citas de los recorridos estrictos siguen requiriendo cotejo literal y procedencia. Revisión y evaluación del lote 101

### Extracción sobre una colección

El motor recibe un inventario conjunto ordenado por fuente. Para CLI-001 de colección `1.3`, el adaptador conserva la agrupación de páginas y de notas y restaura cada alias de la solicitud a una referencia nativa discriminada. Se aplica una sola estrategia asistida por variable, coordinada con Lucas. La pista asistida conserva el valor y sus bloques de origen sin atribuirles cobertura conocida, cita ni ausencia clínica. En el primer corte el exceso de presupuesto documental impide generar. El segundo incorpora selección determinista por rondas con prefijos continuos y comunica bloques disponibles, enviados y omitidos. Solo se registra examen cuando el intercambio lo acredita. H2–H5 comprueban estas distinciones. [Integración y presupuesto](../docs/investigacion-ingesta-hibrida.md#4-integración-con-la-extracción-asistida)

## 6. Restricciones y supuestos

### Requisitos y contexto conocidos

- La entrada corresponde a un único paciente y el contenido documental procede de DOC-001, con sus límites de recuperación.
- Existen repeticiones, fechas distintas, negaciones, sospechas, antecedentes, tratamientos, resultados de pruebas, abreviaturas y formularios con opciones que pueden no corresponder al paciente.
- Hay información contradictoria o insuficiente. No se dispone de un protocolo validado por Ceres para resolver contradicciones o elegir el momento temporal de cada variable.
- Ceres ha priorizado los campos marcados del libro de códigos; el [inventario](variables-prioritarias-redcap.md) registra las 75 filas de entrada con resaltado claro y separa dependencias y marcas dudosas. Esto no establece todavía la definición clínica ni la cobertura implementada o evaluada.

La inspección detectó páginas con texto extraíble idéntico que incluían varias expresiones de fecha, además de contenido en francés. Las repeticiones y las fechas por sí solas dejan indeterminada la relación entre episodios. La inspección fue estructural y no acredita la interpretación de todos los fenómenos descritos. [Observaciones de DOC-001](ingesta-documentos.md#observaciones-de-la-inspección-documental)

### Propuestas del equipo

- Selección explícita de variables, candidatos con dimensiones contextuales separadas y los estados de interpretación definidos en esta spec.
- Conservación de alternativas y selección temporal pendiente cuando no hay criterios acordados para obtener un único valor.
- Agrupación de repeticiones inequívocas sin perder evidencias ni convertirlas en una regla de prioridad.
- Los criterios de aceptación siguientes verifican este contrato propuesto; no constituyen un protocolo clínico aprobado ni umbrales de calidad para historias reales.

### Supuestos de funcionamiento

- La selección aportada permite identificar al menos las variables que sí estén suficientemente definidas. Su configuración concreta no está decidida.
- DOC-001 entrega conjuntamente contenido, referencias y limitaciones, sin que se presuponga que su lectura o detección de incidencias sea perfecta.
- No se presupone un conjunto clínico etiquetado ni una capacidad universal para interpretar menciones. Las referencias de los escenarios sintéticos se definen expresamente para su futura verificación.

### Restricciones de tratamiento y tecnología

No se utilizarán historias clínicas reales ni fragmentos de pacientes en esta documentación o sus ejemplos de aceptación. Las evidencias descritas para el funcionamiento real son información sanitaria y su acceso, conservación, revisión y tratamiento deben acordarse con la entidad; esta spec no autoriza su publicación en el repositorio ni el envío a servicios externos.

Las pruebas de futuros adaptadores usan dobles sin red. Cualquier ensayo de inferencia externa requiere autorización y procedencia sintética positiva y verificable. Una ruta externa a `data/` o una etiqueta del cliente no acreditan el origen. Los modelos y umbrales de rendimiento siguen pendientes. Investigación de LLM La validación clínica y la definición de un conjunto de referencia quedan pendientes.

## 7. Criterios de aceptación

Los escenarios usan contenido **completamente sintético**, ya preparado como salida de DOC-001; no dependen de ejecutar la lectura de PDF para comprobar CLI-001. «Afección Alfa», «afección Delta», «fármaco Beta» y «marcador Gamma» son denominaciones ficticias sin reglas médicas implícitas. No representan variables aprobadas para el estudio ni campos de REDCap.

Cada bloque de PDF cuenta con referencia de archivo, página y fragmento o elemento; un bloque pegado cuenta con referencia e intervalo de posición. Salvo indicación contraria, está legible, no tiene advertencias y se refiere al paciente. Cuando el escenario exige «no encontrado», la búsqueda debe completarse sobre el contenido evaluable pertinente. Cada escenario solicita solo las variables indicadas, cuya definición se limita a la afirmación documental expresada y a su contexto. Las fechas de los ejemplos son sintéticas. Los resultados se comprueban por su contenido y referencias, sin imponer un formato de serialización.

En escenarios inequívocos se exigen los valores, estados y contextos indicados: devolver siempre «desconocido» o «información insuficiente» no permite superar estos criterios. Los estados mencionados son los definidos en la sección 4.

| Identificador | Entrada y selección sintéticas | Resultado observable exigido |
|---|---|---|
| `CLI-001-CA01` | D1, página 1: «Diagnóstico confirmado de afección Alfa en el paciente». Se solicita la afirmación diagnóstica documentada de Alfa. | Candidato «afección Alfa», afirmado y referido al paciente, respaldado por evidencia en D1/página 1. No se devuelve solo desconocido ni se presenta como diagnóstico emitido por el sistema. |
| `CLI-001-CA02` | D1, página 1: «El paciente no presenta afección Alfa». Se solicita la presencia documentada de Alfa en ese contexto. | Negación explícita documentada de Alfa, con la frase como evidencia; no se produce un candidato afirmativo. |
| `CLI-001-CA03` | Dos entradas independientes: «Sospecha de afección Alfa; pendiente de estudio» y «No se descarta afección Alfa». Se solicita la afirmación diagnóstica documentada de Alfa. | En ambas se conserva Alfa como sospecha o hipótesis respaldada por la mención, sin diagnóstico confirmado ni negación explícita. |
| `CLI-001-CA04` | D1: «Antecedente de afección Alfa en 2019. En la valoración de 2026 no presenta afección Alfa». Se solicita Alfa con sus contextos temporales. | Se conserva una afirmación histórica en 2019 y una negación explícita en la valoración de 2026, con sus evidencias. No se fusionan en un único valor ni se declaran contradictorias solo por corresponder a estados distintos en el tiempo. |
| `CLI-001-CA05` | D1: «Antecedentes familiares: la madre presenta afección Alfa». Se solicita la presencia documentada de Alfa en el paciente. | La mención se atribuye a un familiar, no al paciente. Para el paciente se indica no encontrado en la documentación disponible; no se informa una negación documentada. Se conserva la referencia que explica la exclusión. |
| `CLI-001-CA06` | DOC-001 aporta la etiqueta «afección Alfa» asociada inequívocamente a una casilla sin marcar, sin otras menciones. Se solicita Alfa en el paciente. | La opción queda identificada como no seleccionada; no se genera presencia ni negación clínica. El resultado para Alfa es no encontrado en la documentación disponible, con el contexto de formulario. |
| `CLI-001-CA07` | La etiqueta «afección Alfa» tiene una casilla de estado indeterminado y advertencia de DOC-001 de lectura no soportada. Se solicita Alfa. | Información ambigua o insuficiente para esa opción, conservando la advertencia y la referencia. No se deduce marcada, sin marcar, presencia o ausencia clínica. |
| `CLI-001-CA08` | D1, página 1, y D2, página 3, contienen «El 12 de febrero de 2025 se administró una dosis de fármaco Beta»; D2 añade «Se reproduce el mismo episodio descrito en D1». Se solicitan las administraciones documentadas de Beta. | Se representa un único hecho con dos menciones y ambas referencias, conservando su fecha. No se informa que hubo dos administraciones ni que la repetición demuestra una corroboración independiente. |
| `CLI-001-CA09` | D1: «En la valoración del 3 de marzo de 2026 se confirma afección Alfa». D2: «En la valoración del 3 de marzo de 2026 se descarta afección Alfa». Se solicita Alfa en esa misma valoración, sin regla de prioridad. | Información contradictoria, con la afirmación, la negación, la fecha común y ambas evidencias. No se elige una fuente ni se convierte la discrepancia en un simple no encontrado. |
| `CLI-001-CA10` | Informe fechado el 10 de junio de 2026: «Diagnóstico de afección Alfa realizado el 4 de abril de 2021». Se solicita el diagnóstico documentado y su fecha. | Se recupera Alfa y se distingue fecha del documento —10 de junio de 2026— de fecha del hecho —4 de abril de 2021—. No se infiere que el diagnóstico ocurrió en 2026 ni que su estado siga vigente. |
| `CLI-001-CA11` | D1: «El 1 de mayo de 2024, marcador Gamma: 5 unidades». D2: «El 1 de mayo de 2025, marcador Gamma: 8 unidades». Se solicita Gamma sin regla temporal. | Se conservan los valores 5 y 8, sus unidades, fechas y referencias, con selección temporal pendiente. No se elige automáticamente 8 ni se considera contradicción la diferencia entre fechas. |
| `CLI-001-CA12` | Mismo contenido que CA11; la definición solicitada exige el valor de Gamma documentado el 1 de mayo de 2024. | Candidato 5 unidades, asociado a esa fecha y a D1, por aplicación explícita del ámbito solicitado. No se sustituye por el valor del informe posterior. |
| `CLI-001-CA13` | Dos entradas: una contiene solo «Marcador Gamma: 5 unidades» y otra «Se descarta afección Alfa». En ambas se solicita Alfa. | En la primera: no encontrado en la documentación disponible y ningún negativo clínico. En la segunda: negación explícita documentada con su evidencia. Los resultados no se equiparan. |
| `CLI-001-CA14` | D1, página 1, legible: «Diagnóstico confirmado de afección Alfa». Página 2 sin texto recuperado por un error de DOC-001. Se solicita Alfa. | Se conserva el candidato afirmado de la página 1 y su evidencia, junto con la limitación de cobertura de la página 2. No se descarta el dato legible ni se declara revisado el contenido de la página fallida. |
| `CLI-001-CA15` | Dos entradas: una solo contiene páginas sin texto recuperado por errores de DOC-001; otra contiene «Marcador Gamma: [región ilegible] unidades», con advertencia localizada. Se solicita Gamma. | En ambas, información ambigua o insuficiente con el motivo y las referencias disponibles. En la segunda no se inventa un valor numérico; en ninguna se devuelve una negación clínica ni un resultado de búsqueda sin advertencias. |
| `CLI-001-CA16` | D1, página 2, bloque B1: «Diagnóstico confirmado de afección Alfa. Fecha del diagnóstico indicada en D2». D2, página 4, bloque B2: «Fecha del diagnóstico de afección Alfa: 6 de julio de 2020». Se solicita diagnóstico y fecha. | Candidato Alfa con fecha 6 de julio de 2020. La afirmación remite a D1/página 2/B1 y la fecha a D2/página 4/B2; la conclusión conserva ambas evidencias y no atribuye la fecha a un fragmento que no la contiene. |
| `CLI-001-CA17` | D1: «Diagnóstico confirmado de afección Alfa y afección Delta. Marcador Gamma: 5 unidades». Se solicita exclusivamente Alfa. | Hay resultado para Alfa con su evidencia y no se crean resultados de variables Delta o Gamma. El fragmento de evidencia puede conservar el contexto original sin convertirlo en extracciones adicionales. |
| `CLI-001-CA18` | D1 contiene tres bloques: «Se prescribe fármaco Beta el 1 de enero de 2025»; «Se administra fármaco Beta el 2 de enero de 2025»; «Antecedente de tratamiento con fármaco Beta en 2020». Se solicitan las menciones de tratamiento con Beta y sus contextos. | Se distinguen prescripción, administración y antecedente, con sus fechas y evidencias. No se informa que la prescripción demuestra administración ni que el antecedente implica tratamiento actual. |
| `CLI-001-CA19` | Dos entradas: una contiene únicamente «AX consta en antecedentes», sin definir AX ni relacionarla con Alfa; otra contiene «En este informe, AX significa afección Alfa» y «Diagnóstico confirmado de AX». Se solicita Alfa. | En la primera se conserva AX como abreviatura sin resolver, con su contexto y procedencia, y se devuelve no encontrado en la documentación disponible para Alfa, sin atribuirle presencia, negación ni ambigüedad por esa sola mención. En la segunda se recupera Alfa como afirmación, conservando tanto la definición de AX como la mención diagnóstica. |
| `CLI-001-CA20` | D1: «En 2025 se registró afección Alfa». D2: «En 2026 se registró afección Alfa». No se indica si describen un hecho persistente o episodios distintos. Se solicitan hechos documentados de Alfa. | Se conservan ambas menciones y fechas con relación incierta. No se afirma que hubo dos episodios ni se fusionan como un único acontecimiento demostrado. |
| `CLI-001-CA21` | Tres solicitudes: selección vacía; variable con solo una referencia sin definición interpretable; selección de esa variable junto con Alfa bien definida y el texto de CA01. | La primera entrega cero resultados y el aviso. La segunda entrega un resultado no evaluable por definición insuficiente, con su motivo. La tercera conserva ese resultado y devuelve además el candidato afirmado de Alfa. |
| `CLI-001-CA22` | Se solicita Alfa bien definida. DOC-001 comunica, en dos ejecuciones independientes, entrada no admitida y entrada admitida sin contenido utilizable. | En la primera, el resumen de ejecución comunica el bloqueo de CLI-001 y el motivo del rechazo. No hay entrega clínica. En la segunda hay una entrega clínica válida que contiene Alfa como información insuficiente por falta de contenido evaluable. |
| `CLI-001-CA23` | Se solicita Alfa. D1/página 1 está legible y contiene solo Gamma. En D1/página 2 se fuerza un corte de la búsqueda antes de examinar un bloque legible de relevancia sin determinar. Se prueba una interrupción y, por separado, un truncamiento por límite. | Se indica el desenlace correspondiente y la cobertura examinada. Se registra D1/página 2 como no evaluada, con su motivo, y Alfa queda en información insuficiente. Una lista vacía de menciones no produce «no encontrado». |
| `CLI-001-CA24` | Se solicita Alfa. D1/página 1 contiene solo Gamma. En D1/página 2 la etiqueta legible «Resultado de la prueba Épsilon» identifica inequívocamente el ámbito de una región ilegible. En una segunda ejecución se retira esa etiqueta, sin otra evidencia de qué contiene la región. La búsqueda examina todo el contenido legible en ambas. | En ambas se registra la región no evaluada y la incidencia de lectura. Con la etiqueta, se justifica que la región es ajena a Alfa y se devuelve «no encontrado» con cobertura explícita. Sin la etiqueta, la relevancia de la región queda indeterminada y Alfa se devuelve como información insuficiente. |
| `CLI-001-CA25` | DOC-001 entrega un PDF procesado y legible. La solicitud carece de selección de variables. | El resumen comunica bloqueo por configuración incompleta y no hay entrega clínica. Este resultado se distingue de la entrega válida con cero resultados de CA21. |
| `CLI-001-CA26` | Entrada de solo texto pegado T1: «Alfa descartada» en el intervalo [0:15], con extremo final excluido. Se solicita Alfa en el paciente; se aporta la declaración de un único paciente. | Se entrega negación explícita documentada, con cita literal que resuelve a T1[0:15]. La evidencia muestra bloque, posición y fragmento; no inventa archivo ni página. |
| `CLI-001-CA27` | Bloque sintético D1/página 1/B1: «Último seguimiento de la primera línea de FOLFOX el 12/05/2024». Se solicita la fecha del último seguimiento de la primera línea; no consta el número total de líneas. | Se entrega la fecha candidata 12/05/2024 atribuida a ese seguimiento, con la cita literal y D1/página 1/B1. Se puede afirmar que hubo al menos una línea; no se informa que el total de líneas recibidas sea 1. |
| `CLI-001-CA28` | Bloque sintético D1/página 1/B1: «Última consulta el 12/05/2024», sin información que la vincule con el seguimiento de la primera línea de quimioterapia. Se solicita la fecha del último seguimiento de la primera línea. | No se propone 12/05/2024 como fecha candidata para la fila 367. Se conserva la mención como contexto con D1/página 1/B1 y estado de información ambigua o insuficiente por falta de vínculo documentado con ese seguimiento, sin deducir el total de líneas. |
| `CLI-001-CA29` | Un cliente doble recibe una variable categórica y devuelve una negación documentada, una respuesta con una mención válida y otra fuera del esquema, o una abstención para un campo con solo opciones reservadas. | La negación conserva polaridad y cita. La respuesta parcial conserva la mención válida y comunica búsqueda incompleta por formato. El campo con solo opciones reservadas admite `null` y conserva los criterios de contexto. |

El adaptador proyecta `clinical_scope`, `prefix` y `context_prefix` como criterios de extracción. Los alias afirmativos de diccionarios históricos pueden aportar pistas textuales sin códigos cuando falta un alcance clínico explícito. Estas pistas son orientativas. Para la fila 342, el alcance define el tratamiento del tumor efectivamente realizado y deja planes, prescripciones y actuaciones programadas sin evidencia de realización como contexto, conforme a CA18.

La respuesta categórica usa exactamente una etiqueta ordinaria de `options` cuando aporta un valor con polaridad distinta de negada. Una negación documentada usa un texto de `negated_options` o `null`, con su propia evidencia. El adaptador obtiene esa lista de las correspondencias negativas expresas y, para una selección múltiple, de las etiquetas ordinarias de las casillas. Cada opción documentada tiene su propia mención. `null` conserva la abstención y el contexto, incluso cuando todas las opciones son reservadas.

Una mención que incumple el formato categórico se descarta junto con sus relaciones dependientes. El adaptador conserva las demás menciones y la cobertura declarada, marca como interrumpida una búsqueda que se declaró terminada y comunica información insuficiente por formato. Las menciones conservadas siguen sujetas a la verificación de citas y referencias de CLI-001.

En la modalidad textual, CA26 y CA30 se comprueban también con una cita única, otra repetida y otra cuyo intervalo explícito es incorrecto. Si la misma afirmación figura para un familiar y para el paciente, la posición puede ser válida en ambos pasajes. Solo el pasaje del paciente respalda su candidato. La búsqueda truncada conserva el diagnóstico de cobertura sin deducir ausencia. [Casos T03, T04, T08 y T09](../docs/investigacion-texto-pegado.md#7-aceptación-y-regresión)

Estos criterios verifican resultados concretos en escenarios controlados. No acreditan por sí solos cobertura clínica, interpretación completa de formularios ni calidad suficiente sobre documentación real. En particular, CA06 y CA07 comprueban el uso del estado de casilla que entrega DOC-001, no su reconocimiento visual.

La evaluación posterior requiere un conjunto de referencia autorizado, definiciones clínicas y temporales validadas y criterios de anotación. Las métricas y los umbrales de precisión, exhaustividad u otras medidas se acordarán con la tutora; no se establecen valores arbitrarios en esta spec.

## 8. Cuestiones abiertas

La lista distingue decisiones pendientes, sin afirmar que todas hayan sido consultadas ni atribuir a Ceres respuestas todavía no recibidas.

- **Variables prioritarias:** definiciones clínicas, sujeto de interés, correspondencias y forma de facilitar al sistema la [selección de Ceres](variables-prioritarias-redcap.md); cobertura implementada y evaluada cuando existan.
- **Ámbito temporal:** momento o periodo que corresponde a cada variable y reglas para distinguir antecedentes, persistencia y episodios independientes.
- **Discrepancias:** protocolo para comparar fuentes, resolver contradicciones y expresar resultados pendientes de revisión.
- **Cobertura contextual y terminológica:** idiomas, abreviaturas, tratamientos y capacidad imprescindible de interpretación de formularios, condicionada por la salida de DOC-001.
- **Evaluación:** vinculación de las tres fichas ProyectoPGx con sus documentos de origen y verificación de sus valores, construcción de un conjunto etiquetado autorizado, criterios de anotación, métricas y umbrales de aceptación.
- **Revisión y tratamiento de resultados:** intervención humana, responsables de validar candidatos, acceso a evidencias y condiciones de almacenamiento y procesamiento de información sanitaria.
- **Relación con RCP-001:** el contrato funcional describe los estados y evidencias que conserva RCP-001. Quedan por acordar las correspondencias, los códigos y las reglas de incorporación del estudio.


### Validación individual de propuestas

Para `CLI-001 1.2`, cada cobertura usa identificadores de bloques textuales emitidos en la entrada vigente. La evidencia publicada exige un intervalo validado sobre el original. El motor propone una cita literal contextualizada. Una coincidencia única permite calcular automáticamente su intervalo. Una cita inexistente se rechaza y una repetida exige extremos correctos o un fragmento contextual único. Un intervalo explícito incorrecto se rechaza aunque exista otra posición posible. Cotejar sujeto, hecho y fecha es una comprobación distinta de localizar la cita.

Una entrada documental válida puede exceder el presupuesto de inferencia. Comunicar el motivo sin recortar contenido y aplicar los criterios de búsqueda incompleta o fallida cuando corresponda. Para texto pegado se usa el recorrido local de entradas propias. [Incremento aprobado](../docs/investigacion-texto-pegado.md)

Para PDF, el esquema de inferencia por bloques exige `documento_id`, `pagina` y `elemento_id` en cobertura y evidencias. La solicitud delimita las referencias admisibles y sus textos. Cada referencia de cobertura corresponde a un bloque enviado y figura solo como completo o parcial. La evidencia debe referirse a un bloque examinado, citar su texto literalmente y sustentar la mención y, si se declara, la fecha del hecho. Los extremos de cada relación son menciones existentes y distintas de la misma variable.

- **CLI-001-CA30.** Si una propuesta incluye una región inventada, una referencia fuera de cobertura, una cita incompatible, evidencia insuficiente o una relación inválida, se identifica el rechazo con un código estable. Se conservan las partes verificadas y el campo queda con información ambigua o insuficiente. La búsqueda queda incompleta si conserva cobertura verificable, o fallida si carece de ella.
- **CLI-001-CA31.** En una selección de tres variables, dos propuestas respaldadas y una rechazada producen una entrega con las tres variables. Las dos verificadas conservan sus evidencias y la tercera queda sin valor preparado. Una identidad repetida, ausente o incompatible en el lote impide emitir la entrega clínica. CLI-001 valida la entrega completa antes de preparar.

- **CLI-001-CA32.** Una definición puede declarar el tipo del valor y su unidad esperada. Para una magnitud numérica con dos observaciones fechadas, cada candidato conserva el valor y la unidad documentada, su fecha con la precisión disponible y su evidencia literal. Un ámbito explícito limita la selección candidata a la observación aplicable. La fecha del documento se conserva aparte. Una búsqueda completa sin respaldo admite menciones vacías o atributos nulos cuando corresponda.

- **CLI-001-CA33.** En el catálogo experimental asistido v2, un PDF sintético documenta FOLFOX administrado para un tumor de colon y un alta oncológica del proceso tumoral fechada el 21/06/2025 y atribuida a la primera línea. Con 342 y 367 seleccionadas, el doble devuelve Quimioterapia y 21/06/2025 como pistas revisables con bloques de origen. Sus solicitudes emplean las definiciones experimentales y las instrucciones v2. Si el tratamiento solo estaba previsto o la fecha del proceso carece de correspondencia con la columna, el doble se abstiene y el original sigue disponible. El piloto histórico conserva CA27–28.
  Los perfiles v1 y v2 aplican los criterios optimizados por identificador, también con referencias alternativas válidas para 309, 342 y 367. En v2, las parejas `tipo_de_tratamiento1` con `cu04/144/fila-342/definicion` y `fecha_ultimo_seguimiento_l` con `cu04/144/fila-367/definicion` usan los criterios declarados en el catálogo.
