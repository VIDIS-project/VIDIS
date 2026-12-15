# DOC-001 — Ingesta y procesamiento de documentación clínica

## 1. Identificación y propósito

| Referencia | Descripción |
|---|---|
| Identificador | `DOC-001` |
| Proyecto | CU-04 — Extracción y estructuración de información clínica para REDCap |
| Propósito | Recibir documentación de un único paciente y producir contenido procesable con referencias de procedencia y limitaciones de lectura. |
| Consumidor del resultado | `CLI-001`, extracción e interpretación de información clínica. |
| Marco de alcance | [README del proyecto](../README.md) |
| Referencia de evaluación | [Entrega 1](https://github.com/usc-gria/piia2-26/blob/main/evaluacion/entrega-1.md) |

Esta spec desarrolla la **propuesta funcional del equipo**, pendiente de validación con la entidad. Las obligaciones expresadas como «debe» definen el comportamiento propuesto para su implementación y aceptación; no representan decisiones ya confirmadas por Ceres Fernández Rozadilla. La sección 6 distingue los hechos confirmados de las propuestas y los supuestos.

El CLI admite varios PDF con declaración de paciente único y guarda las entregas válidas y el resumen. DOC-001 lee capas digitales y aplica OCR local a escaneos y regiones de imagen. El modo híbrido de la web combina PDF y notas, con acceso a los originales. Recorrido de escaneados · [Evaluaciones de OCR y manuscritos](../docs/README.md#evaluaciones)

## 2. Motivación y problema que resuelve

La documentación clínica disponible combina texto digital, páginas escaneadas y elementos cuya lectura puede ser incompleta. Entregar esos archivos sin preparación obligaría al componente de extracción clínica a resolver también la lectura documental y dificultaría localizar el origen de los resultados.

DOC-001 concentra esa preparación: recupera contenido, conserva sus límites documentales y comunica qué partes presentan dificultades. Así, CLI-001 puede analizar la información disponible sin confundir la ausencia de texto recuperado con la ausencia de información clínica en el original. La recuperación documental no determina la validez clínica del contenido.

## 3. Alcance funcional

**Incluido en la propuesta:**

- Recepción de uno o varios PDF, o de un bloque de texto pegado no vacío, asociados a una entrada de un único paciente. El incremento de colección amplía el alcance a fuentes combinadas o a varias notas.
- Validación de las condiciones de admisión y de la posibilidad de abrir cada archivo.
- Recuperación de texto digital y tratamiento de contenido escaneado o mixto, incluso dentro de una misma página.
- Conservación de la separación, orden y procedencia de documentos, páginas y bloques recuperados.
- Señalización de contenido no recuperado, limitaciones y errores, manteniendo el contenido utilizable cuando el fallo sea parcial.
- Preparación de una representación intermedia para CLI-001. La arquitectura y el ADR de formato intermedio describen la propuesta técnica.

**Fuera del alcance:**

- Identificación automática del paciente y comprobación clínica de que los documentos pertenecen a la misma persona.
- Admisión inicial de DOCX o carpetas como formatos de entrada. El texto copiado y pegado sí forma parte de la entrada propuesta; no se exige una integración técnica concreta con el portapapeles.
- Interpretación de diagnósticos, negaciones clínicas, vigencia temporal o contradicciones entre hechos, responsabilidad de CLI-001.
- Traducción, reconstrucción de texto ilegible o deducción de valores a partir de casillas o campos vacíos.
- Generación de variables, códigos o campos de REDCap, responsabilidad de RCP-001; acceso directo a IANUS o escritura en REDCap.

## 4. Entradas y resultados esperados

### Entrada

Para admitir una entrada se requiere al menos un PDF aportado o un bloque de texto pegado no vacío, y una declaración de quien los aporta de que corresponden a un único paciente. **Exigir esa declaración es una propuesta del equipo**, no un procedimiento confirmado por la tutora. IANUS exporta informes en PDF y parte de la información se copia a mano, según Ceres. Una colección permite combinar PDF con texto o reunir varias notas en una ejecución. Los recorridos de PDF y texto simple conservan sus contratos. No se requieren identificadores personales adicionales.

La extensión del archivo no basta para admitirlo: debe poder reconocerse y abrirse como PDF, con al menos una página. Los archivos de cero bytes, los PDF dañados, los formatos incompatibles y los PDF cuyo contenido no pueda abrirse por protección deben producir un resultado de validación explícito. No se propone gestionar contraseñas en este alcance.

### Colección de fuentes

La bandeja ordena PDF y notas confirmadas bajo una declaración de paciente único. Incorporar, editar o quitar una fuente requiere renovar la declaración. El editor permite confirmar o descartar su borrador antes del envío. Una colección adopta DOC-001 `1.2`, modalidad `coleccion`, y conserva el orden global y contadores independientes Dn y Tn asignados al admitir. Mantener el ID de los PDF rechazados e indicar su incidencia. Admitir hasta cuatro notas, con límites configurables de 8.000 puntos de código por nota y 8.000 acumulados. Los límites de PDF y la conservación exacta de cada nota mantienen las garantías de sus lectores. H1, H6 y H7 describen el orden alternado, la admisión en RAM y la conservación de los lectores previos. [Casos de colección](../docs/investigacion-ingesta-hibrida.md#7-aceptación-propuesta)

### Representación intermedia

El resultado debe ofrecer funcionalmente, sin imponer un esquema de datos:

| Nivel | Información necesaria |
|---|---|
| Entrada | Referencia de la entrada, relación de documentos recibidos y resultado global del procesamiento. |
| Documento | Referencia inequívoca dentro de la entrada, correspondencia con el archivo recibido, posición en el conjunto, estado de validación o indicación de que quedó sin validar por rechazo general, y número de páginas si puede determinarse. |
| Texto pegado | Referencia de bloque y orden de recepción dentro de la entrada; texto preservado y posiciones de los fragmentos. En una entrada de solo texto no se inventan archivo ni página. |
| Página | Número de página física del PDF, comenzando por 1; naturaleza del contenido detectado —digital, escaneado, mixto o no determinada—; contenido recuperado y estado de recuperación. |
| Bloque recuperado | Texto o descripción documental del elemento y orden de lectura cuando pueda establecerse. Para PDF, archivo, página física y fragmento o elemento localizado; para texto pegado, bloque, intervalo de posición y fragmento literal. |
| Incidencia | Motivo de rechazo, error o limitación; documento, página y región afectados cuando puedan localizarse; efecto sobre la disponibilidad del contenido. |

Los textos y las descripciones de elementos deben distinguirse. Una descripción como «casilla de estado indeterminado» no puede presentarse como transcripción del original. No se exige conservar los archivos originales, imágenes o recortes en esta representación; su almacenamiento y acceso están pendientes de acuerdo.

El [incremento aprobado de texto pegado](../docs/investigacion-texto-pegado.md) admite un solo bloque por ejecución, con ID `T1` y orden 1. Su original es la cadena recibida por el servidor tras decodificar el JSON del formulario. Se preservan espacios, tabulaciones, saltos y composición Unicode. Los intervalos se expresan en puntos de código Unicode, desde cero y con extremo final excluido. El límite de admisión provisional, 8.000 puntos de código, es configurable e independiente del presupuesto del motor. El exceso se rechaza antes de inferir y el bloque admitido se conserva íntegro. La variante documental `DOC-001 1.1` identifica texto pegado explícitamente. Las formas PDF históricas conservan su estructura.

Para texto pegado, la posición es un intervalo de caracteres del bloque original, contado desde cero y con extremo final excluido. El fragmento citado debe coincidir literalmente con ese intervalo. Si se conserva una versión normalizada para búsqueda, la evidencia sigue resolviendo contra el texto original preservado.

Se proponen los siguientes estados de página:

- **Contenido disponible:** se ha recuperado contenido sin limitaciones detectadas; no certifica exactitud ni exhaustividad.
- **Recuperación limitada:** existe contenido recuperado y alguna limitación detectada o algún elemento que no se ha podido interpretar documentalmente.
- **Sin texto recuperado:** no se ha obtenido texto; debe acompañarse del motivo conocido o de la indicación de que no se ha podido determinar. No equivale a ausencia de datos clínicos.
- **Error de procesamiento:** un fallo impide procesar la página.

Los estados se asignan por este orden: error que impide procesar; sin texto recuperado si no hay transcripción, aunque existan descripciones de elementos; recuperación limitada si hay texto e incidencias de lectura; contenido disponible en los demás casos. Las descripciones y advertencias se conservan junto al estado, sin convertirlas en texto transcrito. Una página no procesada por un fallo del documento conserva su referencia y ese motivo como error de procesamiento.

El resultado global distingue **procesado sin incidencias detectadas**, **procesado con incidencias**, **sin contenido utilizable** y **entrada no admitida**, conforme a las reglas de la sección 5. Estos estados describen el procesamiento, no la fiabilidad clínica.

A efectos de estos estados, existe contenido utilizable si hay al menos un bloque con texto recuperado no vacío o un elemento documental descrito y localizado, como una casilla cuyo estado se ha distinguido. Las referencias, los estados y los mensajes de incidencia por sí solos no cuentan como contenido utilizable. Esta definición no prejuzga su relevancia para una variable clínica.

## 5. Comportamiento funcional

### 5.1. Recepción y validación

1. Comprobar que se ha aportado al menos un PDF o texto pegado no vacío y la declaración de un único paciente. Una entrada vacía, sin esa declaración o declarada como correspondiente a varios pacientes no se admite ni se procesa; se comunica la condición incumplida.
2. Asignar referencias que distingan los documentos, incluso cuando tengan el mismo nombre, y los bloques de texto pegado; conservar su orden de recepción.
3. Validar cada archivo por separado. Un archivo rechazado debe figurar en el resultado con su motivo, sin texto atribuido a él. Su rechazo no impide procesar otros PDF admitidos de la misma entrada.
4. No deducir la identidad del paciente ni dar por comprobada su pertenencia documental a partir de la declaración. Esta responsabilidad corresponde a quien prepara la entrada.

### 5.2. Recuperación y organización del contenido

1. Examinar las páginas para recuperar texto digital y tratar el contenido que requiera lectura de imágenes. La existencia de texto digital no permite omitir automáticamente las imágenes de la misma página.
2. Mantener el idioma y los caracteres recuperados, incluidos los acentos del francés, sin traducir ni normalizar terminología clínica.
3. Conservar los límites y el orden de documentos y páginas. Dentro de la página, preservar la separación de bloques, etiquetas y campos cuando pueda determinarse su relación; si el orden o la asociación son inciertos, comunicar esa limitación.
4. Evitar presentar dos veces el mismo contenido por haberlo obtenido de una imagen y de su capa textual superpuesta. Las repeticiones existentes en el original, incluidas las de páginas diferentes, deben conservarse; decidir su relevancia clínica corresponde a CLI-001.
5. Vincular cada bloque a su procedencia. No fusionar contenido de distintos documentos o páginas sin mantener las referencias de cada parte.

### 5.3. Elementos complejos y dificultades de lectura

| Elemento | Comportamiento propuesto |
|---|---|
| Formularios y tablas | Conservar etiquetas, contenido y relaciones reconocibles. Si no puede determinarse qué contenido corresponde a cada campo o celda, señalarlo y no inventar la asociación. |
| Casillas | Distinguir, cuando pueda determinarse visualmente, marcada, sin marcar y estado indeterminado. Si esta capacidad no está soportada, indicar la limitación. Una casilla sin marcar no se convierte en un valor clínico negativo. |
| Manuscritos | Conservar la transcripción si se obtiene una lectura utilizable y señalar las regiones detectadas cuya lectura sea incompleta, ilegible o no soportada. El alcance inicial exige comunicar esa limitación en un caso controlado. La capacidad de transcribir manuscritos queda pendiente de evaluación. No completar palabras por plausibilidad clínica. |
| Tachaduras y zonas ocultas | Conservar el texto tachado que siga siendo visualmente legible, con advertencia, sin decidir su vigencia clínica. En una zona tapada por una ocultación opaca, no propagar texto de capas subyacentes aunque sea extraíble: señalar la región y su limitación, sin reconstruir su contenido. Esta distinción es una propuesta de tratamiento, no una garantía de detectar todas las ocultaciones. |
| Contenido ilegible o estructura incierta | Localizar la dificultad a nivel de página o región, conservar las partes recuperadas y comunicar la limitación sin generar texto sustitutivo. |

Estas obligaciones no presuponen detección infalible de todas las dificultades. La cobertura sobre manuscritos, idiomas, casillas y alteraciones requiere evaluación específica; cuando una capacidad no esté soportada debe constar en el resultado de los documentos a los que pueda afectar, sin presentarlos como completamente interpretados.

**Incremento propuesto a partir de #87, no implementado:** si se localiza una etiqueta de formulario y su zona de valor visible no produce texto útil, emitir una limitación localizada que conserve etiqueta, página y contexto sin inventar el valor. DOC-001 no decide si la etiqueta corresponde a una variable REDCap ni si otra fuente resuelve el campo. Caso sintético de diseño: `TIPO DE TUMOR:` impreso junto a un valor manuscrito ficticio que el detector omite; la salida conserva la etiqueta y señala la zona sin transcripción. Esta señal no detectaría etiquetas también omitidas, notas libres ni valores reconocidos incorrectamente como otro texto.

### 5.4. Resultado y fallos parciales

- Cada documento admitido conserva una referencia a todas sus páginas, incluidas las vacías y las que fallen. Una página sin texto no debe desaparecer ni alterar la numeración de las restantes.
- Cada bloque de texto pegado conserva su texto y una referencia estable; las citas se verifican contra un intervalo de posiciones del bloque. Un bloque vacío no aporta contenido utilizable.
- Un error localizado no debe eliminar el contenido recuperado de otras páginas o documentos. Si un fallo impide continuar con un documento, se indica qué páginas han quedado sin procesar; se continúa con los demás documentos admitidos.
- Una página legítimamente vacía no constituye por sí sola una incidencia, pero debe aparecer como **sin texto recuperado**.

El estado global se asigna aplicando estas reglas en orden:

1. Si se incumplen las condiciones generales de 5.1, el resultado es **entrada no admitida**.
2. Si se cumplen, pero ningún PDF, página o bloque pegado aporta contenido utilizable, el resultado es **sin contenido utilizable**, con los motivos correspondientes. Esto incluye PDF rechazados o páginas vacías sin texto pegado utilizable.
3. Si existe contenido utilizable y hay algún rechazo, error, limitación o página pendiente de procesamiento, el resultado es **procesado con incidencias**.
4. En los demás casos, todas las páginas se han procesado, existe contenido utilizable y el resultado es **procesado sin incidencias detectadas**.

DOC-001 devuelve su resultado documental también ante un rechazo general o cuando no hay contenido utilizable. En el rechazo general identifica la condición de admisión incumplida y los archivos recibidos, si los hay, sin atribuirles una validación individual que no se realizó. Si la entrada cumple las condiciones generales y todos los archivos se rechazan individualmente, se conservan los motivos de cada archivo. El resumen de ejecución comunica por separado el bloqueo de las etapas posteriores.

## 6. Restricciones y supuestos

### Requisitos y contexto confirmados

- La unidad de entrada corresponde a un único paciente.
- Según Ceres, IANUS exporta informes en PDF y otra información se copia manualmente; se contempla la entrada de solo texto pegado.
- Se dispone de PDF heterogéneos con texto digital, escaneos, formularios, casillas, manuscritos, tachaduras y texto parcialmente oculto; hay documentos en distintos idiomas, incluido el francés.
- La lectura completa no está garantizada. La tecnología de procesamiento sigue siendo una propuesta técnica pendiente de revisión del equipo. [Estrategia de lectura PDF](../decisions/estrategia-lectura-pdf.md)

### Observaciones de la inspección documental

| Observación | Límite de la comprobación |
|---|---|
| Páginas con imagen y sin texto extraíble y otras con texto extraíble sin imágenes. | La falta de texto extraíble no demuestra que la imagen sea ilegible. |
| Objetos de texto e imagen en la misma página. | Una imagen puede ser un logotipo. La coexistencia no demuestra que haya texto clínico escaneado junto al digital. |
| Contenido textual en francés. | La observación no acredita cobertura de lectura de todas las páginas o idiomas. |
| Páginas con el mismo texto extraíble. | La repetición no permite decidir si las páginas corresponden a acontecimientos distintos ni su relevancia clínica. |
| Una página sin objetos de texto, imagen ni dibujo. | El vacío documental se distingue de una página de imagen sin transcripción. |

La inspección se ha limitado a la estructura y al texto extraíble; no se han verificado visualmente formularios, estados de casillas, manuscritos, tachaduras ni legibilidad de imágenes. Esas dificultades se mantienen como contexto comunicado por el equipo y capacidades pendientes de evaluación. Tampoco se equipara un rectángulo oscuro que se solape geométricamente con texto a una ocultación: puede ser un fondo y requiere comprobar su presentación visual.

### Decisiones de alcance propuestas por el equipo

- Admisión de PDF o texto pegado, declaración de un único paciente y validación por archivo cuando corresponda. La colección de fuentes está aprobada para implementación y su habilitación sigue la hoja de ruta.
- Representación intermedia con trazabilidad, estados e incidencias, y conservación de los resultados ante fallos parciales.
- Separación entre recuperación documental, interpretación clínica y estructuración para REDCap.
- Los criterios de la sección 7 verifican este contrato propuesto; no equivalen a umbrales de calidad aprobados por la tutora.

### Supuestos de funcionamiento

- Quien aporta la documentación conoce su procedencia y prepara el conjunto de un único paciente. La declaración no permite detectar automáticamente una mezcla accidental.
- CLI-001 tendrá acceso al contenido y a sus limitaciones de forma conjunta. Una página sin texto recuperado no podrá tratarse como prueba de ausencia de una variable clínica.
- Los documentos sintéticos de aceptación podrán contar con un resultado de referencia explícito, independiente de la salida del sistema.

### Privacidad y decisiones técnicas pendientes

No se incorporarán historias clínicas ni fragmentos reales a esta spec, al repositorio o a las pruebas de aceptación descritas. Los ejemplos serán sintéticos y no derivados de pacientes identificables. Los mensajes de error deben permitir localizar la incidencia mediante referencias, sin reproducir contenido clínico como diagnóstico técnico.

El entorno autorizado, los accesos, la conservación o eliminación de originales y resultados, el tratamiento de archivos temporales y la posible utilización de servicios externos deben acordarse con la entidad. Esta spec no autoriza el envío de documentación sanitaria a proveedores ni fija políticas de almacenamiento. Tampoco fija modelos, herramientas, arquitectura, tamaños máximos, tiempos de respuesta o niveles de precisión no acordados.

## 7. Criterios de aceptación

Todos los escenarios utilizan archivos **sintéticos**, preparados para la verificación; esta spec describe sus características, sin crear los archivos ni implementar pruebas. Cada escenario registra la entrada y la salida de referencia antes de ejecutar el sistema. Salvo indicación contraria, se aporta la declaración de un único paciente y el resultado se comprueba en la representación intermedia, sin depender de una interfaz concreta.

En las comprobaciones textuales de CA01 a CA03 y CA05 solo se permite normalizar espacios y saltos de línea; deben conservarse palabras, acentos, números y orden. Son verificaciones de casos controlados, no porcentajes de precisión aplicables a documentación clínica real.

| Identificador | Escenario sintético | Resultado observable exigido |
|---|---|---|
| `DOC-001-CA01` | PDF digital de dos páginas, con una sola línea por página: «DOCUMENTO ALFA 001» y «DOCUMENTO ALFA 002». | Se recuperan ambas líneas, cada una en su página y en ese orden; hay dos páginas registradas y ningún texto adicional atribuido al original. |
| `DOC-001-CA02` | En una página blanca de 420 × 320 puntos se compone «DOCUMENTO BETA 003» en Helvetica regular de 20 puntos, negro, con inicio y línea base en (36, 80) puntos desde la esquina superior izquierda. Se rasteriza la página completa a 240 ppp, se guarda como PNG y se coloca como única imagen en la página 1 del PDF de prueba, al mismo tamaño físico y sin capa textual. | Se recupera exactamente «DOCUMENTO BETA 003», con la normalización indicada y referencia a la página 1. |
| `DOC-001-CA03` | PDF mixto: página 1 con texto digital «BLOQUE DIGITAL 004»; página 2 con imagen de «BLOQUE ESCANEADO 005»; página 3 con texto digital «CABECERA 006» y una imagen no superpuesta de «ANEXO 007». | Se recuperan las cuatro líneas en sus páginas y en el orden descrito. La página 3 conserva ambos bloques y se identifica como mixta. |
| `DOC-001-CA04` | Dos PDF llamados `informe.pdf`, cada uno con dos páginas y un marcador por página; uno de los marcadores se repite deliberadamente en ambos documentos. | Los documentos tienen referencias distintas; cada bloque remite al documento y página esperados. Se conserva el marcador repetido en ambos orígenes, sin fusionarlos. |
| `DOC-001-CA05` | PDF digital con la línea «Texte synthétique : été, garçon, cœur.» y otra con «SIN TRADUCCIÓN». | Ambas líneas se recuperan en el idioma original, conservando los caracteres indicados y sin traducción ni sustitución de términos. |
| `DOC-001-CA06` | PDF con una página legible, una página de imagen con los fragmentos legibles «INICIO» y «FIN» y una franja opaca que corta otros renglones dejando trazos interrumpidos visibles a ambos lados, y otra página legible. La parte tapada no tiene texto subyacente recuperable. | Se conserva el contenido de las páginas 1 y 3 con su numeración original. En la página 2 se recuperan «INICIO» y «FIN», se localiza la región con ocultación visible y se señala su limitación de lectura, sin reconstruir la parte tapada. Esa página figura con recuperación limitada y el resultado global es procesado con incidencias. |
| `DOC-001-CA07` | Archivo de cero bytes y, en una entrada independiente, un PDF truncado que no puede abrirse. | Cada archivo queda rechazado con motivo distinguible —vacío o no abrible/dañado—, sin texto recuperado. Ambas entradas terminan sin contenido utilizable y no provocan un fallo sin resultado comunicado. |
| `DOC-001-CA08` | Un archivo de texto renombrado con extensión `.pdf`, acompañado de un PDF digital legible. | El falso PDF se rechaza por incompatibilidad; el PDF admitido conserva su contenido y procedencia. El resultado global es procesado con incidencias. |
| `DOC-001-CA09` | Tres entradas independientes: sin PDF ni texto; con PDF pero sin declaración de un único paciente; con PDF y declaración de que contiene varios pacientes. | Cada entrada queda no admitida, indica la condición incumplida y no ofrece contenido procesado. No se solicita al sistema identificar a los pacientes para decidir. |
| `DOC-001-CA10` | PDF protegido que no permite abrir el contenido sin contraseña. | Se comunica la imposibilidad de apertura por protección, sin texto atribuido al documento ni intento de presentarlo como procesado. Si es el único archivo, el resultado es sin contenido utilizable. |
| `DOC-001-CA11` | PDF con una página legible y otra realmente vacía, sin texto ni imágenes; en una entrada independiente, PDF con una única página vacía. | En el primer caso hay dos páginas registradas: la segunda figura sin texto recuperado, sin valores clínicos deducidos y sin desplazar la numeración; su vacío, por sí solo, no origina un error. En el segundo, el resultado es sin contenido utilizable, con la página vacía registrada. |
| `DOC-001-CA12` | PDF con imagen de «MARCADOR SUPERPUESTO 008» y una capa textual que reproduce esa misma línea en la misma posición. | La representación ofrece una única transcripción de esa línea en la página; no la duplica por sus dos formas de recuperación. |
| `DOC-001-CA13` | En un entorno con lectura de casillas habilitada, PDF sintético con dos casillas de borde visible, una con una cruz clara junto a «OPCIÓN A» y otra vacía junto a «OPCIÓN B». Cada etiqueta está inequívocamente asociada a su casilla. | Se conservan las dos etiquetas, la asociación y la localización de cada casilla. Se devuelve marcada para A y sin marcar para B. Son estados documentales. |
| `DOC-001-CA14` | PDF digital con «MARCADOR ANTIGUO» cruzado por un trazo fino que deja todos los caracteres visualmente legibles, seguido de «MARCADOR POSTERIOR» sin tachar. | Se recuperan ambas líneas. La primera queda asociada a una advertencia localizada de tachadura. DOC-001 conserva la segunda como texto sin esa advertencia. |
| `DOC-001-CA15` | PDF de tres páginas y un fallo de procesamiento provocado de forma controlada solo en la página 2; páginas 1 y 3 recuperables. | Las páginas 1 y 3 conservan su contenido y referencias. La página 2 figura con error y motivo, sin contenido inventado; el resultado global es procesado con incidencias. |
| `DOC-001-CA16` | PDF sintético con «INICIO» y «FIN» visibles y otra línea parcialmente cubierta por una franja opaca, con trazos interrumpidos que hacen visible la ocultación. El texto tapado permanece extraíble en la capa textual del PDF. Las coordenadas de referencia sirven para comprobar el resultado y no se suministran al sistema como exclusión. | Se recuperan los segmentos visibles y se localiza la limitación. La representación no expone el texto tapado ni lo envía como evidencia a CLI-001. La página figura con recuperación limitada. |
| `DOC-001-CA17` | En un entorno con lectura de casillas no soportada, el formulario de CA13 añade un campo vacío con etiqueta visible. | Se recuperan las etiquetas y se registra una limitación localizada que señala la lectura de las casillas como no soportada. Ninguna recibe un estado determinado y el campo se conserva sin valor. |
| `DOC-001-CA18` | PDF con la etiqueta digital «NOTA» junto a una región visible con un trazo manuscrito sintético sin texto legible. | Se recupera la etiqueta y se señala la región manuscrita con su limitación de lectura. El trazo no produce una transcripción. |
| `DOC-001-CA19` | Entrada de solo texto pegado, declarada de un paciente: bloque T1 con «ALFA: valor 7»; el fragmento «valor 7» ocupa el intervalo [6:13], contando desde 0 y con extremo final excluido. | Se admite sin PDF. Se conserva T1 y su contenido exacto; una cita de «valor 7» resuelve a T1[6:13] y no se le atribuyen archivo ni página. |

Para CA19, comprobar también un bloque con un carácter suplementario, saltos CRLF y una marca combinante, y verificar que el original se recupera íntegro y el intervalo coincide en Python y en el visor. Al alcanzar el límite se conserva el bloque completo. El límite +1 se rechaza con un mensaje de admisión. [Casos T01, T02 y T09](../docs/investigacion-texto-pegado.md#7-aceptación-y-regresión)

CA02 y CA03 comprueban recuperación efectiva de imágenes. CA06, CA14 y CA16 comprueban el tratamiento de ocultaciones y tachaduras en casos controlados. CA15 requiere poder provocar un fallo localizado en el entorno de verificación, sin imponer cómo se implementa ese entorno.

CA13 verifica la lectura y asociación de dos casillas cuando la capacidad está habilitada. CA17 verifica el aviso localizado cuando la capacidad no está soportada. CA18 verifica el tratamiento inicial de un manuscrito ilegible. El equipo y la entidad deben concretar si el MVP requiere capacidades adicionales de lectura de formularios y manuscritos.

La aceptación de estos escenarios no demuestra calidad suficiente sobre manuscritos reales, documentos degradados, estructuras complejas o todos los idiomas. Esa evaluación requiere muestras autorizadas, referencias, métricas y umbrales acordados con la tutora. No se establecen aquí porcentajes arbitrarios de recuperación ni compromisos de rendimiento.

## 8. Cuestiones abiertas

La relación de consultas ya realizadas está recogida en el README; la lista siguiente no implica que todas estas cuestiones se hayan trasladado a Ceres o cuenten con su aprobación.

- **Conjunto documental de entrada:** composición y pertinencia clínica de las fuentes de cada conjunto del estudio.
- **Declaración de un único paciente:** validación del mecanismo propuesto y procedimiento operativo para preparar los conjuntos y corregir mezclas detectadas por sus responsables.
- **Cobertura documental:** idiomas exigidos, incluido el francés, y nivel esperado de recuperación de manuscritos, casillas, tablas, tachaduras y texto oculto.
- **Calidad y aceptación:** referencias autorizadas, criterios para considerar recuperable un contenido, métricas y umbrales; los estados de procesamiento no sustituyen esta evaluación.
- **Uso de resultados limitados:** revisión humana y condiciones para trasladar a CLI-001 contenido incompleto o de lectura incierta.
- **Tratamiento de datos:** entorno, permisos de acceso, servicios permitidos, conservación, eliminación y acceso a originales para comprobar la procedencia.
- **Límites operativos:** volumen y tamaño de documentos, restricciones por protección, tiempos esperados y prioridad de otros formatos. No se consideran condiciones de admisión confirmadas mientras no se acuerden.
