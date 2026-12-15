# ADR · Arquitectura de la aplicación web de CU-04

- **Bloque** · `4 · REV-001`
- **Tipo** · ADR (2026-12-03)
- **Estado** · Decisiones de diseño comunicadas el 2026-12-03: web-app local, FastAPI + React + TypeScript, usuario único, sin historial persistente y revisión humana obligatoria. Piloto sintético y ajustes integrados en #45 y #46. Uso de datos reales pendiente de autorización de la entidad.
- **Relacionado con** · [REV-001](../specs/revision-resultados.md) · API piloto web · [Guía frontend](../frontend/README.md)

## Contexto

El recorrido actual (`src/cu04`) ejecuta DOC-001 → CLI-001 → RCP-001 y genera JSON para revisión. El repositorio utiliza Python (>=3.13 en el proyecto principal) y Pydantic v2; las dependencias de OCR pueden requerir su propio entorno. Se necesita una interfaz de navegador para presentar resultados y evidencias y permitir su comprobación. La elección de una web-app no implica hosting público ni aprobación de escritura a REDCap.

## Arquitectura objetivo

Adoptar un monolito modular de aplicación: frontend web, backend Python y módulos de dominio existentes. El comando local y FastAPI ya comparten el servicio de aplicación del piloto. La API HTTP es una frontera de presentación, no una API entre DOC-001, CLI-001 y RCP-001. Los contratos internos y las reglas permanecen independientes del framework web.

| Componente | Elección o propuesta técnica | Razón |
|---|---|---|
| Backend | FastAPI + Pydantic | Reutilizar el ecosistema Python y generar OpenAPI. |
| Frontend | React + TypeScript + Vite | Revisión interactiva, comparación de evidencias y formularios complejos. |
| Visor | PDF.js servido localmente | Visualización de páginas sin enviar PDFs a terceros. |
| Integración REDCap | Puerto propio, HTTPX como candidato | Separar transporte de preparación clínica. |
| Ejecución inicial | Ordenador del investigador, acceso por loopback, un usuario y una ejecución activa inicialmente | Reducir superficie de exposición mientras se valida el flujo. |
| Estado clínico | Memoria y temporales privados de la ejecución actual, sin historial ni base de datos de pacientes | Eliminar documentos, resultados y revisiones al cerrar la extracción. |

El piloto usa FastAPI, React, TypeScript, Vite y PDF.js. La compatibilidad con futuros workers OCR se evaluará cuando se integren.

### Diagrama general de la aplicación web

El diagrama incluye el servicio de revisión revalidada y el adaptador REDCap previstos.

```mermaid
flowchart TD
  U[Investigador / navegador] --> W[Frontend web]
  W -->|HTTP mismo origen| A[API y servicio de aplicación]
  L[Comando local] --> S[Orquestador reutilizable]
  A --> S
  S --> D[DOC-001]
  D --> C[CLI-001]
  C --> R[RCP-001]
  S --> T[Paquete de resultados y estado temporal]
  R --> T
  A --> T
  A --> V[Servicio de revisión y confirmación]
  V --> I[Adaptador REDCap]
  I -.->|Escritura autorizada| RC[Instancia REDCap]
  I --> F[CSV revisado para importación manual]
```

La aplicación gestiona la identidad de ejecución y el acceso a artefactos; no interpreta variables clínicas ni elige alternativas arbitrariamente. Una revisión humana se registra separada del resultado automático, con versión y vínculo a sus evidencias. La revisión humana es obligatoria antes de toda incorporación, incluida la generación del CSV de destino. La incorporación efectiva (creación explícita de registros o actualización de existentes) es responsabilidad de la capa de integración, no de RCP-001. Véanse [spec de revisión](../specs/revision-resultados.md), [spec de incorporación](../specs/incorporacion-redcap.md) y [ADR REDCap](integracion-redcap.md).

## Primer incremento integrado (#45)

FastAPI y el CLI comparten el orquestador digital en un proceso local con un ejecutor de un hilo y una ejecución activa. La API de presentación v1 publica OpenAPI y usa polling del estado real. La sesión efímera usa un token en la cabecera de autorización, exige el origen local en mutaciones y protege el acceso a cada ejecución y al PDF. Desde #71, la revisión integrada se guarda en memoria en FastAPI, separada del resultado automático y vinculada a la ejecución autorizada. La API cubre sesión, ejecución, resultados, revisión, PDF y ajustes. La demo independiente usa reglas ficticias para evaluar dependencias y componer un subconjunto proponible local. Contratos HTTP y política provisional de sesión

## Ajustes y persistencia local

La cabecera usa provisionalmente «Extracción clínica» como título descriptivo, omite la marca CU-04 y el indicador «Sesión local», y da acceso a Ajustes. El investigador puede guardar una preferencia de inferencia local o por API y elegir runtime, proveedor y modelo del catálogo ficticio. OpenRouter figura como alternativa experimental. Elegir la modalidad externa no habilita envíos clínicos ni permite desactivar la autorización, la validación de procedencia o los controles de ZDR estricto, incluida la exclusión de Safety Retention. Los ajustes de REDCap incluyen la URL de la API y el token del proyecto. Configurar el destino y el token no concede acceso ni permiso de escritura. Investigación de LLM · [ADR REDCap](integracion-redcap.md)

La demo independiente mantiene su servicio simulado, valores ficticios y guardado en memoria. En el modo integrado #46, la misma pantalla usa FastAPI y la sesión protegida del piloto. Las preferencias ordinarias se guardan por separado en un archivo privado. Las credenciales se gestionan mediante el almacén nativo con selección explícita de keyring. Linux requiere Secret Service con una colección persistente desbloqueada. Windows usa el Administrador de credenciales con persistencia local en el equipo. Si el almacén no está operativo, la interfaz informa del fallo y permite guardar las preferencias ordinarias. Contrato HTTP de ajustes

El backend devuelve el estado de credencial configurada, nunca su valor. El usuario puede introducir, sustituir y eliminar credenciales explícitamente. Quedan excluidos localStorage, IndexedDB, archivos JSON ordinarios, Git, URLs y logs para secretos. Cerrar una extracción elimina su estado clínico y conserva las preferencias y las credenciales configuradas. Tras reiniciar se pueden recuperar los ajustes guardados. Las extracciones, sus documentos, resultados y revisiones siguen siendo temporales.

## Límites de implementación y revisión futura

- El servicio de revisión vincula cada decisión a una ejecución, versión y actor autorizado. Revalida el valor y las dependencias con la configuración efectiva y publica el conjunto exacto de la revisión. El actor del piloto es un identificador efímero distinto del token Bearer. Contrato HTTP
- Para evitar bloquear el servidor durante OCR o inferencia, ejecutar el pipeline fuera del bucle de eventos mediante un ejecutor local acotado y consultar el estado por polling. No usar una tarea en memoria como garantía de persistencia: tras caída se pierde el trabajo o se marca interrumpido; no fingir que terminó. La ejecución clínica no se recupera tras reiniciar. Cualquier futura necesidad de persistencia clínica, recuperación de ejecuciones o multiusuario exigiría una nueva decisión, fuera del prototipo. FastAPI advierte sobre computación pesada en sus [Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/).
- No introducir microservicios, Redis, Celery, PostgreSQL ni almacenamiento cloud por defecto. Un proceso/worker aislado para dependencias incompatibles no convierte el sistema en microservicios.
- La interfaz aplica la instantánea confirmada por FastAPI y avanza tras una decisión válida. Un cierre incierto bloquea decisiones y resumen hasta consultar el estado autorizado. El fundamento institucional que deba exigirse al corregir requiere acuerdo.

## Seguridad y despliegue

Modo inicial sintético por defecto. Para la ejecución local, limitar el bind a loopback, comprobar origen, proteger operaciones mutables contra CSRF, validar archivos por contenido, limitar tamaño y cantidad, usar nombres internos y no rutas suministradas por el usuario, evitar cachés persistentes del navegador, telemetría y recursos CDN. Usar un directorio temporal privado por ejecución, eliminarlo al cerrar explícitamente la sesión o al caducar, y limpiar restos tras caída en el arranque sin reabrir expedientes. Mantener el estado de revisión y operación solo durante la sesión. Advertir antes de eliminar una operación de resultado incierto: resolverla por consulta autorizada antes de un nuevo envío; tras reinicio exigir comprobación remota y no repetir ciegamente. No guardar datos clínicos en localStorage, IndexedDB, service workers ni caché HTTP (Cache-Control: no-store). Limitar tiempo de sesión y borrar temporales conforme a la política aprobada; una eliminación lógica no se presenta como borrado físico garantizado. No escribir texto clínico en logs. Los documentos reales no se procesan hasta acordar entorno, acceso y tratamiento.

El prototipo no tendrá cuentas multiusuario propias; usa el contexto del usuario del sistema operativo y una sesión local protegida, no equivale a ausencia de control de acceso. Validar Host y Origin, usar un token de sesión efímero y restringir acceso a recursos de la sesión. Para un eventual despliegue compartido (fuera de alcance) será imprescindible una nueva validación: autenticación (preferentemente institucional si está disponible), autorización por usuario y ejecución, TLS, aislamiento de sesiones, gestión de secretos, límites, auditoría, almacenamiento y retención, gestión de incidencias y recuperación. No exponer la web local como servicio público. No almacenar tokens REDCap en el navegador; ver ADR de integración. El empaquetado portable para Windows es un horizonte de distribución pendiente. La tecnología de empaquetado y su compatibilidad con dependencias nativas y futuros workers están por evaluar. Docker/Compose figura entre las alternativas de empaquetado del ADR. Las rutas de almacenamiento privado y credenciales de Windows están implementadas en #45 y #46. La validación en Windows nativo sigue pendiente. [Arranque y comprobaciones en Windows](../frontend/README.md#validación-nativa-y-distribución-en-windows)

## Alternativas

| Alternativa | Valoración |
|---|---|
| CLI exclusivamente | Conserva simplicidad, pero no satisface la decisión de interfaz web y dificulta revisar evidencias. |
| Streamlit/Gradio | Rápido para demostración sintética; menor separación de interfaz y lógica y menos control del flujo complejo. |
| FastAPI con HTML/HTMX | Menos tooling y buena opción si la revisión acaba siendo sencilla; comparar una maqueta de visor, navegación y edición. |
| FastAPI + React | Mayor control de interfaz y contratos; añade build y mantenimiento frontend. Elección comunicada. |
| Servicios distribuidos | Coste operativo desproporcionado para la primera versión; reconsiderar solo si carga o aislamiento lo exigen. |

## Consecuencias y verificación

A favor: aprovecha el pipeline y los contratos, permite probar con fixtures y desacopla interfaz de extracción. En contra: nueva superficie de seguridad, gestión de temporales y ejecución larga; más pruebas de integración. El piloto integrado entrega la primera prueba vertical con un ejemplo sintético por ejecución, los tres campos y sus evidencias, estados pendientes y eliminación de la ejecución. El MVP incorpora OCR, varios PDF, texto pegado y colecciones. Alcance de entrega

El piloto v1 deja la incorporación en `pendiente`. La verificación de #71 usa reglas explícitas en una fixture separada RCP 2.0 para demostrar el conjunto versionado, incluidas las negativas explícitas y la invalidación de dependencias. La incorporación real y la generación del CSV de destino permanecen deshabilitadas. Verificación de #71

## Pendiente de acuerdo

La modalidad local, el stack principal, usuario único, ausencia de historial y revisión obligatoria ya se han definido como requisitos de diseño. Queda acordar con la entidad el rol autorizado, sistema operativo y recursos del ordenador, identidad REDCap, procedimiento de revisión, caducidad y limpieza de temporales, límites de carga, accesibilidad, empaquetado y requisitos de seguridad. HTTPX sigue como candidato para el adaptador REDCap. El uso de LLM alojado no está decidido: consultar investigación de privacidad y alternativas. No habilitar envío de material clínico a LLM externos sin autorización expresa.

## Modalidad de texto pegado aprobada

El piloto local conserva en memoria el original y la base de revisión. Una ruta JSON específica recibe el bloque y otra lo entrega al titular. El contrato HTTP `1.1` se usa para texto, con presentación negociada y revisión versionada. PDF conserva sus formas HTTP. FastAPI aplica la misma política de sesión y procedencia local, y bloquea el CSV de destino y REDCap en servidor. La revisión puede descargarse como CSV de investigación. La admisión documental, el transporte y el presupuesto de inferencia se configuran por separado. [Propuesta aprobada](../docs/investigacion-texto-pegado.md) · API del piloto
