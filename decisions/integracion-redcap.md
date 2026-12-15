# ADR · Integración de CU-04 con REDCap

- **Bloque** · `5 · INC-001`
- **Tipo** · ADR (2026-12-03)
- **Estado** · Dirección de diseño comunicada el 2026-12-03: API preferente, CSV alternativo, creación y actualización de registros con revisión humana obligatoria. Implementación condicionada a autorización y validación de la instancia. No habilita escritura efectiva.
- **Relacionado con** · [INC-001](../specs/incorporacion-redcap.md) · [RCP-001](../specs/exportacion-redcap.md) · Investigación API REDCap

## Contexto

RCP-001 prepara valores conforme a reglas y conserva procedencia, incertidumbre e incidencias. No ejecuta importaciones. El equipo quiere una web-app para reducir la transcripción manual. La investigación de la API identifica operaciones de lectura de metadatos, lectura de registros e importación. No se dispone de credenciales, versión ni proyecto de prueba confirmados para esta investigación.

## Dirección de diseño y adaptador propuesto

Usar preferentemente la API mediante un adaptador REDCap en el backend, separado de RCP-001, con HTTPX y transporte inyectable. El contrato de integración recibe destino verificado, instantánea de metadatos, conjunto exacto de asignaciones aprobadas y versión de revisión; nunca el PDF ni la entrega documental completa. El cliente expone únicamente lectura de metadatos/configuración, lectura acotada del registro, creación explícita y actualización controlada. Mantener una alternativa CSV manual condicionada al formato y autorización; ambos canales requieren revisión humana y consumen únicamente el conjunto aprobado y revalidado.

La preparación y los estados de incorporación propuesta se mantienen en RCP-001. La revisión humana registra aceptación, corrección o rechazo; la corrección conservará su origen humano y exigirá revalidación por el backend. El fundamento que deba exigirse queda por acordar. La revisión integrada de #71 publica el conjunto exacto versionado en FastAPI. La demo conserva su revisión simulada en el navegador. La integración añade estados de operación remota. Un campo con validación local no es automáticamente aprobable ni enviable. Véanse [RCP-001](../specs/exportacion-redcap.md), [REV-001](../specs/revision-resultados.md) e [INC-001](../specs/incorporacion-redcap.md) (identificadores propuestos).

## Política de escritura propuesta

1. Modo sintético sin red por defecto. Sandbox real solo con autorización, credenciales y destino allowlist; producción deshabilitada.
2. Consultar metadatos y configuración, verificar correspondencia paciente-registro por procedimiento acordado; usar identidad exacta (registro, evento y repetición cuando apliquen). Distinguir dos operaciones explícitas: actualizar un registro existente verificado o crear uno nuevo autorizado. En creación verificar identidad del paciente por procedimiento acordado, permisos, campos mínimos obligatorios, estrategia de ID y ausencia de duplicado. Un registro no visible por falta de permisos no equivale a inexistente. No convertir una actualización fallida en creación. No borrar valores.
3. Preparar un diff de valores actuales y valores aprobados para actualización, o una vista previa del registro nuevo y sus campos para creación. Omitir no aprobados, sin dato, incompatibles, excluidos o pendientes de reglas. Una opción checkbox indeterminada no se convierte en `0`. Validar que el conjunto parcial es incorporable según regla expresa.
4. Confirmación humana vinculada al destino y a la versión exacta del diff. Sobrescrituras de valores previos requieren confirmación explícita de conflicto, además de permiso institucional; si no está autorizado, bloquear.
5. Releer valores y metadatos relevantes antes de escribir. Invalidar la confirmación si difieren. Limitar payload a campos seleccionados; `overwriteBehavior=normal` y fecha explícita. Para actualización usar `forceAutoNumber=false`. Para creación acordar el identificador asignado manualmente o por el servidor, y verificar `forceAutoNumber` y la respuesta con el ID definitivo en sandbox; nunca deducirlo de un recuento. Ninguno de estos parámetros sustituye los controles de identidad o sobrescritura.
6. Verificar por lectura posterior. Distinguir fallo, resultado incierto, verificación total y discrepancia. No repetir automáticamente una petición de escritura tras timeout. En creación, reconciliar la identidad y el ID definitivo mediante un mecanismo autorizado; si el resultado no puede verificarse, no crear otro registro. Sin historial local, cualquier nueva sesión debe repetir comprobaciones de identidad y existencia antes de escribir. Reconocer que la lectura previa no garantiza exclusión mutua frente a ediciones externas; requerir política de concurrencia antes de uso real.

## Alternativas

| Alternativa | Justificación |
|---|---|
| API HTTPX | Propuesta preferida: pocas operaciones y control de parámetros/errores. |
| PyCap | Cliente especializado; reconsiderar si simplifica operaciones sin ocultar controles. |
| CSV manual | Contingencia de alcance: no requiere API para generar salida, pero sí permisos y procedimiento de importación. |
| Introducción manual campo a campo | Permite validar utilidad del MVP incluso sin acceso API, pero mantiene trabajo manual. |
| Automatizar navegador REDCap | Frágil ante cambios de UI, permisos y sesión; no propuesta para el MVP. |

## Seguridad, límites y consecuencias

La pantalla de ajustes contempla la URL de la API y el token del proyecto. La demo independiente usa valores ficticios y guardado simulado. En el modo integrado #46 la URL se limita a `https://redcap-pruebas.invalid/api/` y se conserva como preferencia local. El token se guarda en el almacén seguro del sistema operativo. FastAPI devuelve únicamente el estado de configuración. Las conexiones externas siguen deshabilitadas. El CSV sintético de #75 se configura de forma explícita en el servidor de pruebas y no usa la URL ni el token de Ajustes. [ADR web](arquitectura-web.md#ajustes-y-persistencia-local)

Credenciales en backend bajo responsabilidad e identidad autorizadas; no compartir token de una persona entre usuarios. Un token técnico compartido solo se consideraría si la entidad lo permite, con trazabilidad de actor de aplicación y permisos mínimos. TLS, red autorizada, secretos rotables, sin logging de cuerpos ni errores crudos. Solo datos mínimos necesarios hacia REDCap, nunca evidencias no solicitadas. CSV y JSON que contengan información clínica se tratan como sensibles. No afirmar cumplimiento institucional o normativo sin validación.

Se gana una vía de integración reproducible y comprobable; se añade dependencia de permisos, versión, metadatos y red. La escritura permanece desactivada hasta disponer de pruebas y aprobación. Si API no disponible, conservar revisión y salida intermedia y acordar CSV/manual sin reescribir los módulos de dominio.

## CSV sintético

#75 añade la vía manual a partir del conjunto REV vigente. El formato declara destino ficticio, operación, columnas exactas de identidad/contexto y mapeos de asignaciones escalares y checkbox. Un borrador ligado a la versión de revisión vive en memoria hasta su sustitución, cierre o caducidad. La descarga confirmada queda pendiente de importación manual. [Formato INC-001](../specs/incorporacion-redcap.md#formato-csv-sintético-csv-sintetico-v1) · Contrato HTTP

## Actualización sintética (#73)

El servidor de pruebas inyecta el proyecto, la lista de contextos autorizados, el esquema esperado y un transporte sin red. FastAPI toma la revisión vigente de la ejecución propietaria y conserva el control de operaciones durante la sesión. La revisión, el contexto y el permiso se publican en el backend. La admisión relee y comprueba también el plazo de sesión. El cierre anterior a la admisión impide enviar. Una operación ya admitida puede haber producido efectos aunque el cierre revoque el acceso a su resultado.

El doble rechaza la actualización de una fila inexistente. Los parámetros de importación y la relectura dejan abierta la carrera frente a modificaciones externas y no garantizan ese comportamiento en REDCap real. Un resultado incierto conserva la reserva de su fila dentro de la sesión, incluso tras cambiar la revisión, y se reconcilia por lectura. Los contextos de ensayo comparten forma y comprobación humana con CSV. Los permisos, el diff, la confirmación y la verificación API pertenecen al recorrido de actualización. El piloto no resuelve credenciales de Ajustes para este adaptador. Contrato HTTP

## Alta sintética (#74)

El alta comparte con la actualización la fuente revisada, la validación de metadatos, la proyección de asignaciones y el estado de sesión. Cada operación declara sus precondiciones, permiso y efecto. La configuración de alta fija una clave de identidad ficticia para todo el proyecto, mínimos, contexto y estrategia de ID. La confirmación vincula esa configuración y la fila publicada. En autonumeración, la fila de la vista previa omite el ID porque el destino lo asigna después.

El doble de transporte declara si una búsqueda es completa, comprueba los conflictos en una sección atómica y conserva el vínculo del intento con el registro creado. Al simular incertidumbre antes de materializar el alta puede dejar la identidad y el ID solicitado reservados en el destino. Otra sesión repite la búsqueda y queda bloqueada si encuentra una coincidencia, un ID ocupado o una reserva pendiente. La reconciliación combina el vínculo inequívoco del intento con la lectura de la fila y los valores. Estas son propiedades del contrato sintético y del estado en memoria del doble. Las acciones de búsqueda y creación son propias del ensayo. Contrato HTTP

En #77 quedan por acordar el criterio institucional de identidad, los campos mínimos, el contexto longitudinal/repetible, permisos y visibilidad completa, el formato y recuperación del ID, la búsqueda por identidad y la correlación o reconciliación tras una respuesta perdida. Debe validarse además la exclusión mutua frente a otros clientes, incluida cualquier garantía de creación sin sobrescritura, y el comportamiento tras reinicio. El uso de la API institucional sigue deshabilitado.

## Verificación y decisiones pendientes

Pruebas con dobles de transporte antes de red. Después: sandbox con identificador válido, lectura, creación y actualización de registros ficticios, detección de duplicados, recuperación del ID asignado, verificación de códigos, fechas, selección múltiple, valores existentes, errores y concurrencia. Registrar resultados y configuración no sensible.

La entidad debe decidir: permiso API y proyecto de prueba, responsable y token, identificador y contexto de registros, reglas de modificación y alta, campos mínimos, asignación de identificadores y prevención de duplicados, rol de revisión (obligatoria por decisión de diseño), tratamiento de archivos y auditoría sin historial de extracciones local, formato CSV y condiciones de incorporación real. Para CSV, el sandbox debe validar además delimitador, codificación, escape, fechas y decimales, columnas de checkbox parcial, celdas vacías, reglas longitudinales y repetibles, fórmulas y preservación de identificadores. El equipo debe ratificar HTTPX/PyCap, contrato del adaptador y estrategia concreta de alta/actualización. No cerrar estas cuestiones por inferencia de este ADR.
