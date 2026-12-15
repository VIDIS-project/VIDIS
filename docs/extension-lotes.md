# Extensión experimental por lotes

La configuración ordinaria ofrece el inventario de 75 filas y el piloto sintético
309/342/367. El backend puede cargar un directorio explícito de lotes con
`create_app(upload_lots=directorio)`. En ese perfil, la carga de PDF combina el
piloto y los lotes del directorio en un único diccionario RCP 2.0. Los dos
ejemplos incorporados conservan su perfil histórico v1. El perfil experimental requiere Ollama local con la nube desactivada
o un doble inyectado por el servidor de ensayo.

El MVP activa los lotes de `config/lotes` con `just web-lotes`. Para probar solo la carga PDF con lotes en el arranque del piloto, indica el directorio al servidor. Conviene usar una ruta absoluta. Un directorio vacío o
una configuración inválida impiden el arranque. Con la variable ausente o
vacía, la aplicación conserva el perfil ordinario.

```sh
CU04_UPLOAD_LOTS=/ruta/a/lotes uv run --locked python -m src.cu04.web
```

## Archivos de un lote

Cada lote añade un JSON propio. Los archivos JSON del directorio se cargan en
orden de nombre. Los tests y las fixtures de cada lote se guardan por separado.
[Ejemplos de #100](../tests/fixtures/lotes_100)

- `version: 2` y `dictionary_ref` identifican la versión y la fuente de ese fragmento.
  Cada objeto JSON debe usar claves únicas, también dentro de `options`.
  Una repetición produce un error como
  `El archivo JSON 'control.json' contiene una clave duplicada '4'`.
- `clinical` contiene definiciones con `id`, `reference`, etiqueta y formulario,
  `subject`, `clinical_scope`, `sources` y `evidence`. Se puede declarar
  `temporal_scope` y exigir cobertura completa con `complete_coverage`. El
  ámbito debe explicar qué hecho se busca, cuándo se abstiene el motor y qué
  vínculo exige entre el valor y la evidencia.
- `fields` usa el diccionario RCP v2. Cada entrada enlaza la definición clínica
  mediante `variable_id` y declara `kind` y `rule_ref`. Las categorías declaran
  opciones locales y pueden declarar alias, negaciones y códigos reservados.
  Con `review_only: true`, un candidato textual inequívoco se muestra con
  sus citas y se puede aceptar o corregir. La preparación de destino
  permanece pendiente. Este modo permite revisar texto cuando aún se
  desconoce el límite de destino. Las referencias a estos campos se
  evalúan como operandos desconocidos y el campo queda fuera de
  `reviewedSet.assignments`, incluso tras la revisión humana.
  Semántica de la API
- `visibility` usa la gramática existente. Las referencias a campos aún sin
  configurar permanecen desconocidas al evaluar. Si el campo está configurado
  y no se selecciona, tampoco se usa como operando. El cargador rechaza
  referencias circulares y condiciones incompatibles con antecedentes conocidos.
  Los IDs de campo y los antecedentes de `omit_if_equal_to` usan letras ASCII,
  dígitos y guion bajo (`[a-zA-Z0-9_]+`). `visibility_ref` identifica una
  expresión `visibility` declarada en ese campo.
- `omit_if_equal_to` compara dos valores preparados de texto literalmente.
  Con igualdad se omite el valor dependiente y se conservan ambos orígenes.
  Con valores distintos se conservan ambos campos. Sin antecedente utilizable,
  queda pendiente y la mención original sigue accesible. REV aplica la misma
  comparación a los valores efectivos. Si una corrección queda omitida,
  se conserva en los detalles de revisión. Si se modifica el antecedente,
  la decisión dependiente invalidada queda registrada hasta una decisión
  explícita. Esta regla no habilita incorporación.
- El cargador calcula la referencia efectiva del diccionario sobre los fragmentos
  completos. La instantánea de revisión identifica también la selección y la
  configuración aplicada. Los identificadores duplicados se rechazan.
- Dos campos pueden compartir `variable_id` si sus definiciones de extracción
  coinciden, incluidos tipo, opciones, alias y códigos de ausencia. La
  comprobación abarca el piloto y todos los fragmentos antes del arranque.
  Por ejemplo, reutilizar la misma variable para un desplegable y un
  `yesno` genera `Definiciones clínicas incompatibles para 'clin_qa_verified' en 'qa_station' y 'qa_verified'`.

| Tipo de campo | Atributos específicos |
|---|---|
| `text` | `max_length` es obligatorio para preparar un valor. En `review_only` es opcional y, si se declara, limita las correcciones. `omit_if_equal_to` admite otro campo de texto independiente. |
| `number` | `minimum`, `maximum`, `precision` y `unit` son opcionales. En revisión se conservan las restricciones numéricas y la unidad indicada al revisor. |
| `date_dmy` | Valida una fecha de calendario con precisión de día. |
| `dropdown`, `radio`, `checkbox` | `options` declara los códigos. `matches` y `negated_matches` contienen los alias explícitos. `absence_codes` reserva códigos. Solo `dropdown` y `radio` admiten una regla `absence` para preparar un código reservado. |
| `yesno` | `options` contiene exactamente `0` = «No» y `1` = «Sí», con normalización de mayúsculas, espacios exteriores y Unicode. Los alias afirmados respetan las etiquetas canónicas. «Sí» y «si» solo pueden declararse como alias afirmados de `1`. Los alias negados se asignan a `0`. Ambos códigos se destinan a la respuesta binaria. |

`clinical_scope` se declara en la definición de `clinical`. El perfil
experimental rechaza `formula`, `annotation` y `incorporation`.
Estas comprobaciones específicas de los lotes se aplican a sus fragmentos.
El cargador adapta el piloto histórico a partir de su propia definición v1.

Los lotes cargados por esta vía son experimentales. El cargador rechaza reglas
de incorporación en ellos. REV conserva decisiones humanas y deja las
asignaciones fuera de `reviewedSet`. Las rutas de REDCap y CSV comprueban
el perfil de ejecución en el servidor. Un mapeo de destino que coincida con
el identificador y una decisión humana válida mantienen el bloqueo.

## Recorrido manual con Chromium y FastAPI

Desde la raíz, con las dependencias disponibles localmente:

```sh
(cd frontend && bun run build)
cu04_lotes_profile=$(mktemp -d)
PYTHONPATH=tests UV_CACHE_DIR=/tmp/cu04-uv-cache uv run --locked --offline \
  python -m tests.lotes_synthetic_server "$cu04_lotes_profile"
```

1. Abrir Chromium en `http://127.0.0.1:8000`. Usar **Tus documentos PDF** para
   cargar `muestra.pdf` desde el perfil temporal. El servidor de ensayo ya tiene
   seleccionado el modelo ficticio y usa el transporte doble sin red.
2. Marcar los cuatro campos de **Ensayo muestra** y **Ensayo toma** y declarar
   paciente único. Iniciar y comprobar `A-007`, `3`, `12/05/2024` y **Alfa**.
   Abrir la evidencia y comprobar la página 1 de `muestra.pdf`.
3. Corregir el código a `A-008`. Confirmar que aparece como decisión humana y que
   la cita original conserva `A-007`. Abrir el resumen y comprobar el conjunto
   incorporable vacío y las vías de incorporación bloqueadas.
4. Cerrar y cargar de nuevo el PDF seleccionando solo **Tipo de muestra**. Debe
   aparecer un resultado, con la visibilidad pendiente de determinar porque
   **Cantidad de muestra** no se seleccionó.
5. Para comprobar los dos ejemplos del piloto, detener el servidor de ensayo
   y arrancar la [aplicación integrada ordinaria](../frontend/README.md#arranque-con-fastapi).
   Usar el motor **Reglas** con **Seguimiento explícito** y **Consulta genérica**.
   Solo el primero prepara una fecha para la fila 367.

Para verificar la coexistencia, cargar `visibilidad-afirmada.pdf`,
`visibilidad-negada.pdf` y `visibilidad-indeterminada.pdf` en ejecuciones
separadas. Seleccionar **Tipo de tratamiento**, **Total sintético de líneas**
e **Inicio sintético**. En los detalles técnicos de los dos campos nuevos,
la visibilidad debe aparecer cumplida, incumplida y no evaluable respectivamente.
La tercera variante documenta solo cirugía.

Las pruebas HTTP ejercitan además altas y actualizaciones directas, vista previa
y descarga de CSV, selección parcial y citas inventadas. La infraestructura
demuestra el recorrido técnico con datos ficticios. El acuerdo clínico de #76 y
la autorización y validación de #77 siguen pendientes.
