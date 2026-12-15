# Auditoría local del repositorio original y recomendación de publicación

Fecha de revisión: 2026-12-16. Esta revisión es diagnóstica. No modifica el repositorio original ni sus referencias remotas.

## Alcance y método

Se revisaron las referencias Git obtenidas de `origin`, el árbol de `origin/main`, los nombres y tipos de archivo a través del historial, y el contenido local de documentación y resultados con búsquedas de patrones de evidencia individual. Para conversaciones se consultaron metadatos y texto de issues, pull requests y comentarios mediante operaciones de lectura de la API de GitHub. El contenido clínico se examinó localmente; no se envió a servicios externos ni se reproduce aquí. Los detectores de fechas, citas, identificadores y secretos son heurísticos y no prueban ausencia de datos.

La copia de trabajo del original estaba 140 commits detrás de `origin/main` y contenía modificaciones y archivos sin seguimiento. El archivo comprimido y el directorio de datos sin seguimiento no se abrieron ni se incluyeron en este análisis. Tras actualizar referencias mediante `git fetch origin`, se observaron 311 commits únicos y 21 referencias remotas. `origin/main` contenía 335 rutas en la revisión. El repositorio original no se modificó; el único efecto fue actualizar las referencias locales de seguimiento remoto.

## Hallazgos sobre el historial

No se encontraron colecciones tabulares originales como XLSX o CSV en los árboles históricos remotos revisados. Sí aparecen materiales que contienen evidencia de documento individual y deben tratarse como clínicos aunque el texto visible esté anonimizado:

- Nueve informes Markdown bajo `docs/evaluaciones/` y once bajo `docs/benchmarks/` mezclan resultados agregados con anotaciones, citas o resultados de documentos individuales. Algunos informes son claramente de nivel de caso. Se excluyeron de la distribución independiente.
- Siete archivos `cu04-*/detalle.json` son resultados por caso. Los `agregado.json` asociados son resúmenes agregados; Ceres autorizó la publicación de resultados agregados.
- `vidis-demo.mp4` contiene documentación real anonimizada de IDIS y no debe redistribuirse.
- `vidis-presentacion.pdf` sigue sin autorización específica de redistribución y debe excluirse hasta obtenerla.
- Los cinco PDF restantes identificados en el árbol corresponden a fixtures sintéticos de regresión (cuatro en pruebas y uno en frontend). Sus descripciones y contexto de incorporación los identifican como sintéticos.
- El README y archivos internos incluyen datos de contacto personales; `.github/`, `.agents/` y planificación interna no son necesarios para una distribución pública limpia.

Por tanto, el vídeo y la presentación no son los únicos materiales que requieren exclusión o saneamiento. Las evaluaciones y resultados detallados por documento también lo requieren.

## Issues, pull requests y comentarios

La revisión de solo lectura encontró 84 issues y 85 pull requests. Se revisaron sus cuerpos, 16 comentarios de conversación y los endpoints de reviews; no aparecieron comentarios inline ni reviews formales. No se detectaron URLs de adjuntos cargados en GitHub ni coincidencias de patrones de correo, credenciales o tokens en esos textos. Varias conversaciones contienen vocabulario clínico general propio del proyecto. Dos fragmentos candidatos examinados estaban identificados explícitamente como sintéticos.

Esto reduce la preocupación por los textos revisados, pero no certifica que cada issue esté libre de información personal o clínica: búsquedas automatizadas no cubren todos los formatos, imágenes, enlaces externos o adjuntos indirectos. Antes de publicar el original íntegro conviene una revisión humana de conversaciones y de cualquier enlace/adjunto asociado, además de volver a comprobar el estado remoto al momento de actuar.

## ¿Se puede sanear conservando el desarrollo?

Técnicamente, `git-filter-repo` podría eliminar rutas concretas y depurar archivos individuales de Markdown o JSON en los commits que los introdujeron, preservando el orden, autoría y topología de buena parte de la historia no afectada. Haría falta identificar exhaustivamente cada ruta y blob sensible en todas las ramas y etiquetas, y validar el resultado con una segunda auditoría. La herramienta no estaba instalada en el entorno de revisión. No se ha instalado ni ejecutado una reescritura.

La reescritura cambiaría los identificadores de los commits afectados y de todos sus descendientes. Se perdería la validez de firmas de commits/tags afectados; enlaces a SHA, referencias en issues, notas y documentación quedarían obsoletos. Los colaboradores tendrían que volver a clonar o restablecer ramas locales. Las ramas de PR y forks existentes podrían conservar el historial previo y generar divergencias. Los comentarios de GitHub, issues, adjuntos, releases, cachés y copias no son reescritos por `git-filter-repo`; los objetos anteriores podrían seguir accesibles desde referencias remotas o copias ajenas.

Una limpieza Git tampoco basta para sanear conversaciones o adjuntos del sitio. El valor de las contribuciones individuales puede conservarse en metadatos de autoría y mensajes no afectados, pero no se conservarían los SHA originales ni necesariamente el enlace de GitHub entre cada PR y sus commits.

## Recomendación

**No recomiendo publicar el repositorio original reescribiendo su historial como vía principal.** Existe material de nivel individual en múltiples informes y JSON históricos, además del vídeo excluido y la presentación pendiente. La revisión de conversaciones no encontró adjuntos ni coincidencias evidentes, pero no ofrece una garantía completa. Una reescritura extensa arriesga las referencias colaborativas que se desean preservar y no puede retirar todas las copias remotas del historial.

La opción más segura es publicar el repositorio independiente `/home/scrunch/projects/VIDIS`: contiene la aplicación completa y ejecutable, mantiene los resultados agregados autorizados, el diccionario y la autoría, e incorpora los documentos ficticios, con historial nuevo y archivos individuales excluidos. Debe enlazar el repositorio original como procedencia y conservarlo sin cambios. Si el equipo prioriza después la evidencia del historial original, puede evaluar una publicación del original saneado en un repositorio nuevo o una migración Git filtrada, condicionada a auditoría de cada blob y una decisión informada de los colaboradores; no debe asumirse que el filtrado remoto borra forks o copias.

## Acciones expresamente no realizadas

No se reescribió historial, no se instaló `git-filter-repo`, no se hizo push ni force-push, no se eliminaron archivos remotos, no se cambiaron visibilidades y no se publicó el repositorio independiente. Esta recomendación no sustituye una revisión legal ni certifica la inexistencia absoluta de material sensible.
