# RCP-001 — Estructuración y preparación de resultados compatibles con REDCap

## 1. Identificación y propósito

| Referencia | Descripción |
|---|---|
| Identificador | `RCP-001` |
| Proyecto | CU-04 — Extracción y estructuración de información clínica para REDCap |
| Propósito | Relacionar los candidatos clínicos con los campos seleccionados del estudio, validar su correspondencia, tipos y códigos y preparar resultados para su eventual incorporación a REDCap. |
| Entrada clínica | Resultados de [CLI-001](extraccion-datos-clinicos.md), con sus estados, contextos y evidencias procedentes de [DOC-001](ingesta-documentos.md). |
| Resultado inicial propuesto | Representación intermedia con valores preparados, incidencias y decisiones de incorporación pendientes. |
| Marco de alcance | [README del proyecto](../README.md) |
| Referencia de evaluación | [Entrega 1](https://github.com/usc-gria/piia2-26/blob/main/evaluacion/entrega-1.md) |

Esta spec define la **propuesta funcional del equipo**. Las obligaciones descritas no constituyen decisiones ya confirmadas por Ceres Fernández Rozadilla. «Compatible» significa conforme a las definiciones y reglas suministradas para los campos seleccionados; no acredita por sí solo validez clínica, aprobación humana ni aceptación por una operación real de importación.

El [inventario prioritario](variables-prioritarias-redcap.md) recoge campos y condiciones impresas. El piloto prepara tres campos sintéticos y deja pendiente la incorporación. La preparación experimental admite tipos adicionales y condiciones trivaluadas. La gramática implementada admite conjunciones y selección múltiple, y deja sin evaluar las expresiones no soportadas. Las correspondencias clínicas y reglas de incorporación del estudio requieren validación. [Configuración por lotes](../docs/extension-lotes.md)

RCP-001 termina al preparar y validar localmente los resultados. La decisión humana se registra en [REV-001](revision-resultados.md) y la generación del CSV de destino o la escritura autorizada corresponden a [INC-001](incorporacion-redcap.md), ambas specs de aplicación. La revisión humana previa por cualquiera de los canales de INC-001 es obligatoria por decisión de diseño.

## 2. Motivación y problema que resuelve

Los candidatos clínicos no son todavía valores listos para un estudio: deben relacionarse con campos concretos, categorías codificadas, formatos y dependencias. Transcribirlos sin esas comprobaciones puede perder contexto o convertir una ausencia documental en una respuesta negativa.

RCP-001 busca reducir la transcripción y codificación manual, conservando las evidencias y señalando lo que no puede prepararse sin una decisión adicional. Su responsabilidad es validar la representación de resultados ya interpretados por CLI-001; no volver a interpretar la historia clínica.

## 3. Alcance funcional

**Incluido en la propuesta:**

- Trabajar con una selección explícita de campos y las definiciones aplicables del libro de códigos.
- Aplicar correspondencias explícitas entre resultados clínicos y campos, considerando concepto, sujeto, contexto y ámbito temporal.
- Validar texto, números, fechas, valores binarios, categorías y selecciones múltiples, usando los códigos definidos cuando corresponda.
- Considerar dependencias conocidas, campos calculados y descriptivos, distinguiendo preparación de valores de inclusión en una incorporación posterior.
- Conservar estados clínicos, trazabilidad e incidencias en una representación intermedia.

**Fuera del alcance:**

- Cambiar la selección priorizada por Ceres, inventar definiciones o deducir correspondencias únicamente por semejanza de nombres.
- Recuperar documentación original, reinterpretar evidencias, resolver contradicciones clínicas o elegir candidatos sin reglas acordadas.
- Recalcular automáticamente campos calculados como si fueran entradas clínicas ordinarias.
- Crear campos en REDCap, acceder a su base de datos, escribir registros o imponer una integración mediante API.
- Fijar CSV, JSON u otro formato de salida definitivo, ni reglas de creación, actualización o sobrescritura de registros.

## 4. Entradas y resultados esperados

En la modalidad de texto pegado se conservan los resultados clínicos de `CLI-001 1.2` y los orígenes verificables por bloque e intervalo, incluidas las opciones con evidencia propia. La preparación textual usa `1.1` o `2.1` según la familia de reglas de preparación. REV recibe valores, estados y evidencia para revisión local. El servidor veta CSV y REDCap para esta modalidad, también tras una corrección humana. [Incremento aprobado](../docs/investigacion-texto-pegado.md)

### Entradas

1. **Entrega válida de CLI-001 de un único paciente:** variables solicitadas, candidatos, estados de evaluación e interpretación, sujeto, fechas, ámbito temporal, relaciones entre menciones, evidencias, cobertura y limitaciones de DOC-001.
2. **Selección de campos del estudio y diccionario aplicable:** identificadores internos, etiquetas, tipos, opciones y códigos, validaciones, dependencias y naturaleza de los campos calculados o descriptivos. Debe poder identificarse qué versión o referencia documental se ha utilizado, sin imponer un mecanismo técnico de versionado.
3. **Reglas de correspondencia y del estudio:** relación entre cada variable clínica y campo, contextos admitidos, transformaciones permitidas, tratamiento de estados sin valor y condiciones conocidas de incorporación. Estas reglas no se consideran disponibles ni aprobadas por defecto.

Primero se comprueba que exista una entrega clínica válida. Si no existe, RCP-001 queda bloqueado y el resumen de ejecución comunica el motivo, con las referencias de los campos afectados si se conocen. Esto incluye el rechazo general de DOC-001 que bloquea a CLI-001. El resumen no genera estados de preparación ni asignaciones.

Con entrega clínica válida, una selección de campos ausente bloquea RCP-001 por configuración incompleta. Una selección presente pero vacía produce una entrega válida con cero campos y un aviso, aunque falte el diccionario. Con una selección no vacía y sin diccionario, se devuelve un resultado **pendiente de resolución o revisión** por campo seleccionado, con el motivo y sin valor preparado. Si solo falta la definición de un campo, su correspondencia o el resultado clínico que necesita, se informa por campo y se continúa con los que sí puedan evaluarse.

### Representación intermedia

Cuando RCP-001 emite una entrega válida, cada campo solicitado figura en ella, incluso si es desconocido, no admite entrada o carece de valor. Los campos no seleccionados no generan asignaciones de destino. La salida debe ofrecer:

| Información | Contenido necesario |
|---|---|
| Definición aplicada | Identificador de campo, referencia del diccionario, marcas de obligatoriedad si constan, regla de correspondencia y validaciones utilizadas, o motivo por el que no están disponibles. |
| Valor preparado | Valor o códigos internos conformes a la definición, cuando pueda obtenerse una asignación justificada. Un candidato original incompatible puede conservarse para revisión, identificado como tal y separado del valor preparado. |
| Estado de preparación | Preparado y validado; sin dato para preparar; incompatible; pendiente de resolución o revisión; o no es campo de entrada. |
| Contexto clínico | Estado recibido de CLI-001, sujeto, fechas, sospecha o afirmación, selección temporal pendiente y limitaciones de cobertura. La codificación no elimina estos datos. |
| Trazabilidad | Resultado y mención de CLI-001 que originan la asignación, evidencias con referencias de DOC-001 y reglas o transformaciones aplicadas. En selección múltiple, estos vínculos se conservan para cada opción y su código. |
| Dependencias | Condiciones evaluadas, resultado —cumplida, incumplida o no evaluable— y valores o estados utilizados para evaluarlas. La aplicabilidad se distingue como «aplica», «no aplica» o «pendiente de determinar» cuando la condición lo permite. |
| Incorporación propuesta | Proponible según las reglas suministradas, excluida por una regla explícita o pendiente de decidir, con su motivo. Se distingue una regla aplicable pero ausente de una regla que no resulta aplicable según la configuración suministrada. No equivale a importación ejecutada ni a aprobación humana. |
| Incidencias | Errores de definición, correspondencia, validación o trazabilidad y advertencias que requieran resolución. |

Los estados de preparación se distinguen de los estados clínicos: **sin dato para preparar** puede conservar «no encontrado» de CLI-001; **pendiente de resolución o revisión** conserva la ambigüedad, contradicción o selección temporal pendiente que lo motiva. **Incompatible** identifica un valor o código que incumple una regla suministrada. Un campo desconocido queda pendiente por definición ausente, sin inventar su tipo.

**Propuesta del equipo ante ausencias:** «no consta tras una búsqueda completa», «negación documentada», «no aplica» y «pendiente de revisión» se conservan como situaciones distintas. «No aplica» exige una condición evaluada; si falta el dato necesario para evaluarla, la aplicabilidad queda pendiente de determinar. La ausencia de mención no justifica asignar «No». Ceres comentó que REDCap tiene campos ampliables, sin concretar el destino de un dato ausente.

La trazabilidad, los estados internos y las incidencias son metadatos de la representación intermedia. No se convierten en campos de REDCap ni se proponen como asignaciones si esos campos no existen y no han sido seleccionados. La representación permite identificar los valores validados y las exclusiones, pero su adaptación a un mecanismo real de incorporación queda pendiente.

## 5. Comportamiento funcional

### 5.1. Selección y correspondencia

1. Comprobar que cada campo solicitado existe y tiene definición suficiente. Una etiqueta sin tipo o sin opciones necesarias no permite inventar su configuración.
2. Asociar los candidatos utilizando una regla explícita compatible con la definición clínica del campo. La similitud entre etiquetas o identificadores no basta; un antecedente familiar, una sospecha o una prescripción no se convierte en un dato de otro sujeto o contexto.
3. Si falta una correspondencia inequívoca, conservar los candidatos con una incidencia de correspondencia pendiente y no asignar un valor de destino.
4. Si un campo necesita datos no solicitados o no aportados por CLI-001, informar de la dependencia sin ampliar automáticamente la extracción ni incluir nuevos campos.
5. No deducir el tipo a partir de la etiqueta. En el libro consultado las fechas y números pueden ser campos `text` con validación, y un campo que parece numérico puede estar definido solo como `text`. Los campos de identificación o estado del formulario requieren una fuente y correspondencia propias; no se rellenan por el mero éxito de la extracción.

**Decisión del equipo para la [fila 367](variables-prioritarias-redcap.md):** `fecha_ultimo_seguimiento_l` solo recibe una fecha propuesta si la evidencia clínica permite atribuirla al último seguimiento de la primera línea de quimioterapia. Puede proponerse aunque el número total de líneas sea desconocido; esa evidencia no autoriza a preparar `lineas_de_quimioterapia_re = 1`. Este criterio de correspondencia se evalúa aparte de la visibilidad: la fila 367 conserva «sin condición visible en el escaneo» y no recibe R4 por analogía.

### 5.2. Tipos, códigos y transformaciones

| Tipo o restricción | Comportamiento propuesto |
|---|---|
| Texto | Conservar el contenido que la regla permita transferir y comprobar las restricciones expresas, como longitud. No truncar ni sustituir contenido para superar una validación sin regla autorizada. |
| Numérico | Verificar que el valor es numérico y respeta unidad, precisión y límites definidos. No redondear, recortar al límite ni convertir unidades sin una regla explícita. |
| Fecha | Comprobar la fecha de calendario y la precisión y representación exigidas. No completar día o mes ausentes ni sustituir la fecha del hecho por la del informe. |
| Binario | Aplicar los códigos definidos para la afirmación o negación pertinente. No suponer que sus códigos son siempre 1 y 0 ni que un campo vacío significa «No». |
| Categórico | Utilizar el código interno de la opción que corresponda al significado del candidato y a las reglas del estudio. Una etiqueta parecida o un código válido de otro campo no bastan. |
| Selección múltiple | Vincular cada opción preparada y su código con los resultados, menciones, evidencias y correspondencia que la sustentan. Las demás opciones quedan indeterminadas. La incorporación de una selección parcial requiere una regla expresa. |

Una transformación meramente representacional solo se aplica si está definida y no cambia el significado clínico; deben conservarse su regla y el candidato de origen. Si el código propuesto no está definido para ese campo, un valor excede el rango o el tipo no es admitido, señalar la incompatibilidad y no ofrecer ese dato como valor validado.

Conservar también las marcas de obligatoriedad que aparezcan en la definición. Su efecto en la preparación o incorporación debe establecerse mediante la regla aplicable; una marca `Required` no permite deducir por sí sola el comportamiento de una importación. Si falta un valor exigido por una regla acordada, comunicar la incidencia sin inventarlo.

### 5.3. Estados clínicos e incertidumbre

- Un valor respaldado por evidencia solo se prepara cuando su contexto cumple la definición del campo; el estado «respaldado» de CLI-001 también puede corresponder a una sospecha o antecedente.
- Una negación explícita se codifica como respuesta negativa únicamente cuando es aplicable al sujeto, dato y ámbito temporal del campo y existe una regla de correspondencia.
- «No encontrado», «información ambigua o insuficiente», «información contradictoria» y «selección temporal pendiente» se conservan de forma diferenciada. Ante un conflicto o selección temporal pendiente, RCP-001 conserva las alternativas. El campo queda pendiente salvo que una regla autorizada y aplicable indique expresamente qué seleccionar entre los resultados ya interpretados o qué código corresponde a ese estado. La selección de destino conserva el estado clínico original; la interpretación de hechos, sujeto, temporalidad y relaciones entre menciones corresponde a CLI-001.
- Si el diccionario incluye códigos para estados sin valor, solo se utilizan cuando la regla del estudio autoriza ese estado y su significado coincide. Un código «no documentado» no representa automáticamente contradicción, sospecha o ilegibilidad.
- En el inventario real, `555 = No disponible` figura en determinados desplegables CTCAE. Su uso requiere una decisión por campo y estado; no se asigna por defecto ante una mención ausente.
- Si no existe esa regla, se deja el campo sin valor preparado y se comunica el motivo. No se usa una cadena vacía como instrucción de borrar ni se pierde el estado clínico.
- En una entrega clínica válida, **no evaluable por definición insuficiente**, falta de contenido utilizable o búsqueda incompleta que impide determinar el dato se conservan como pendientes en los campos afectados, con su motivo y sin código de ausencia documental. El rechazo recuperable de una propuesta clínica deja ese campo pendiente y conserva la preparación de los otros campos respaldados. Si DOC-001 rechaza la entrada en conjunto y CLI-001 queda bloqueado, el motivo se conserva en el resumen de ejecución sin entregar campos de preparación.
- Una limitación de DOC-001 debe mantenerse asociada a la evidencia afectada. No bloquea automáticamente un candidato legible independiente, pero tampoco permite declarar completa la cobertura documental.

### 5.4. Dependencias y campos especiales

1. Evaluar las dependencias con valores preparados y estados utilizables según la regla. Conservar la referencia a la condición, los valores o estados usados y el desenlace. Si falta un valor requerido, está en contradicción o sin validar, la condición queda **no evaluable** y la aplicabilidad **pendiente de determinar**, salvo que la expresión completa ya pueda resolverse por otra parte acreditada. En `A and B`, una parte acreditada como falsa hace falsa la expresión aunque la otra sea desconocida. Si ninguna parte es falsa y alguna sigue desconocida, la expresión no es evaluable. No se convierte una casilla de selección múltiple en falsa solo porque se haya marcado otra opción.
2. Evaluar por separado **visibilidad condicional** e **incorporación**. La visibilidad, cumplida o incumplida, no decide por sí sola la incorporación, la omisión o el borrado. Si falta una regla de incorporación necesaria, la decisión queda pendiente. Si la configuración establece que una regla adicional no resulta aplicable, se registra esa circunstancia.
3. Si una regla explícita impide incorporar un campo cuando no se cumple una condición, excluirlo de los valores propuestos para incorporación y conservar el motivo y cualquier candidato en la representación intermedia. No forzar el campo del que depende para habilitarlo.
4. Registrar como **no evaluables** las dependencias circulares y las reglas no interpretables, con su motivo y los valores o estados disponibles. Una condición de visibilidad no evaluable deja su aplicabilidad pendiente de determinar. Una dependencia de incorporación no evaluable deja pendiente la incorporación, salvo que una regla de exclusión ya evaluada la excluya expresamente. En ambos casos se conserva la preparación local.
5. Identificar los campos calculados y descriptivos como **no es campo de entrada**. No asignarles automáticamente candidatos, ejecutar sus fórmulas ni tratarlos como campos ordinarios; su eventual tratamiento en una incorporación requiere una decisión específica.
6. Revisar las anotaciones además del tipo: el libro contiene campos `text` con `@CALCTEXT` o `@SETVALUE`, y campos con `@DEFAULT`. No se ejecutan esas anotaciones ni se sustituyen por un candidato ordinario sin una regla de tratamiento acordada. Un valor por defecto no constituye evidencia clínica. La presencia de estas anotaciones no documenta su comportamiento en una importación.

### 5.5. Trazabilidad y preparación de la salida

- Cada asignación preparada debe permitir seguir la relación campo → resultado de CLI-001 → evidencias de DOC-001. Si intervienen varios resultados, conservar sus respectivas referencias y la regla que los combina.
- Si un valor clínico no tiene evidencia verificable, no se presenta como preparado y validado. Se conserva la incidencia de trazabilidad; no se inventan fragmentos ni referencias.
- Un código especial de ausencia se justifica mediante el estado de CLI-001, la cobertura evaluada y la regla del estudio, sin inventar una evidencia textual de la ausencia.
- Un fallo de un campo no elimina los resultados independientes válidos. Las dependencias sobre el campo fallido deben reevaluarse como no evaluables cuando corresponda.
- La salida distingue asignaciones validadas, campos sin dato, incompatibilidades y pendientes de revisión. Debe poder separarse el contenido propuesto para destino de sus metadatos, sin perder la relación entre ambos.
- Una asignación validada sin dependencias ni reglas de incorporación pendientes puede marcarse como proponible según las reglas suministradas. Si hay una exclusión explícita se marca excluida; si falta una decisión aplicable, su incorporación queda pendiente aunque el valor tenga validación local.
- «Preparado y validado» no significa revisado por una persona ni autorización de escritura. El mecanismo, la identificación de registros, los eventos o repeticiones que pueda exigir el estudio y las operaciones de incorporación deberán definirse antes de una integración real.

Ceres valoró favorablemente que una revisión intermedia muestre cada valor propuesto junto al fragmento del que procede. Como propuesta de interfaz, se mostrarán campo, valor, estado y fuente: archivo, página y fragmento para PDF; bloque, intervalo de posición y fragmento para texto pegado. El diseño exige revisión humana antes del envío por API o de generar el CSV de destino. Quedan por acordar con la entidad el responsable autorizado y el procedimiento institucional.

### Configuración y contrato de preparación

`rcp.preparar` acepta un diccionario con `version: 2`, `dictionary_ref` y la selección `fields`. Cada campo identifica `id`, `kind`, la variable clínica asociada mediante `variable_id` y la correspondencia aplicada mediante `rule_ref`. `options` define los códigos y etiquetas del campo. `matches` y `negated_matches` contienen las correspondencias autorizadas para cada polaridad. Si se suministra `temporal_scope`, debe coincidir con el ámbito del resultado clínico. `absence` declara el código y la referencia de la regla para `no_encontrado` con cobertura utilizable. Los límites `minimum` y `maximum` son inclusivos y opcionales. `unit` y `precision` se aplican cuando están definidos. Las anotaciones sin regla de tratamiento quedan pendientes.

Para `kind: "text"`, `rule_ref` autoriza la transferencia literal del candidato textual asociado y `max_length` fija el máximo explícito de caracteres. Si falta el límite o la correspondencia, la preparación queda pendiente. Un candidato de tipo incorrecto o que excede el máximo es incompatible. Un candidato válido se copia íntegro, incluidos sus espacios, con el origen y la evidencia de CLI-001.

La salida `2.0` conserva la expresión y los operandos usados por cada dependencia. `visibility` configura la condición de visibilidad. `incorporation` admite una regla propia con `rule_ref` y `expression`, o una declaración expresa con `rule_ref` y `additional_rule: "no_aplica"`. Omitir `incorporation` deja la regla necesaria ausente. `allow_partial` autoriza una selección múltiple parcial cuando está respaldada por la configuración expresa. Cada casilla determinada conserva su código, su nombre y sus orígenes. La lista `valor_preparado` contiene los códigos de las opciones marcadas. Una opción negada se representa como `no_marcada` con su evidencia y puede coexistir con una lista vacía de opciones marcadas.

El lector canónico y las reexportaciones de la PoC admiten `1` y `2.0` con validación estricta. `desde_datos` y `desde_json` conservan la lectura histórica de `1`. `2.0` es un cambio mayor por la nueva trazabilidad y la semántica independiente de incorporación. El paquete local v1 sigue usando la preparación `1` y la web consume la vista de revisión del piloto. La gramática de evaluación de `2.0` forma parte de sus comprobaciones de integridad. [ADR de formato intermedio](../decisions/formato-intermedio.md#versionado-y-compatibilidad)

La configuración v1 admite los tres campos del piloto y la descripción de visibilidad del inventario. Una regla personalizada de visibilidad o incorporación requiere un diccionario RCP de versión 2 y entrega clínica válida. Al migrar un predicado sobre una etiqueta, se usa el código interno confirmado en el diccionario, como `[tipo_tumor1] = '1'` para el «Sólido» de la fixture.

Las funciones `deserializar_datos` y `deserializar_json` permiten inspeccionar formatos intrínsecos, enlaces al resultado clínico y coherencia interna. Para consumir una entrega `2.0` guardada se usa `rcp.verificar_preparacion`, con las entregas DOC y CLI y la configuración efectiva. La función vuelve a preparar el resultado y lo devuelve si coincide con la entrega recibida. Así se comprueba cada código, mención y opción requerida, incluidas omisiones o intercambios cuyos enlaces individuales existan. La salida identifica la configuración aplicada por referencia. Las entregas históricas conservan su formato de lectura. Para verificar con la preparación actual una entrega anterior cuyo resultado haya cambiado, se debe volver a preparar desde las mismas fuentes.

RCP trata las etiquetas y los alias de las categorías como texto. Para resolverlos elimina el espacio exterior, aplica normalización Unicode NFC y compara sin distinción de mayúsculas mediante `casefold`. Conserva los acentos y el espacio interior. Los diccionarios se rechazan si etiquetas o alias que compiten en la misma búsqueda se normalizan al mismo texto y llevan a códigos distintos. La coincidencia con una etiqueta o un alias textual explícito es válida aunque el texto parezca un número o coincida con el código de otra opción. Se rechazan candidatos numéricos. Los alias explícitos se conservan también al adaptar v1.

Para una negación, la selección simple o binaria exige una correspondencia en `negated_matches`. Una casilla negada puede resolverse además por su etiqueta ordinaria y queda como `no_marcada` con su evidencia. Una negación sin correspondencia queda pendiente. Los códigos de ausencia documental quedan reservados al recorrido de ausencia.

Para codificar una ausencia, el código debe figurar en las opciones categóricas del campo y en `absence_codes`, la lista de códigos reservados por el diccionario para ausencia documental. `absence` autoriza la correspondencia concreta para `no_encontrado`. Las opciones de un `yesno` representan respuestas binarias. Los códigos reservados para ausencia de un `radio` o `dropdown` tampoco se pueden asignar a menciones afirmadas o negadas.

La cobertura debe corresponder a documentos admitidos con contenido evaluable. RCP comprueba las limitaciones tanto en la cobertura clínica como en la entrega DOC, incluidas las que CLI omita. Una incidencia documental mantiene pendiente la codificación de ausencia mientras su pertinencia carezca de acreditación estructurada. El texto libre de la incidencia o la identidad del archivo por sí solos carecen de esa garantía. La fecha preparada se comprueba en el calendario y se contrasta con la fecha del hecho cuando esta se expresa en un formato comparable, sin interpretar fechas narrativas en RCP.

Las limitaciones documentales se registran en las incidencias del campo con su motivo, efecto y ubicación disponible. Se incluyen las incidencias vinculadas por CLI y las de documentos evaluados por ese resultado, aunque CLI las haya omitido. Los avisos sin localización se conservan. Ante una ausencia documental se consideran todos los documentos, pues la cobertura declarada no acredita que el resto sea irrelevante. También se conserva el desenlace explícito de una búsqueda incompleta. Si hay un candidato verificable y aplicable, su valor validado y sus evidencias permanecen disponibles junto al aviso. Un resultado sin candidato verificable y con cobertura insuficiente queda pendiente. Los orígenes y la instantánea clínica de la entrega permiten consultar las alternativas, citas y fechas sin replicarlas en el campo.

Una página con estado `sin_texto_recuperado` deja pendiente la codificación de ausencia aunque DOC no registre una incidencia. El contrato documental actual carece de una marca que acredite que la página estaba vacía o era irrelevante para esa búsqueda.

### Preparación de colecciones

RCP conserva el contrato CLI de colección y usa `1.2` o `2.2` según la familia de preparación. Mantiene la distinción entre orígenes para un valor automático respaldado e identidades de pistas para revisión. El corte inicial solo ofrece pistas, sin convertirlas en valores preparados ni en ausencias clínicas. REV verifica la preparación y conserva el origen de una confirmación humana. H2 y H7 verifican resultado y compatibilidad. [Criterios de colección](../docs/investigacion-ingesta-hibrida.md#7-aceptación-propuesta)

Un texto configurado como solo revisión admite una pista no vacía para confirmación humana. Si la regla declara un máximo de longitud, la presentación y la confirmación lo validan. La confirmación conserva el origen de la pista y el texto continúa fuera de la preparación para destino.

## 6. Restricciones y supuestos

### Contexto confirmado

- El libro de códigos facilitado para el estudio contiene tipos, códigos, validaciones, condiciones, anotaciones y campos calculados y descriptivos.
- La tutora ha indicado que no es necesario extraer todas las variables.
- Ceres ha señalado la selección prioritaria recogida en el [inventario](variables-prioritarias-redcap.md). Siguen pendientes las correspondencias definitivas, la autorización institucional para la integración y el formato final del CSV alternativo.

### Observaciones sobre el diccionario del estudio

Estas observaciones anteriores documentan definiciones del libro y se conservan para trazabilidad. La selección prioritaria y las condiciones se mantienen únicamente en el [inventario](variables-prioritarias-redcap.md). Las reglas de correspondencia clínica siguen pendientes de aprobación. Las referencias de esta tabla usan las páginas físicas del libro sin anotaciones.

| Campo o característica | Definición directamente verificada | Página |
|---|---|---|
| `entrada_por_proyecto_de_in` | Etiqueta «Entrada por proyecto de investigación», tipo `yesno`, `1` = «Sí», `0` = «No». Es una codificación específica de este campo. | 1 |
| `mes` | Tipo `dropdown`: códigos `1` a `12` para etiquetas «01» a «12». El código y la etiqueta no son intercambiables. | 1 |
| `fecha_nacimiento` | Etiqueta «Fecha Nacimiento», `text (date_dmy)`. El PDF documenta esta validación; no establece aquí el formato de una operación de transferencia. | 1 |
| `altura` e `imc` | `altura`: «Altura (cm)», `text (number)`; `imc`: «IMC», `text`, sin validación numérica indicada en esa fila. No se atribuyen límites no impresos. | 6 |
| `tipo_panel_genes` | Tipo `radio`, `0` = «Comercial», `1` = «Custom»; condición impresa `[panel_de_genes] = '1'`. `panel_de_genes` es `yesno`, con `1` = «Sí» y `0` = «No». El `0` de la categoría no es una negación clínica. | 9 |
| `utilizado_en` | Tipo `checkbox`, entre otras opciones `3` = «IMPaCT-Genómica» y `4` = «IMPaCT-Data»; figuran `utilizado_en___3` y `utilizado_en___4`. Su visibilidad depende de `[entrada_por_proyecto_de_in] = '1'`. No se infiere de esos nombres una convención universal de importación. | 4 |
| `gen_es` | Tipo `checkbox`, entre otras opciones `0` = «APC», con nombre asociado `gen_es___0`. El código de opción `0` tampoco significa «no seleccionado». La condición completa ya está cotejada en el [inventario](variables-prioritarias-redcap.md#condiciones-de-visibilidad-y-dependencias). | 5 |
| `etnia` | Tipo `dropdown`, contiene `777` = «Otra (especificar)» y `999` = «No Disponible». Su existencia no autoriza a utilizar `999` para cualquier incertidumbre de CLI-001. | 6 |
| `edad_entrada_al_proyecto` y `ano_nacimiento` | El primero es `calc`, con cálculo impreso `[a_o_ci]-[a_o]`; el segundo es `descriptive`. Se conserva la definición, sin corregir o reinterpretar la fórmula. | 3 y 1 |
| `c_digo_ceic` y otras anotaciones | `c_digo_ceic` es `text` con una expresión `@CALCTEXT`. También aparecen `@DEFAULT` en pp. 37 y 59 y `@SETVALUE` en p. 50. El tipo básico no basta para decidir su tratamiento. | 2, 37, 50 y 59 |
| Obligatoriedad y estado de formulario | Hay una marca `Required` junto a `text (date_dmy)` en p. 3. `informacin_general_complete` es un `dropdown` de estado; incluye `2` = «Complete». Ese código no demuestra revisión clínica ni debe asignarse por terminar RCP-001. | 3 y 4 |
| Dependencia cruzada | La condición impresa para `resultado_exoma` remite a `resultado_genoma_completo`, cuyo campo aparece en p. 11. No se sustituye por una dependencia que parezca más plausible. | 10 y 11 |

Algunos identificadores y expresiones del PDF se parten entre líneas. Las condiciones de las filas priorizadas se cotejaron con el libro legible y están en el inventario; la dependencia cruzada de la fila 340 queda señalada allí. Si una expresión fuera ilegible en una versión futura, se dejaría pendiente de fuente inequívoca. Tampoco se transforma «Mostrar el archivo SOLO si» en una prohibición de importación. No constan en las filas citadas de `altura` límites numéricos, ni en ellas una regla de revisión o transferencia; DS-01 no completa esas ausencias.

### Propuestas funcionales del equipo

- Salida intermedia sin escritura automática, con validación por campo y separación entre valor, estado clínico, trazabilidad y decisión de incorporación.
- Correspondencias explícitas, conservación de incertidumbre y tratamiento independiente de las incidencias que no afecten a otros campos.
- Los estados, el diccionario sintético y los criterios siguientes son propuestas para verificar el contrato, no reglas reales confirmadas del estudio.

### Supuestos de funcionamiento

- CLI-001 entrega conjuntamente candidatos, contextos, estados y referencias; no se presupone que todos los resultados puedan resolverse.
- Para validar un campo se dispondrá de sus definiciones y dependencias aplicables, y de una correspondencia acordada. Su disponibilidad se verifica, no se da por hecha.
- La sintaxis técnica de las reglas podrá definirse posteriormente. Una regla no interpretable no se considera cumplida por omisión.

### Referencias, privacidad y límites técnicos

El apartado de observaciones describe definiciones verificadas del diccionario del estudio. Los diccionarios de prueba y los escenarios de aceptación emplean definiciones ficticias para comprobar comportamientos generales. Las correspondencias clínicas y los campos finalmente seleccionados requieren validación con la entidad.

No se incorporan historias clínicas reales, datos de pacientes ni ejemplos derivados de ellos. El acceso, conservación y tratamiento de los resultados y evidencias reales deben acordarse con la entidad. No se fijan tecnologías, proveedores, formato de serialización, comportamiento de la API ni métricas arbitrarias.

## 7. Criterios de aceptación

### Diccionario sintético de referencia DS-01

DS-01 es exclusivamente una referencia de prueba, no una propuesta de variables prioritarias ni una reproducción del diccionario real. Sus identificadores, códigos y reglas se definen expresamente a continuación. «Afección Alfa», «marcador Gamma» y los tratamientos son ficticios.

Se conserva para comprobar rangos, longitudes, codificación de incertidumbre y reglas de incorporación que no están establecidos para los campos reales citados. Sus límites 0–100 y 40 caracteres, el código `99`, la fecha `AAAA-MM-DD` y las reglas de incorporación son exclusivamente sintéticos; no se atribuyen al libro real.

| Campo | Tipo y definición de prueba | Correspondencia y reglas expresas del estudio sintético |
|---|---|---|
| `alfa_presente` | Binario: `1` = afirmación diagnóstica confirmada documentada; `0` = negación explícita documentada. | Resultado de Alfa referido al paciente y al ámbito solicitado. Una sospecha no corresponde a ninguno de los dos códigos. No hay código para ausencia de información. |
| `alfa_estado` | Categórico: `11` = confirmada; `22` = sospechada; `99` = no encontrado en la documentación disponible. | Resultado de Alfa en el ámbito solicitado. Se autoriza `99` solo para el estado «no encontrado» de CLI-001, conservando su cobertura; no para ambigüedad, contradicción o falta total de contenido evaluable. |
| `gamma_valor` | Decimal, de 0 a 100 inclusive, en unidad ficticia `u`. | Valor de Gamma en el ámbito solicitado. Se admite representar `7,5` como el número 7.5; no hay conversión de unidades ni redondeo autorizado. |
| `fecha_hecho` | Fecha completa válida de calendario, representada como `AAAA-MM-DD`. | Fecha del hecho seleccionado por CLI-001, no fecha del documento. No se permite completar fechas parciales. |
| `nota_estudio` | Texto de hasta 40 caracteres. Marca `Required`. | Transferencia literal del candidato textual «nota para el estudio» de CLI-001, sin truncado ni generación de texto nuevo. DS-01 no asigna a `Required` un efecto de incorporación. |
| `tratamientos` | Selección múltiple: `3` = Beta; `8` = Delta; `12` = Épsilon. | Tratamientos que CLI-001 identifica como administrados en el ámbito solicitado. Se preparan códigos por opción respaldada; una opción no documentada queda sin determinación. La incorporación de una selección parcial queda pendiente de una regla que preserve las opciones no determinadas. |
| `alfa_detalle` | Texto de hasta 40 caracteres; visible si `alfa_presente` es `1`. | Candidato textual de detalle de Alfa. Regla adicional de incorporación: proponerlo solo si `alfa_presente` tiene valor validado `1`; excluirlo si es `0`; si no puede evaluarse, dejar la incorporación pendiente. |
| `derivado_gamma` | Calculado: Gamma más 1. | Campo calculado, no asignable como entrada en estos escenarios. No se ejecuta la fórmula en RCP-001. |
| `instrucciones` | Descriptivo: texto de instrucciones del formulario. | No admite asignación de un valor clínico en estos escenarios. |
| `sin_tipo` | Solo etiqueta «Campo sin completar»; no se define tipo ni validaciones. | Definición insuficiente; no hay correspondencia autorizada. |

### Escenarios y resultados exigidos

Cada escenario indica los campos seleccionados, la parte de DS-01 aplicable y la salida sintética de CLI-001. Salvo indicación contraria, el ámbito temporal y el sujeto coinciden con la definición del campo, las correspondencias anteriores están disponibles y los candidatos son inequívocos y respaldados por evidencia.

Cada resultado clínico tiene una referencia propia —C1, C2, etc.— y evidencias de DOC-001: archivo, página y fragmento para PDF; bloque, intervalo de posición y fragmento para texto pegado. La verificación utiliza estas entradas ya preparadas; no exige ejecutar extracción clínica, procesar PDF ni contactar con REDCap. Los valores concretos exigidos no pueden sustituirse siempre por un error o un estado desconocido.

| Identificador | Entrada y fragmento de diccionario aplicable | Resultado observable exigido |
|---|---|---|
| `RCP-001-CA01` | DS-01, `nota_estudio` seleccionado; C1 contiene la nota «Control programado». | Valor preparado «Control programado», estado preparado y validado, con referencia a C1 y su evidencia. No se genera otro texto ni se devuelve solo un error. |
| `RCP-001-CA02` | DS-01; solo `gamma_valor` seleccionado. CLI-001 aporta Gamma = 5 u y una afirmación confirmada de Alfa. | Se prepara `gamma_valor` = 5. No se crean asignaciones para `alfa_presente`, `alfa_estado` ni otros campos no seleccionados. |
| `RCP-001-CA03` | DS-01, `alfa_estado` seleccionado; C1 indica sospecha de Alfa. | Se prepara el código `22`, no la etiqueta «sospechada» como valor de destino ni el código `11`. Se conserva el contexto de sospecha de CLI-001. |
| `RCP-001-CA04` | DS-01, `gamma_valor`; tres entradas independientes: 7,5 u, 125 u y «alto» sin valor numérico. | La primera prepara el número 7.5 y registra la transformación permitida. La segunda indica incompatibilidad de rango y no prepara 100 ni 125. La tercera indica incompatibilidad con el tipo numérico, sin inventar una cifra. |
| `RCP-001-CA05` | DS-01, `fecha_hecho`; tres entradas: hecho fechado el 4 de abril de 2021, hecho con fecha «31 de febrero de 2025» y hecho fechado solo en 2021. El informe tiene fecha 10 de junio de 2026. | La primera prepara `2021-04-04`. La segunda indica fecha de calendario inválida y no prepara valor. La tercera queda sin valor preparado por precisión insuficiente. En ninguna se utiliza la fecha del informe para sustituir la del hecho. |
| `RCP-001-CA06` | DS-01, `tratamientos`; C1 indica administración de Beta y C2 de Delta. No hay información sobre Épsilon. | Se preparan las opciones `3` y `8` con sus respectivas evidencias; Épsilon permanece no determinado, sin asignación negativa. La codificación de las opciones está validada, pero la incorporación de la selección parcial queda pendiente según la regla de DS-01. |
| `RCP-001-CA07` | DS-01, `alfa_presente`; dos entradas: negación explícita de Alfa y estado «no encontrado» sin candidato. | En la primera se prepara `0` y se conserva la negación y su evidencia. En la segunda el campo queda sin dato para preparar, conserva «no encontrado» y no recibe `0`. |
| `RCP-001-CA08` | DS-01, `alfa_estado`; cuatro entradas: «no encontrado», información ambigua, contenido no evaluable por ilegibilidad y variable no evaluable por definición insuficiente. | Solo la primera recibe `99`, con el estado y cobertura originales. Las otras quedan sin valor preparado y pendientes de resolución, con sus motivos diferenciados; no se utiliza `99` para ocultar insuficiencia de contenido o definición. |
| `RCP-001-CA09` | DS-01, `alfa_estado`; CLI-001 conserva afirmación y negación de Alfa en el mismo ámbito, con dos evidencias y estado contradictorio. | Se conservan el estado contradictorio y ambas evidencias; no se prepara `11`, `22` ni `99`. El campo queda pendiente de resolución. |
| `RCP-001-CA10` | DS-01, `gamma_valor`; CLI-001 aporta 5 u en 2024 y 8 u en 2025, con selección temporal pendiente. | Se conservan ambos candidatos y sus fechas, sin preparar un valor único. No se elige 8 por ser más reciente; se mantiene la selección temporal pendiente como motivo de resolución. |
| `RCP-001-CA11` | DS-01, `alfa_presente` y `alfa_detalle`; C1 confirma Alfa y C2 contiene el detalle «Detalle sintético». | Se prepara `alfa_presente` = `1` y `alfa_detalle` = «Detalle sintético»; la condición queda cumplida y ambos campos son proponibles según las reglas sintéticas suministradas, sin afirmar aprobación humana ni importación ejecutada. |
| `RCP-001-CA12` | Mismos campos y detalle que CA11; tres entradas para Alfa: negación explícita, no encontrado e información contradictoria. | Con negación se prepara `0` y se excluye el detalle de los valores propuestos para incorporación por la regla explícita, conservándolo en la representación intermedia. En las otras dos entradas la dependencia no es evaluable y la incorporación del detalle queda pendiente; no se convierte el valor ausente en `0`. |
| `RCP-001-CA13` | DS-01, `derivado_gamma` e `instrucciones` seleccionados; CLI-001 aporta Gamma = 5 u y un texto candidato. | Ambos figuran como no es campo de entrada. No se asigna 6 a `derivado_gamma` ni se transfiere el texto a `instrucciones`. |
| `RCP-001-CA14` | Se selecciona `gamma_valor` y se suministran sus restricciones de tipo, rango y unidad de DS-01, pero se omite la regla de correspondencia entre Gamma y el campo; solo se señala que sus nombres se parecen. C1 contiene 5 u. | Correspondencia pendiente, con C1 conservado para revisión y sin valor preparado. La coincidencia de nombres no sustituye la regla ausente. |
| `RCP-001-CA15` | DS-01; se seleccionan `fantasma` —inexistente—, `sin_tipo` y `nota_estudio`. C1 contiene «Control programado» para la nota. | Se informa campo desconocido para `fantasma` y definición insuficiente para `sin_tipo`, sin inventar configuración. La nota se prepara y valida de forma independiente. |
| `RCP-001-CA16` | DS-01, `fecha_hecho`; C1 aporta la fecha del hecho y depende de D1/página 2/B1 para identificarlo y D2/página 4/B2 para fecharlo el 6 de julio de 2020. | Se prepara `2020-07-06` y se conservan C1, ambas referencias documentales y la correspondencia aplicada. Ninguna evidencia se atribuye a un bloque distinto del que la sustenta. |
| `RCP-001-CA17` | DS-01; selección de `nota_estudio`, `gamma_valor` y `alfa_presente`. C1 = «Control programado», C2 = 5 u y C3 = negación explícita de Alfa, con evidencias. | La salida ofrece exactamente esas tres asignaciones validadas: texto «Control programado», número 5 y código `0`. Todas son proponibles según las reglas suministradas. Los estados, las evidencias y los motivos siguen vinculados como metadatos, sin crear campos de destino adicionales ni afirmar envío a REDCap. |
| `RCP-001-CA18` | DS-01, `alfa_presente`; C1 solo documenta sospecha de Alfa. | No se prepara `1` ni `0`. Se conserva la sospecha y se señala que no corresponde a las opciones del campo; queda pendiente de resolución, sin convertirla en diagnóstico confirmado ni negación. |
| `RCP-001-CA19` | DS-01, `nota_estudio`; C1 contiene 41 caracteres «A». En otra entrada, `gamma_valor` recibe 5 en una unidad distinta de `u`, sin conversión definida. | La primera indica incompatibilidad de longitud, sin truncar a 40 caracteres. La segunda indica incompatibilidad de unidad, sin convertir ni preparar 5 como si fueran `u`. |
| `RCP-001-CA20` | DS-01, `gamma_valor`. En la primera entrada, CLI-001 entrega C1 con una incidencia de trazabilidad y sin candidato verificable. En otra, C1 aporta 5 u con evidencia en un bloque legible de D1, pero otra página de D1 tiene un error de DOC-001. | La primera queda pendiente por trazabilidad insuficiente, sin valor validado. La segunda conserva el valor 5 validado y su evidencia, junto con la advertencia de cobertura. |
| `RCP-001-CA21` | Se seleccionan `alfa_presente` y `alfa_detalle`. La variante de DS-01 conserva la regla de visibilidad de `alfa_detalle` e indica que necesita una regla de incorporación que no se ha suministrado. Hay un detalle textual válido y dos entradas independientes, una con Alfa negada y otra con Alfa confirmada. En una tercera se repite la confirmación y la configuración indica expresamente que no aplica regla adicional de incorporación. | Se conserva el detalle validado en las tres entradas. Con negación la visibilidad es incumplida con `0` y con confirmación es cumplida con `1`. La incorporación queda pendiente en las dos primeras entradas por regla necesaria ausente. En la tercera se registra que no aplica una regla adicional y el valor es proponible según la configuración suministrada. |
| `RCP-001-CA22` | Tres solicitudes con entrega clínica válida. En la primera se seleccionan `alfa_presente` y `gamma_valor` sin aportar diccionario. La segunda tiene selección vacía y tampoco aporta diccionario. En la tercera falta la selección. En una cuarta solicitud con selección y diccionario de DS-01, CLI-001 está bloqueado por rechazo global de DOC-001. | La primera devuelve exactamente dos campos pendientes por falta de diccionario, sin valores preparados. La segunda devuelve una entrega válida con cero campos y el aviso. La tercera y la cuarta comunican el bloqueo en el resumen con sus distintos motivos y no generan una entrega RCP. |
| `RCP-001-CA23` | DS-01, `alfa_estado`; C1 confirma Alfa, pero la regla de correspondencia suministrada propone erróneamente el código `1`, que pertenece a `alfa_presente` y no es una opción de `alfa_estado`. | Se señala incompatibilidad del código con el campo y de la regla suministrada con DS-01. No se prepara `1` ni se sustituye silenciosamente por otro código; se conserva C1 para corregir la correspondencia. |
| `RCP-001-CA30` | El resultado contradictorio de Alfa y las dos evidencias son los de CA09. En dos variantes de DS-01, `alfa_estado` incluye la opción ficticia `33` = «Contradicción documentada». Solo en la segunda se suministra una regla sintética autorizada para preparar ese código para revisión cuando CLI-001 entregue ese estado. | En la primera, el campo queda pendiente sin valor preparado. En la segunda se valida `33` con la regla como fundamento y la incorporación queda pendiente de revisión. En ambas se conservan la contradicción, las dos menciones y sus evidencias. |
| `RCP-001-CA31` | Variante de DS-01 con Alfa confirmada y candidatos válidos para `alfa_presente`, `nota_estudio` y `alfa_detalle`. Se conserva la regla de visibilidad de `alfa_detalle`. Para `nota_estudio` y `alfa_detalle` se suministran dos reglas de incorporación que exigen, cada una, que el otro campo sea proponible. | Se conservan los valores preparados. Se registran las dos dependencias de incorporación no evaluables por ciclo, con las referencias y estados disponibles. Ambas incorporaciones quedan pendientes. |
| `RCP-001-CA32` | DS-01, `nota_estudio` seleccionada y clínicamente no encontrada, con búsqueda terminada y cobertura. Solo se suministra la marca `Required` como dato de obligatoriedad. | Se conserva `Required` en la definición aplicada y el estado «sin dato para preparar». La marca no genera un valor ni una orden de incorporación. |
| `RCP-001-CA33` | Ejemplo enteramente sintético con las condiciones impresas de las [filas 342, 362, 367, 369 y 375](variables-prioritarias-redcap.md#condiciones-de-visibilidad-y-dependencias): casilla 2, Quimioterapia, marcada (`[tipo_de_tratamiento1(2)] = '1'`) y `lineas_de_quimioterapia_re = 2`. Para `linea_qt_2` (369), CLI-001 devuelve «no encontrado» tras una búsqueda completa, con cobertura declarada. También se consultan `linea_qt_3` (375) y `fecha_ultimo_seguimiento_l` (367). | La condición de la fila 369, con umbral `>= '2'`, se cumple: el «no encontrado» de CLI-001 justifica «sin dato para preparar», sin asignar «No». La condición de la 375, con umbral `>= '3'`, no se cumple: su aplicabilidad de visibilidad es «no aplica» por esa condición, con la evaluación conservada y sin inferir por ello una regla de incorporación. La fila 367 se registra con «sin condición visible en el escaneo»; no se le imputa el umbral de la primera línea por analogía. |
| `RCP-001-CA34` | Variante sintética de CA33 con Quimioterapia marcada y sin dato utilizable para `lineas_de_quimioterapia_re`. Se consulta `linea_qt_2` (369). | El umbral `>= '2'` no puede evaluarse. La aplicabilidad de la fila 369 queda «pendiente de determinar», sin convertir el campo en «no aplica», sin preparar un «No» y sin inferir una regla de incorporación. |
| `RCP-001-CA35` | Ejemplo sintético para la fila 367: D1/página 1/B1 contiene «Último seguimiento de la primera línea de FOLFOX el 12/05/2024». CLI-001 aporta la fecha y esa cita; el número total de líneas se desconoce. | Se propone 12/05/2024 para `fecha_ultimo_seguimiento_l` con D1/página 1/B1 y el fragmento citado. Se registra «sin condición visible en el escaneo» para la fila 367, sin aplicarle R4. La evidencia acredita al menos una línea, pero no prepara `lineas_de_quimioterapia_re = 1`. Con entrada de texto, se conserva la referencia al mismo hecho mediante bloque e intervalo verificados. |
| `RCP-001-CA36` | Ejemplo sintético para la fila 367: D1/página 1/B1 contiene «Última consulta el 12/05/2024». No hay información que vincule esa consulta con el seguimiento de la primera línea de quimioterapia. | `fecha_ultimo_seguimiento_l` queda sin fecha propuesta. Se conserva la cita como contexto y el motivo de correspondencia insuficiente, sin atribuir la consulta al seguimiento de la primera línea ni añadir una condición de visibilidad. |
| `RCP-001-CA37` | Caso sintético para las filas 369–374: se documenta explícitamente que no hubo quimioterapia, por lo que la casilla 2 de `tipo_de_tratamiento1` está acreditada como falsa; `lineas_de_quimioterapia_re` es desconocido. | La expresión `[tipo_de_tratamiento1(2)] = '1' and [lineas_de_quimioterapia_re] >= '2'` es falsa por su primera parte. Se registra visibilidad **incumplida** para las filas 369–374, con el dato de líneas desconocido y el motivo. La incorporación se decide por separado según sus reglas. |
| `RCP-001-CA38` | Caso sintético para las filas 369–374: solo consta cirugía, casilla 1 de `tipo_de_tratamiento1` marcada; no hay evidencia que afirme ni descarte quimioterapia y se desconoce `lineas_de_quimioterapia_re`. | La casilla 2, Quimioterapia, queda indeterminada pese a la cirugía marcada, pues el campo permite selección múltiple. La misma expresión es **no evaluable** y la aplicabilidad queda pendiente de determinar. No se considera la visibilidad incumplida ni se decide la incorporación por analogía. |

Cada escenario se comprueba sobre la representación intermedia, incluidos sus motivos y referencias. Superarlos no demuestra compatibilidad con una importación real hasta que se definan y verifiquen el diccionario definitivo y el mecanismo elegido. No se exige escribir en REDCap ni fijar porcentajes de rendimiento para aceptar este contrato funcional.

### Escenarios sintéticos complementarios

Los siguientes casos usan definiciones, correspondencias y evidencias ficticias. Cada caso identifica la definición aplicada en la salida. Los escenarios representan configuraciones distintas de DS-01 y sirven para comprobar la codificación y la trazabilidad.

| Identificador | Entrada y definición de prueba | Resultado observable exigido |
|---|---|---|
| `RCP-001-CA24` | Se selecciona `serie_ficticia`, un `dropdown` con códigos `21` y `42` para las etiquetas «01» y «02». En dos entradas, la correspondencia de prueba aporta cada etiqueta. | Se preparan los códigos `21` y `42`, respectivamente. Se conserva la referencia a la definición y al resultado sintético de origen. |
| `RCP-001-CA25` | `material_presente` es `yesno` con `1` para «Sí» y `0` para «No». `tipo_material` es `radio` con `0` para «Estándar» y `5` para «Especial». Es visible si `material_presente` vale `1`. Se aportan «Sí» y «Estándar». | Se preparan `material_presente = 1` y `tipo_material = 0`. La condición de visibilidad queda cumplida. El cero significa «Estándar» y el resultado de visibilidad se registra por separado de la incorporación. |
| `RCP-001-CA26` | Se seleccionan `longitud_muestra`, `text (number)` en cm sin rango, y `fecha_registro`, `text (date_dmy)`. Se aportan 123 cm y 29 de febrero de 2000. En otra entrada, la fecha es 31 de febrero de 2000. | Se valida 123 sin aplicar el rango de DS-01. La fecha válida conserva día, mes y año y su validación `date_dmy`. La imposible se marca incompatible sin valor preparado. El caso no fija una máscara de transferencia. |
| `RCP-001-CA27` | `material_presente` tiene la definición de CA25. `usos_material` es `checkbox`, visible si `material_presente` vale `1`. Tiene las opciones `2` = «Registro», `6` = «Revisión» y `8` = «Archivo», con nombres asociados `usos_material___2`, `usos_material___6` y `usos_material___8`. Se aportan «Sí», «Registro» y «Revisión» con evidencias separadas. | Se prepara `1` para la dependencia y `2` y `6` con sus nombres y evidencias por opción. La opción `8` queda indeterminada. La visibilidad queda cumplida y la incorporación parcial sigue pendiente de una regla. |
| `RCP-001-CA28` | Se seleccionan `total_muestra` de tipo `calc`, `guia_muestra` de tipo `descriptive` y `etiqueta_muestra` de tipo `text` con `@CALCTEXT`. Se ofrecen candidatos ficticios para los tres, sin regla de tratamiento para la anotación. | Los dos primeros figuran como no asignables y el cálculo no se ejecuta. El tercero queda pendiente de la regla de tratamiento, sin valor preparado. |
| `RCP-001-CA29` | `clase_muestra` es `dropdown` e incluye `87` = «Sin registrar». CLI-001 devuelve «no encontrado» y no se aporta regla que lo corresponda con `87`. | Se conserva «no encontrado», sin valor preparado. El código `87` requiere una correspondencia autorizada y no hereda la regla para `99` de DS-01. |
| `RCP-001-CA39` | Se aportan negaciones con correspondencia expresa en los cuatro tipos categóricos. En un desplegable, el código `21` lleva la etiqueta «Frío» y el código `42` la etiqueta «21». Una variante aporta etiquetas «Café» y « Café » para códigos distintos. | La selección simple prepara el código de la regla de negación. La casilla se deja no marcada con su evidencia y las demás quedan indeterminadas. La cadena «21» prepara `42`. Se rechaza el diccionario con etiquetas equivalentes. |

## 8. Cuestiones abiertas

Estas decisiones siguen pendientes; la lista no afirma que todas hayan sido consultadas ni atribuye respuestas a Ceres:

- **Diccionario aplicable:** confirmar la vigencia de la [selección priorizada](variables-prioritarias-redcap.md) y obtener el diccionario exportado para comprobar claves y la dependencia cruzada de la fila 340.
- **Correspondencias clínicas:** relación entre variables y campos, contextos y ámbitos admitidos, transformaciones y responsables de validar estas reglas.
- **Estados sin valor y selección múltiple:** códigos permitidos para cada estado, tratamiento de opciones no determinadas y condiciones para incorporar resultados parciales sin modificar información ajena.
- **Dependencias y campos especiales:** reglas de incorporación adicionales a la visibilidad y tratamiento acordado de campos calculados o descriptivos.
- **Anotaciones y datos operativos:** tratamiento de `@CALCTEXT`, `@SETVALUE`, `@DEFAULT`, obligatoriedad y estados de formulario. Confirmar con la entidad las dependencias dudosas, como la de `resultado_exoma`, antes de aplicar la definición.
- **Revisión humana obligatoria:** acordar el responsable autorizado, las comprobaciones y el procedimiento institucional para resolver incidencias.
- **Incorporación posterior:** la dirección de diseño prevé API preferente y CSV alternativo tras revisión humana. Identidad, eventos o repeticiones, formato final y permisos se acuerdan en el ámbito de [INC-001](incorporacion-redcap.md).
- **Privacidad y validación:** entorno autorizado, acceso y conservación de evidencias, ejemplos de referencia y comprobaciones con el diccionario real antes de una integración.

### Sugerencias y ausencia documental

Una mención comprobable puede aportar una sugerencia de revisión sin modificar su rol ni su estado clínico. La preparación excluye menciones incompatibles por sujeto, alcance o contradicción, así como valores rechazados por las validaciones. Para alcances de actuaciones realizadas se exige respaldo documental de realización. La temporalidad libre se comprueba de forma conservadora. La sugerencia pendiente no alimenta dependencias ni exportaciones. Si coexiste con una posible codificación automática de ausencia, esa codificación queda pendiente de revisión.
