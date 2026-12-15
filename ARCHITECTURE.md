# Arquitectura del CU-04 · Extracción clínica para REDCap

El MVP es una aplicación local de un usuario. React presenta las fuentes y decisiones de revisión. FastAPI coordina la lectura documental, la inferencia con Ollama y la preparación de campos, y sirve los originales y el CSV local de investigación. El investigador agrupa los documentos de un paciente y confirma esa unidad al iniciar la ejecución.

## Estado de implementación

El modo híbrido admite PDF digitales, escaneados y mixtos, notas pegadas y colecciones. El catálogo compuesto y la revisión versionada están integrados. Los dos ejemplos del piloto conservan sus tres campos y el motor de reglas. El alta, la actualización y el CSV de destino se han ensayado con dobles. La incorporación institucional está pendiente de autorización y validación. Alcance de entrega · [Arranque del MVP](frontend/README.md#demostración-del-mvp-híbrido)

## Componentes y flujo

El diagrama describe las fronteras del pipeline. Las secciones de dominio detallan el diseño objetivo de las especificaciones, incluidos los requisitos de casillas, ocultaciones y temporalidad aún pendientes.

```mermaid
flowchart TB
    Entrada["PDF y/o notas de un paciente"] --> Orq["Recepción y orquestación"]
    subgraph DOC["DOC-001 · Preparación documental"]
        Adm["Admisión de entrada y validación de archivos"]
        Lectura["Detección por página y región · Texto digital y OCR"]
        DocRes["Organización de bloques, procedencia e incidencias"]
        Adm -->|PDF admitidos| Lectura
        Adm -->|Texto pegado| DocRes
        Adm -->|Rechazos| DocRes
        Lectura --> DocRes
    end
    DocRes --> CD["Contrato documental"]
    CD --> CLI["CLI-001 · Extracción e interpretación clínica"]
    Variables["Selección y definiciones clínicas"] --> CLI
    CLI --> CC["Contrato clínico"]
    CC --> RCP["RCP-001 · Preparación para REDCap"]
    CD -.->|Consulta de evidencias| RCP
    Config["Selección de campos, diccionario y reglas"] --> RCP
    RCP --> CR["Contrato de preparación"]
    CD ==>|Si es válido| Salida["Paquete de salida"]
    CC ==>|Si es válido| Salida
    CR ==>|Si es válido| Salida
    Orq -.->|Entrada y declaración| Adm
    Orq -.->|Coordina| CLI
    Orq -.->|Coordina| RCP
    Orq ==>|Resumen de ejecución| Salida
```

Las flechas finas continuas muestran el flujo de datos. Las punteadas distinguen las llamadas del orquestador y la consulta de evidencias. Las flechas gruesas muestran cómo el orquestador reúne el resumen y las entregas válidas disponibles, incluso si la preparación queda bloqueada. El orquestador entrega la entrada y la declaración a DOC-001 y coordina las llamadas a CLI-001 y RCP-001 según el estado de cada entrega.

### Aplicación web local

El ADR web muestra cómo se conectan el navegador, el orquestador, la revisión y la incorporación. [Diagrama general de la aplicación web](decisions/arquitectura-web.md#diagrama-general-de-la-aplicación-web)

FastAPI ejecuta el pipeline fuera del bucle de eventos y el navegador consulta el estado de la ejecución. El visor obtiene el PDF o la nota mediante rutas protegidas por sesión. FastAPI conserva por separado el resultado automático y la decisión humana, revalida el valor y las dependencias y sirve el CSV de la versión revisada. Las sugerencias del perfil asistido enlazan bloques de contexto para comprobación humana. API de ejecución · API de revisión y exportación

Cerrar o dejar caducar una ejecución revoca el acceso a sus originales y a la revisión. El backend guarda los PDF en temporales privados y limpia los restos tras un reinicio. Las preferencias se conservan entre sesiones y las credenciales se gestionan mediante el almacén nativo del usuario. [ADR web](decisions/arquitectura-web.md)

### Recepción y orquestación

Los módulos Python intercambian contratos en memoria. La solicitud reúne las fuentes, la declaración de paciente único y los campos seleccionados. Quien aporta los documentos es responsable de su agrupación. El sistema carece de identificación automática de pacientes.

El orquestador asigna una referencia única a cada ejecución, conserva las selecciones recibidas y comprueba las entregas. DOC-001 aplica la admisión documental, CLI-001 valida la selección clínica y RCP-001 comprueba la selección de campos, el diccionario y las reglas del estudio. Cada módulo comunica los motivos de su etapa. El orquestador registra sus efectos sobre el flujo.

### DOC-001 · Procesamiento documental

DOC-001 comprueba que hay al menos un PDF o texto pegado no vacío y una declaración de un único paciente. Asigna identificadores propios en orden de recepción, incluso si los nombres coinciden. Para admitir cada archivo, comprueba que tiene formato PDF, puede abrirse y contiene al menos una página. Registra motivos distinguibles para archivos vacíos, dañados, incompatibles o protegidos que impidan la apertura.

El ADR propone **PyMuPDF** para el texto digital visible y **PP-OCRv6 small** para escaneos, con **Tesseract** como contingencia en CPU. La decisión de lectura se toma por página y, cuando proceda, por región. Una página con texto digital puede contener una imagen que requiera OCR. La fusión propuesta debe conservar los bloques de ambas vías, su orden cuando sea determinable y su localización. Suprime únicamente la duplicación causada por capas superpuestas y conserva las repeticiones del original. Si falla una región, DOC-001 conserva los bloques recuperados de otras regiones de la misma página y registra el motivo, la localización y el efecto del fallo.

La etapa registra todas las páginas de los PDF admitidos, incluidas las vacías y las fallidas. En una entrada de solo texto conserva cada bloque, su orden y los intervalos de posición de los fragmentos; no inventa archivo ni página. Una página sin texto recuperado puede aportar un elemento utilizable si está descrito y localizado. La transcripción conserva el idioma y los caracteres recuperados. Cuando DOC-001 identifica una casilla, conserva su estado documental (marcada, sin marcar o indeterminada), la referencia y el localizador de los elementos y el vínculo a la etiqueta cuando pueda establecerlo. Las incidencias señalan relaciones inciertas, manuscritos ilegibles y limitaciones de lectura de tablas o casillas. DOC-001 conserva con advertencia las tachaduras legibles y omite el texto subyacente a ocultaciones opacas observables. [DOC-001](specs/ingesta-documentos.md) · [ADR de lectura](decisions/estrategia-lectura-pdf.md)

### CLI-001 · Extracción e interpretación clínica

La interfaz interna del motor recibe las definiciones clínicas y los bloques o elementos de la ejecución con sus referencias, asociaciones y limitaciones documentales. Por variable, el motor devuelve propuestas de menciones con contexto y referencias, las páginas, bloques o regiones examinados y los que quedaron fuera con su motivo. Indica si la búsqueda terminó, quedó interrumpida o truncada, o falló. CLI-001 contrasta esa cobertura con los estados e incidencias de DOC-001, verifica las evidencias y aplica los criterios clínicos. Para interpretar una casilla usa la asociación documental comunicada por DOC-001 y la conserva como indeterminada si DOC-001 carece de una asociación verificable. La interfaz permite comparar motores con las mismas entradas y casos de referencia. El puerto integrado admite reglas y el adaptador LLM con cliente inyectable. El perfil asistido del MVP pide valores y bloques de origen. El backend resuelve las referencias y la persona revisora comprueba si el contexto respalda el valor. La inferencia externa está deshabilitada. [CLI-001](specs/extraccion-datos-clinicos.md) · [ADR extracción clínica](decisions/extraccion-clinica.md)

CLI-001 solo emite **no encontrado en la documentación disponible** si consta que la búsqueda terminó sobre el contenido evaluable pertinente y carece de menciones aplicables. Una lista vacía por sí sola no acredita que la búsqueda terminó. Si una interrupción o una región sin evaluar impide determinar el dato, o si su relevancia para la variable y el ámbito no puede establecerse, comunica insuficiencia o ambigüedad. Conserva los candidatos con respaldo independiente y la limitación de cobertura. Una evidencia que no se pueda verificar provoca una incidencia y deja sin respaldo el dato afectado.

Cada resultado conserva las menciones contextuales y los candidatos, con polaridad (afirmación, negación, sospecha o indeterminación), sujeto (paciente, familiar, tercero o desconocido) y ámbito temporal. Distingue la fecha del documento de la del hecho, mantiene su precisión y separa hechos históricos de actuales, así como prescripción, administración y tratamiento previo. Agrupa repeticiones inequívocas con todas sus evidencias, mantiene relaciones inciertas y conserva alternativas ante contradicciones o cuando falta una regla de selección temporal. Un informe posterior, por sí solo, carece de prioridad. CLI-001 entrega estados clínicos y evidencias. La codificación REDCap corresponde a RCP-001.

### RCP-001 · Preparación para REDCap

RCP-001 recibe la entrega clínica, acceso de solo lectura a sus evidencias y la selección de campos, el diccionario y las reglas del estudio. El [inventario priorizado por Ceres](specs/variables-prioritarias-redcap.md) es la referencia única de campos, opciones y condiciones impresas; no acredita cobertura implementada ni evaluada. Para cada correspondencia examina el estado completo del resultado clínico, sus candidatos y menciones, polaridad, sujeto, ámbito temporal y relaciones. Ante una contradicción o selección temporal pendiente conserva las alternativas. El campo queda pendiente salvo que una regla autorizada y aplicable indique expresamente qué seleccionar a partir de los resultados ya interpretados o autorice un código para ese estado. La interpretación de las evidencias corresponde a CLI-001.

RCP-001 valida tipo, formato, opciones y códigos, unidad, precisión y restricciones. Solo aplica transformaciones expresamente definidas. Conserva los candidatos y sus evidencias si el valor de destino resulta incompatible. Identifica los campos calculados o descriptivos como no asignables y deja pendientes las anotaciones que requieren una regla específica. En una selección múltiple, cada asignación vincula la opción y su código con los resultados, menciones, evidencias y correspondencia que la sustentan. Las opciones sin respaldo quedan indeterminadas. La incorporación del conjunto parcial requiere una regla expresa.

Una vez preparados los valores locales, RCP-001 registra por separado las dependencias de visibilidad e incorporación. Cada dependencia conserva la regla, los valores o estados utilizados y el resultado **cumplida**, **incumplida** o **no evaluable**, con el motivo cuando proceda. Una condición circular, ininterpretable o sin datos utilizables queda no evaluable y la aplicabilidad pendiente de determinar. En una conjunción, una parte acreditada como falsa hace falsa la expresión aunque otra sea desconocida; una opción de cirugía marcada no descarta la de quimioterapia en un campo de casillas múltiples. «No consta tras búsqueda completa», «negación documentada», «no aplica» y «pendiente de revisión» se conservan como situaciones distintas; el silencio no equivale a «No». El código 555 = No disponible exige una regla por campo. Una regla explícita de exclusión aplicable deja la incorporación **excluida**. En ausencia de exclusión, la incorporación queda **pendiente** si una dependencia aplicable es no evaluable o falta una regla de incorporación necesaria, incluso cuando se cumpla la visibilidad. Una asignación es **proponible** cuando está validada y las condiciones aplicables de incorporación están resueltas a su favor. El valor validado localmente se conserva para revisión. Por decisión de diseño, la revisión humana es obligatoria antes de la API o el CSV de destino. El procedimiento, los permisos y la incorporación efectiva requieren acuerdo con la entidad. [RCP-001](specs/exportacion-redcap.md)

## Contratos y validación

El recorrido digital usa los contratos de [`src/cu04/contracts/`](src/cu04/contracts/). Las PoC mantienen sus rutas de importación mediante reexportaciones. El ADR propone **Pydantic v2** para los contratos Python, **JSON** cuando se necesite serializar o intercambiar y **validadores propios** para las invariantes. Los modelos anidados reducen el código de carga manual comparado en las PoC con `dataclasses`. JSON es una representación de intercambio de estos contratos. El formato final de incorporación a REDCap se decidirá aparte. [ADR de formato intermedio](decisions/formato-intermedio.md)

| Frontera | Información que circula |
|---|---|
| **DOC-001 → CLI-001** | Identidad de la entrega y estado global de la entrada. PDF en orden con archivo y estado de admisión, páginas físicas desde 1 con naturaleza y estado de lectura; texto pegado con bloque, orden e intervalos de posición. Los fragmentos o elementos descritos conservan identificador y localización según su fuente. Estados y asociaciones documentales de los elementos e incidencias con motivo, efecto y procedencia. |
| **CLI-001 → RCP-001** | Referencia a la entrega documental exacta y un resultado por variable solicitada. Incluye definición, estado de evaluación e interpretación, candidatos y menciones contextuales, sujeto, polaridad, fechas y su precisión, relaciones, cobertura e incidencias. Cada evidencia identifica el fragmento o descripción y la parte que sustenta: archivo, página y fragmento en PDF; bloque, intervalo de posición y fragmento en texto pegado. |
| **Salida de RCP-001** | Referencia a la entrega clínica y un resultado por campo solicitado. Incluye diccionario, definición, correspondencias y validaciones aplicadas o motivo de su ausencia. Conserva por separado los candidatos de origen y el valor preparado, con procedencia por opción cuando proceda. Incluye estados clínicos y de preparación, dependencias con sus datos de evaluación, incidencias y decisión de incorporación con su motivo. |

Cada entrega se comprueba en tres niveles.

1. **Estructura.** El modelo Pydantic comprueba tipos, atributos, estados admitidos y formatos en modo estricto. La frontera valida también las entregas recibidas en memoria. Una instancia Pydantic ya construida puede haber sido modificada y requiere una comprobación de su contenido antes de publicarse.
2. **Integridad y coherencia.** En el diseño objetivo, los validadores comprueban identificadores únicos en su ámbito, identidad de las entregas enlazadas, correspondencia entre selección y resultados y coincidencia de cada evidencia con su fuente dentro de la cobertura declarada. DOC-001 comprueba el estado global en el orden de su spec, a partir de la admisión, el contenido efectivo y las incidencias. Un archivo rechazado carece de contenido atribuible. Un bloque con texto recuperado no vacío o un elemento descrito y localizado impide declarar **sin contenido utilizable**. Una negación documentada exige una mención negada con evidencia y un campo proponible exige valor validado y condiciones de incorporación resueltas.
3. **Validación funcional.** DOC-001 decide la admisión y qué contenido puede recuperar. CLI-001 determina si lo citado sustenta el hecho, el sujeto y el contexto. RCP-001 aplica las correspondencias y restricciones suministradas por el estudio. La coincidencia de una cita con el original recuperado acredita su procedencia. El juicio sobre lo que sustenta corresponde a CLI-001.

## Incidencias y ejecución parcial

El resumen del orquestador distingue bloqueos, fallos y entregas válidas. El piloto web informa del estado y la última etapa iniciada y ofrece resultados del recorrido completado. El CLI actual entrega el paquete al completar el pipeline.

Cada módulo comunica las incidencias que detecta, con motivo, efecto y referencia al nivel más preciso disponible. El paquete conserva todas las entregas válidas, incluidas las que contienen resultados pendientes. El resumen distingue etapas **ejecutadas con entrega válida**, **bloqueadas** por sus entradas o configuración y **fallidas** al ejecutar o validar su entrega. Para una etapa sin entrega, el resumen indica el motivo y las referencias de las variables o campos afectados si se conocen. Esas referencias son parte del desenlace de ejecución, sin estados clínicos ni asignaciones de destino.

| Situación | Motivo y entregas disponibles |
|---|---|
| Entrada vacía, sin declaración o declarada de varios pacientes | DOC-001 entrega **entrada no admitida** con el motivo. CLI-001 lo conserva en un aviso de bloqueo, sin invocar el motor. RCP-001 queda bloqueado. El paquete contiene la entrega documental y el resumen. |
| Entrada admitida con todos los PDF rechazados individualmente | DOC-001 registra el rechazo y motivo de cada archivo. El estado global es **sin contenido utilizable** y se aplica el tratamiento de la fila siguiente. |
| Entrada admitida sin contenido utilizable | DOC-001 conserva páginas y motivos cuando consten. Con una selección válida, CLI-001 entrega **información insuficiente** para las variables definidas, sin invocar el motor. RCP-001 conserva la causa para cada campo que dependa de esas variables. |
| Fallo localizado de archivo, página o región con contenido útil independiente | DOC-001 entrega **procesado con incidencias**. CLI-001 analiza el contenido evaluable y comunica la cobertura real. RCP-001 conserva la limitación junto al dato afectado y continúa con los campos independientes. |
| Selección de variables ausente o vacía | Si falta, CLI-001 comunica configuración incompleta, queda bloqueado y no entrega contrato. RCP-001 queda bloqueado por falta de entrada clínica. Si está vacía, CLI-001 comunica que no hay variables para extraer y entrega cero resultados. RCP-001 indica qué campos carecen del resultado necesario. |
| Selección de campos ausente o vacía | Con entrega clínica válida, RCP-001 comunica configuración incompleta si falta la selección y queda bloqueado. Si está vacía, entrega una preparación válida con cero campos y comunica ese motivo. |
| Selección de campos no vacía y diccionario ausente | Con entrega clínica válida, RCP-001 entrega un resultado **pendiente** por cada campo seleccionado, con el motivo de configuración incompleta y sin valor preparado. |
| Definición clínica, definición de campo o correspondencia insuficiente | CLI-001 registra la variable **no evaluable por definición insuficiente**. RCP-001 deja pendiente el campo que la requiere, o el campo cuya definición o correspondencia falta. Las etapas conservan sus resultados independientes. |
| Búsqueda incompleta o fallo del motor | CLI-001 conserva la evidencia independiente si dispone de una respuesta parcial comprobable, con la cobertura y el motivo de la interrupción. Si un fallo inesperado impide formar una entrega clínica válida, CLI-001 comunica el fallo, RCP-001 queda bloqueado y se conserva DOC-001. |
| Fallo inesperado de etapa, entrega inválida o esquema o versión incompatible | El orquestador comunica el fallo con el motivo disponible o un diagnóstico técnico de la etapa, bloquea a los consumidores y conserva las entregas anteriores válidas. Las incompatibilidades locales de un candidato o campo se expresan dentro de una entrega válida cuando el módulo puede aislarlas. |

Se comprueba primero el desenlace de la etapa de la que depende cada llamada. Con esa entrada disponible, el módulo correspondiente valida su configuración. CLI-001 verifica la definición de cada variable antes de informar de insuficiencia por falta de contenido. RCP-001 comprueba la selección antes del diccionario, que solo se necesita para preparar una selección no vacía.

## Trazabilidad y acceso a evidencias

Para cada valor preparado, RCP-001 conserva las referencias al resultado clínico y a las menciones que originan el valor, además de la definición y la regla aplicadas. La cadena se recorre de **campo → resultado y mención de CLI-001 → evidencia → entrada de DOC-001 → archivo, página y fragmento (PDF), o bloque, posición y fragmento (texto pegado)**. Los identificadores se interpretan dentro de su entrada y de sus ámbitos documentales. Si una evidencia sustenta el hecho y otra su fecha, se conservan ambas con su función. Un estado sin candidato conserva cobertura y motivos. Si una regla autoriza codificar un estado de ausencia, su fundamento es el resultado, la cobertura y la regla.

La entrega de DOC-001, incluidos sus bloques, elementos e incidencias, se publica validada e inmutable. Se identifica por la referencia de ejecución y la referencia de entrega. Si se reconstruye con cambios, recibe otra identidad. CLI-001 enlaza la entrega documental que consumió y RCP-001 verifica que su consulta de solo lectura corresponde a esa misma entrega. Un índice en memoria sobre ese artefacto basta para resolver las referencias sin reabrir el PDF.

CLI-001 comprueba que cada cita textual sea un fragmento literal no vacío del bloque identificado y, en texto pegado, que coincida exactamente con el intervalo de posiciones indicado y que una evidencia descriptiva coincida con la descripción documental registrada para su elemento. El contrato clínico comprueba las referencias y coteja el fragmento contra el elemento de la entrada documental. RCP-001 comprueba esa correspondencia al resolver las evidencias utilizadas para preparar un valor. Si alguna fuente necesaria no puede verificarse, registra la incidencia y deja el campo afectado sin validar.

**Revisión intermedia.** Ceres valoró favorablemente mostrar cada valor propuesto junto al fragmento del que procede. La interfaz muestra el campo, el valor, el estado y la procedencia disponible. En PDF abre el archivo y la página. En notas abre el bloque original y resalta el intervalo cuando consta una cita verificada. El diseño exige revisión humana antes de generar un CSV de destino o enviar por API. Quedan por acordar el rol autorizado y el procedimiento con la entidad. Las tres fichas ProyectoPGx cumplimentadas, disponibles localmente, muestran la salida esperada; para convertirlas en referencia de evaluación falta vincularlas con sus documentos de origen y verificar qué respalda cada valor. No se incorporan fichas ni citas clínicas reales al repositorio.

Para pruebas sintéticas se propone un paquete autocontenido con el resumen, las entregas válidas, la configuración efectiva y la referencia de versión de los validadores. Así se pueden repetir las comprobaciones de las entregas. La PoC de RCP-001 conserva una instantánea clínica y la compara con su entrada. La resolución de la cadena completa requiere además la entrega de DOC-001. La conservación de entregas y originales con datos reales queda por acordar con la entidad. [Consecuencias y trabajo pendiente del ADR de formato](decisions/formato-intermedio.md#consecuencias)

## Versionado y compatibilidad

Como propuesta de arquitectura, cada entrega identificará el esquema de su frontera y una versión `mayor.menor` en los metadatos del contrato. Se registrarán aparte las referencias a la configuración clínica, al diccionario y a las reglas utilizadas. Así se puede reproducir una comprobación con la misma configuración aunque esta cambie sin que cambie la estructura del contrato.

El consumidor identifica esquema y versión antes de interpretar el contenido y declara las versiones admitidas. Para cada versión se selecciona el modelo correspondiente y se aplican las comprobaciones estrictas, incluidas las de referencias a entregas de la misma ejecución. Se conserva la política experimental `extra="forbid"` y el rechazo de estados desconocidos. Un campo opcional conocido puede faltar si el modelo lo permite. Si un productor añade ese campo y lo envía, un lector anterior estricto lo puede rechazar. Los cambios aditivos se publican con versión menor y requieren soporte explícito antes de emitirla. Los cambios de estructura o significado incompatibles incrementan la versión mayor. Se actualizan primero los lectores y sus pruebas de compatibilidad, después los productores. Una combinación desconocida se rechaza con un motivo explícito, sin descartar propiedades o reinterpretar estados.

RCP distingue la forma histórica `"1"` y la preparación revalidada `"2.0"`. La decisión aprobada para [texto pegado](docs/investigacion-texto-pegado.md#43-lectores-y-contratos-afectados) introduce DOC `1.1`, CLI `1.2`, RCP `1.1` y `2.1` y HTTP `1.1` de forma aditiva. Las variantes PDF conservan los lectores y serializaciones históricos.

La salida del recorrido digital identifica el contrato clínico como `1.1` al añadir `desenlace_busqueda`. Los lectores actualizados conservan un desenlace omitido como desconocido. Para sostener «no encontrado», el resultado debe declarar una búsqueda terminada y cobertura utilizable.

## Recorrido sintético

Este ejemplo describe el recorrido objetivo con multi-PDF, OCR y reglas DS-01. Para la entrada ficticia `E1` se aportan dos PDF válidos y la declaración de un único paciente. En `D1/1/B1` DOC-001 recupera «En la valoración del 3 de marzo de 2026 se descarta afección Alfa en el paciente». En el escaneo `D2/1/B1` recupera «El 3 de marzo de 2026 se registra un valor de 125 u para el marcador Gamma». DOC-001 conserva la etiqueta de la prueba Épsilon en `D2/1/B2` y localiza la región del resultado manuscrito ilegible. Devuelve **procesado con incidencias**.

La selección clínica pide Alfa y Gamma en esa valoración, Delta en el contenido evaluable y el resultado de la prueba Épsilon. CLI-001 devuelve una **negación explícita documentada** de Alfa (`C1`, con `D1/1/B1`) y un candidato respaldado de Gamma (`C2`, 125 u, con `D2/1/B1`). Para Delta consta una búsqueda completada sobre el contenido evaluable pertinente, sin mención aplicable. La región ilegible está identificada como resultado de Épsilon. Delta queda **no encontrado** con cobertura declarada y sin candidato. Épsilon queda **información ambigua o insuficiente**, con la etiqueta y la incidencia de lectura.

La preparación usa un diccionario **completamente ficticio**. `alfa_presente` y `gamma_valor` toman sus definiciones sintéticas de DS-01. `delta_presente` y `epsilon_resultado` son campos añadidos solo para este ejemplo. Ningún código ni correspondencia de esta tabla se atribuye al estudio real. [Diccionario sintético DS-01](specs/exportacion-redcap.md#diccionario-sintético-de-referencia-ds-01)

| Campo solicitado y regla sintética | Resultado de RCP-001 |
|---|---|
| `alfa_presente` admite `1` para afirmación confirmada y `0` para negación explícita aplicable. | **Validado y proponible** según la regla suministrada, con valor `0` y cadena `alfa_presente → C1 → D1/1/B1`. |
| `gamma_valor` admite números de 0 a 100 u. | **Incompatible** por rango. Conserva `C2`, 125 u y su evidencia. Sin valor preparado. |
| `delta_presente` exige afirmación o negación documentada y carece de código de ausencia. | **Sin dato para preparar**, con el resultado «no encontrado», su motivo y cobertura. |
| `epsilon_resultado` exige un resultado numérico con evidencia. | **Pendiente de resolución**, con referencia a la etiqueta, la región ilegible y la incidencia. Sin valor preparado. |

El resultado estructurado conserva los cuatro campos. Su propuesta de incorporación contiene únicamente `alfa_presente = 0`, vinculada a su regla y evidencia.

## Evidencia disponible y decisiones abiertas

Las decisiones de lectura y extracción se apoyan en el baseline OCR, la comparación de perfiles asistidos y el ensayo de lectura visual. Las pruebas de contratos y el recorrido sintético comprueban trazabilidad, revisión y exportación. La evaluación clínica independiente, las reglas institucionales y los límites de representación se recogen por separado. [Evaluaciones](docs/README.md#evaluaciones) · Trabajo futuro
