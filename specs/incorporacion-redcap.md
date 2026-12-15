# INC-001 — Incorporación controlada de resultados a REDCap

## 1. Identificación y propósito

| Referencia | Descripción |
|---|---|
| Identificador | `INC-001` (propuesto; confirmar con el equipo) |
| Proyecto | CU-04 |
| Propósito | Transferir resultados revisados y autorizados al destino correcto y verificar su incorporación, o preparar una alternativa manual. |
| Dependencias | [RCP-001](exportacion-redcap.md), [REV-001](revision-resultados.md), [ADR integración](../decisions/integracion-redcap.md), investigación API. |

Dirección de diseño comunicada el 2026-12-03: API preferente, CSV alternativo, alta y actualización de registros, siempre con revisión humana obligatoria. Comportamiento funcional propuesto y condicionado a permisos y validación. RCP-001 termina en preparación local. El piloto v1 carece de escritura REDCap. #73 incorpora un adaptador y un recorrido web de actualización para un destino RCP 2.0 exclusivamente sintético, con transporte inyectado sin red. #74 añade el alta explícita al mismo recorrido. #75 añade la exportación CSV para un destino sintético configurado en el backend. El piloto v1 carece de reglas de incorporación y mantiene el conjunto vacío. La vista previa de la demo usa reglas ficticias en la pestaña. #46 permite configurar preferencias y credenciales locales con las conexiones deshabilitadas. El acceso a un proyecto clínico exige autorización de la entidad. La exportación de investigación del MVP se genera localmente y carece de destino REDCap. CSV de investigación

## 2. Motivación y problema que resuelve

La transcripción manual introduce esfuerzo y riesgo de error. Una importación automatizada debe reducir ese esfuerzo sin confundir validación local con autorización de escritura, seleccionar el paciente equivocado o borrar datos previos.

## 3. Alcance funcional

Consultar definición y datos mínimos del destino, preparar comparación, confirmar, incorporar y verificar cambios en un registro existente o crear explícitamente un nuevo registro en un sandbox autorizado. Como alternativa, preparar un fichero CSV revisado para importación manual cuando se acuerde. No crear historias clínicas en IANUS, eliminar registros, modificar diseño de REDCap, enviar documentos clínicos, activar producción ni realizar actualizaciones masivas en el MVP propuesto.

## 4. Entradas y resultados esperados

Entradas: operación explícita (alta o actualización); identidad autorizada de instancia y proyecto; contexto de registro exacto (identificador y, si aplica, evento, instrumento repetible e instancia); instantánea de metadatos; conjunto de asignaciones aprobadas de una revisión versionada; reglas de incorporación y permisos. El futuro adaptador resolverá el token en el backend desde el almacén seguro. El contrato de incorporación excluye el token.

Resultado: comparación por campo/opción entre valor remoto y propuesto, exclusiones y motivos, confirmación asociada al conjunto exacto y resultado de operación independiente. Estados propuestos: `no_autorizada`, `pendiente_confirmacion`, `sin_cambios`, `bloqueada`, `enviada_pendiente_verificacion`, `verificada`, `discrepancia`, `resultado_incierto`, `fallida`. Un fichero generado queda `pendiente_importacion_manual`; no equivale a incorporación. Conservar identificadores de operación y revisión, actor/fecha y diagnóstico sanitizado durante la sesión actual, sin historial persistente local. Registrar el ID definitivo del registro creado en el resultado visible. La auditoría institucional necesaria queda pendiente de acuerdo; si exige persistencia clínica local, reconsiderar explícitamente el diseño antes de uso real.

## 5. Comportamiento funcional

1. **Comprobación de configuración.** El modo por defecto no realiza llamadas remotas. En modo sandbox autorizado, validar destino preconfigurado y permisos; consultar metadata/configuración y obtener instantánea. Si el esquema relevante cambia desde la preparación, bloquear hasta revalidar.
2. **Identidad.** Requerir verificación humana/procedimiento acordado de paciente-registro y contexto de evento/repetición. Para actualización, comprobar existencia y coincidencia del registro exacto. Para alta, comprobar que el paciente no está ya registrado según el procedimiento autorizado, permisos y campos mínimos; determinar si se asigna un identificador explícito o el servidor lo genera. Una respuesta vacía por restricciones de acceso no acredita inexistencia. Si la identidad o contexto no puede verificarse, no enviar. No inferirla de los PDF ni convertir automáticamente una actualización en alta.
3. **Selección.** Admitir exclusivamente campos/opciones aprobados y localmente validados cuya incorporación sea proponible según las reglas. Omitir no asignables, valores pendientes, exclusiones, opciones indeterminadas y ausencias sin regla. No enviar metadatos de evidencia. Revalidar con el diccionario actual y distinguir código de negación de ausencia documental.
4. **Comparación.** Leer solo registro y campos necesarios. Distinguir valor vacío, coincidencia, nuevo valor y conflicto con valor existente. Si no puede leerse el valor, no asumir que está vacío. Los conflictos quedan bloqueados salvo política aprobada y confirmación explícita. Un conjunto sin cambios no requiere escritura. En alta, mostrar explícitamente que se creará un registro y el identificador previsto o la asignación por servidor; no presentar los datos como una comparación con un registro existente.
5. **Confirmación.** Mostrar destino y diferencia exactos. La aprobación obligatoria vincula revisión humana, operación, metadatos, identidad y valores previos o comprobación de ausencia de duplicado. Una modificación invalida la confirmación; releer datos relevantes antes de enviar. No asegurar atomicidad frente a cambios externos sin mecanismo demostrado.
6. **Escritura.** Importar solo los campos confirmados, sin cadenas vacías para borrar. En actualización no solicitar autonumeración ni permitir altas implícitas. En alta explícita, aplicar exclusivamente la estrategia de identificador verificada en sandbox y recuperar el ID definitivo (por respuesta o consulta inequívoca). No asumir que `forceAutoNumber=false` impide crear registros. Las salvaguardas de la aplicación complementan las del servidor. No realizar escritura si falla la comprobación previa o no hay permiso.
7. **Verificación.** Tras la petición, leer valores y compararlos con lo autorizado. Un recuento o HTTP 200 no basta. Mostrar discrepancias, fallo o resultado incierto. Ante timeout, reconciliar por lectura; no reintentar escritura automáticamente; para altas inciertas, no generar otro registro si no se ha reconciliado el anterior. Tras reinicio, exigir nueva comprobación de identidad y existencia antes de cualquier envío. Evitar dobles envíos desde la UI con identificador de operación y control de estado.
8. **CSV alternativo.** Tras la revisión humana y la confirmación del destino y la operación, generar únicamente identidad/contexto y columnas aprobadas en formato acordado, utilizando codificación y escape CSV correctos. Verificar en sandbox el comportamiento de celdas vacías y fórmulas si se abre con hojas de cálculo; evitar exportar valores no autorizados. La importación es responsabilidad del operador y su resultado no se presume. Indicar si el fichero corresponde a alta o actualización y el procedimiento de identidad; si no se dispone de lectura API, exigir verificación manual en REDCap y no afirmar ausencia de duplicados o conflictos. Si el CSV no puede representar con seguridad una alta con ID automático, bloquear esa modalidad hasta acordar el procedimiento.

## 6. Restricciones y supuestos

Instancia real no validada. Se requiere autorización, versión, acceso de red y proyecto de prueba con datos ficticios. Permisos API separados de la identidad en CU-04. El backend custodia el secreto en el almacén nativo. El formulario protegido de #46 lo envía al configurar o sustituir, y luego muestra solo su estado. Quedan excluidos el almacenamiento persistente del navegador, Git, URLs, respuestas y logs. Contrato de ajustes Ninguna regla de visibilidad equivale por sí sola a autorización. Crear registros es una funcionalidad prevista, no permiso de producción: exige autorización, identidad inequívoca, prevención de duplicados y confirmación explícita. No sobrescribir sin confirmación y política expresa. La consistencia concurrente no está garantizada por el flujo de comparación; acordar procedimiento operativo antes del uso real. Los documentos originales y las citas permanecen fuera del payload API y CSV de destino.

## 7. Criterios de aceptación

| ID | Caso sintético y resultado esperado |
|---|---|
| INC-001-CA01 | Sin configuración/autorización: operación bloqueada antes de llamar al cliente. |
| INC-001-CA02 | Metadatos cambian después de la revisión: no enviar; exigir revalidación. |
| INC-001-CA03 | En modo actualización, registro inexistente; en cualquier modo, identidad ambigua o contexto repetible incompleto: bloquear, sin convertirlo en alta. |
| INC-001-CA04 | Campo aprobado y otro pendiente: el payload incluye solo el aprobado y la identidad necesaria. |
| INC-001-CA05 | Checkbox con una opción respaldada y otra desconocida: no emitir `0` para la desconocida; bloquear conjunto parcial sin regla. |
| INC-001-CA06 | Valor remoto igual al propuesto: `sin_cambios`, sin petición de escritura para ese campo. |
| INC-001-CA07 | Valor remoto distinto y no vacío: mostrar conflicto; sin política y confirmación específicas no escribir. |
| INC-001-CA08 | Cambio remoto detectado tras confirmar: invalidar diff y exigir nueva revisión/confirmación. |
| INC-001-CA09 | API responde con recuento pero lectura final difiere: marcar `discrepancia`, no éxito. |
| INC-001-CA10 | Timeout de escritura: estado incierto y consulta de reconciliación; no reintento automático. |
| INC-001-CA11 | Token revocado o error con datos sensibles: diagnóstico seguro; secretos/cuerpos no aparecen en salida ni logs. |
| INC-001-CA12 | Generar CSV sintético: columnas correctas, valores aprobados y estado pendiente de importación manual; sin conexión API. |
| INC-001-CA13 | Doble pulsación de confirmación: no se inicia una segunda operación para la misma revisión y destino. |
| INC-001-CA14 | Sandbox autorizado: actualizar un registro ficticio con códigos y fecha válidos y verificar valores por lectura; documentar comportamiento de campos especiales. |
| INC-001-CA15 | Alta explícita con identidad verificada, sin duplicado y mínimos válidos: mostrar vista previa, exigir revisión y confirmación, crear mediante cliente doble y devolver el identificador definitivo. |
| INC-001-CA16 | Alta con registro coincidente, búsqueda no concluyente o ID en conflicto: bloquear; no actualizar el registro existente automáticamente. |
| INC-001-CA17 | Timeout de alta con ID todavía desconocido: resultado incierto; no repetir la creación hasta reconciliación inequívoca. |
| INC-001-CA18 | Alta en sandbox autorizado: crear un registro ficticio con la estrategia de ID acordada, verificar su ID y valores y comprobar prevención de duplicados. |
| INC-001-CA19 | Sesión sin revisión humana: bloquear tanto alta y actualización como generación de CSV de incorporación. |
| INC-001-CA20 | Nueva sesión tras cierre o caída: no recuperar historial; exigir nueva comprobación de identidad/existencia y no reintentar una operación anterior automáticamente. |

CA01–CA13, CA15–CA17 y CA19–CA20 deben poder probarse sin red. CA14 y CA18 requieren sandbox y autorización expresa, no se incluyen en suite automática por defecto. La actualización de #73 cubre CA01–CA11, CA13 y CA19–CA20 con REV, FastAPI y un doble. #75 verifica CA04, CA05, CA12 y CA19 por la vía CSV. #74 cubre CA15–CA17 y CA19–CA20 mediante alta sintética y ejercita CA01, CA02, CA04, CA09, CA10 y CA13 en ese recorrido. CA14 y CA18 quedan para #77. Contrato y verificación

### Alta REDCap sintética (#74)

El servidor de ensayo habilita el alta hacia un proyecto ficticio con permiso independiente, verificación humana y una regla exacta de identidad. La identidad tiene formato `PERSON-[A-Z0-9]+`, se busca en todo el proyecto y se incorpora en `demo_identity`. El caso de ensayo usa el evento fijo `basal_arm_1`, sin repeticiones, y exige asignaciones aprobadas para `usos_material___2` y `usos_material___6`. La estrategia explícita acepta IDs `NEW-[0-9]+`. La configuración de autonumeración omite `demo_id` del envío y obtiene un entero positivo representado como cadena desde el destino.

Se verifican metadatos y ausencia de duplicados antes de preparar y antes de enviar. Una identidad ambigua o existente, un ID ocupado y una búsqueda incompleta bloquean el alta. El doble comprueba unicidad y crea atómicamente. La vista previa muestra toda la fila que se enviará, incluido el contexto. Una confirmación identifica la operación, la versión, el destino, la identidad y los valores revisados. La lectura posterior comprueba la identidad, el ID definitivo, el contexto y los valores confirmados. Cada modo tiene sus propias precondiciones y efectos.

Si la respuesta del alta es incierta, la reconciliación exige una coincidencia única vinculada al intento original y comprueba la fila por lectura. En el doble, un envío que pierde la respuesta antes de crear puede dejar una reserva pendiente que hace inconclusiva la búsqueda. Al abrir otra sesión, una coincidencia existente o una reserva en el destino bloquea una segunda creación. El historial de sesión es efímero. El estado del doble permanece durante la vida del servidor de ensayo. #77 debe validar cómo detectar envíos pendientes y qué garantías de unicidad y concurrencia ofrece una instalación autorizada. Contrato HTTP

### Formato CSV sintético `csv-sintetico-v1`

El servidor fija un destino ficticio, las operaciones admitidas y los nombres exactos de las columnas. La configuración declara los campos de contexto requeridos, incluido el identificador explícito del registro, y mapea cada campo escalar y cada opción checkbox a su columna. También define si el caso requiere contexto adicional, por ejemplo, visita. Se exige comprobación humana del destino y de la identidad/contexto. Un alta solo es representable con ID explícito y si la configuración admite esa operación.

El CSV tiene una cabecera y una fila en UTF-8 sin BOM, con coma como delimitador, comillas dobles con escape por duplicación y finales de registro CRLF. Primero se escribe el contexto en orden de configuración y después las asignaciones en orden REV. Se conservan las fechas `DD/MM/AAAA`, los códigos, los decimales canónicos de REV y el texto literal. Solo se emiten las opciones determinadas del conjunto publicado. Su valor es `1` o `0` según REV. Un mapeo incompleto bloquea la exportación.

La política sintética bloquea los prefijos de fórmula `=`, `+`, `-` y `@` en celdas de texto, incluso tras espacios, caracteres de formato Unicode o normalización de compatibilidad. También bloquea tabuladores y saltos de línea iniciales y controles incompatibles. Los códigos y decimales validados con signo conservan su representación. La inspección no altera el texto exportado. Los bytes preservan los ceros iniciales y la precisión decimal, que una hoja de cálculo podría reinterpretar al abrir el archivo.

La vista previa se construye en el resumen REV con el conjunto del backend y el contexto declarado. Confirmarla descarga exactamente los bytes mostrados y deja el estado `pendiente_importacion_manual`. Una revisión nueva o una vista previa con otro contexto revoca el borrador anterior. Los borradores viven en memoria durante la ejecución. El operador custodia el archivo y comprueba identidad, existencia o ausencia de duplicados y conflictos según la operación antes de la importación manual. Contrato HTTP

## 8. Cuestiones abiertas

Acceso y versión de la instancia, proyecto de prueba, permisos y responsable de credenciales, identificador y contexto del registro, reglas de sobrescritura y de alta (campos mínimos, identificación, autonumeración y duplicados), concurrencia, formato CSV y procedimiento de importación, rol de revisión, auditoría y limpieza de temporales sin historial local. Verificar si existen campos calculados/anotaciones y reglas del estudio que requieran tratamiento específico. Registrar acuerdo y pruebas antes de habilitar una escritura real.
