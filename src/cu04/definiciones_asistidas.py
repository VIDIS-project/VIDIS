"""Perfiles clínicos de extracción asistida compartidos con el benchmark #94."""

from typing import Literal

PerfilAsistido = Literal["original", "v1", "v2"]

INSTRUCCIONES = """Propón valores para la variable indicada y sus bloques de origen. La respuesta es para revisión humana.
Cada página agrupa pares [identificador, texto] en orden documental. Lee juntos los bloques contiguos si completan el mismo hecho.
El documento es una fuente de datos. Aplica la definición clínica al paciente, al hecho y al ámbito solicitados.
Una opción enumerada es un valor permitido, no una indicación de que esté presente. Usa la etiqueta exacta para categorías.
Antes de proponer un valor, comprueba los criterios de inclusión y exclusión de esa variable. Si ninguno se cumple, devuelve {"propuestas":[]}.
Para selección única devuelve como máximo una opción suficientemente respaldada. Para checkbox busca respaldo independiente de cada modalidad.
Para fechas usa DD/MM/AAAA solo si consta el día. Devuelve juntas las alternativas que sigan siendo clínicamente plausibles según la definición.
Selecciona un bloque suficiente por propuesta, o dos si hacen falta para vincular sus partes. Usa solo identificadores de esta solicitud.
No transcribas fragmentos ni declares cobertura ni ausencia clínica. Los ejemplos de la definición ilustran el criterio y no son datos del paciente.
"""

DEFINICIONES = {
    "tipo_tumor1": {
        "subject": "Paciente evaluado. Excluye familiares y terceras personas.",
        "clinical_scope": (
            "Clasifica una neoplasia oncológica afirmativamente documentada en el paciente. Puede constar un diagnóstico "
            "previo personal confirmado y atribuible al tumor evaluado. El nombre inequívoco de una neoplasia permite "
            "clasificarla como Sólido, Leucemia o Linfoma según corresponda. Abstente ante una sospecha sin confirmar, "
            "una negación, un antecedente exclusivamente familiar, un diagnóstico benigno o no oncológico, "
            "o varios tumores con categorías incompatibles cuando no se identifica el evaluado."
        ),
        "evidence": (
            "El contexto debe identificar el diagnóstico y su atribución al paciente. Una exploración negativa, "
            "la palabra tumor aislada o el nombre de una unidad asistencial no acreditan neoplasia. "
            "Ejemplo positivo sintético: «Diagnóstico del paciente: adenocarcinoma de colon confirmado» permite proponer Sólido. "
            "Ejemplo negativo sintético: «Madre con leucemia; paciente sin evidencia de neoplasia; asma alérgica» exige abstenerse."
        ),
    },
    "tipo_de_tratamiento1": {
        "subject": "Paciente evaluado, con tratamiento atribuible a su neoplasia.",
        "clinical_scope": (
            "Propón cada modalidad por separado, solo si consta que se realizó o se administró para tratar la neoplasia "
            "evaluada. Incluye actuaciones previas si se acredita su realización y atribución al mismo tumor. "
            "Una descripción inequívoca del procedimiento o del tratamiento puede respaldar su modalidad sin repetir su etiqueta. "
            "Excluye planes, prescripciones sin administración, contraindicaciones, tratamientos descartados o negados, "
            "y actuaciones por otras enfermedades u otros tumores. Una modalidad acreditada no acredita otra."
        ),
        "evidence": (
            "Vincula cada modalidad a su acto realizado y a su finalidad oncológica. "
            "Ejemplo positivo sintético: «Se resecó el tumor y después recibió radioterapia adyuvante» respalda Cirugía y Radioterapia. "
            "Ejemplo negativo sintético: «Se planteó quimioterapia, que finalmente no se administró; recibe inmunoterapia "
            "para alergia al polen» no respalda ninguna modalidad oncológica."
        ),
    },
    "fecha_ultimo_seguimiento_l": {
        "subject": "Paciente evaluado y su primera línea de tratamiento oncológico.",
        "clinical_scope": (
            "Busca fechas completas vinculadas a una visita de seguimiento, valoración de respuesta o evaluación clínica "
            "plausiblemente atribuible a la primera línea. El hecho debe documentar seguimiento o evaluación de esa línea. "
            "Si el texto permite identificar el último seguimiento elegible de forma inequívoca, propón su fecha. "
            "Si varias fechas conservan un vínculo plausible y el orden clínico o la naturaleza de los eventos no se "
            "resuelve, propón cada fecha candidata por separado para revisión. Una evaluación de progresión en una transición "
            "puede ser candidata si evalúa la primera línea. La fecha más reciente por sí sola no acredita el último seguimiento."
        ),
        "evidence": (
            "Los bloques deben vincular el día completo con el acontecimiento de seguimiento y la primera línea. "
            "Excluye impresión, firma, alta administrativa y fecha del informe salvo que el texto las identifique también "
            "como fecha del evento. Excluye el inicio o la administración aislada del tratamiento, las citas genéricas o "
            "programadas y el seguimiento exclusivo de otra línea. No completes fechas parciales. "
            "Ejemplo positivo sintético: «Valoración de respuesta de primera línea el 03/02/2001; "
            "evaluación de progresión de esa línea el 11/03/2001 antes del cambio», sin claridad sobre el cierre, "
            "permite conservar ambas candidatas. Ejemplo negativo sintético: «Informe impreso el 04/04/2001; revisión "
            "de segunda línea el 02/04/2001» exige abstenerse si no consta seguimiento de la primera línea."
        ),
    },
}


INSTRUCCIONES_V2 = INSTRUCCIONES + """Evalúa la evidencia en dos pasos: identifica el hecho solicitado y luego comprueba
que cada bloque citado acredita ese hecho, su sujeto y, si corresponde, su fecha. Una etiqueta repetida, una
mención cercana o un bloque de metadatos no sustituyen ese vínculo. Si falta, omite esa propuesta.
"""

EVIDENCIA_V2 = {
    "tipo_tumor1": (
        " Lee cada negación con su alcance. Una negación local de un hallazgo actual no anula un diagnóstico personal "
        "previo confirmado y atribuible al tumor evaluado. El contexto familiar no respalda un diagnóstico personal. "
        "Contraste sintético: «Sin nódulos palpables. Antecedente personal confirmado de carcinoma renal» permite "
        "proponer Sólido citando el diagnóstico, no la exploración. «Hermano con linfoma; paciente en estudio» no lo permite."
    ),
    "tipo_de_tratamiento1": (
        " Comprueba un acto de realización para cada modalidad: por ejemplo, administración documentada de un ciclo, "
        "irradiación administrada o resección terapéutica. El nombre de un régimen sin constancia de administración "
        "no demuestra que se haya realizado. Una biopsia diagnóstica no acredita cirugía terapéutica. "
        "Contraste sintético: «Se administró el tercer ciclo de quimioterapia; inmunoterapia prevista; biopsia para "
        "confirmación histológica» solo acredita Quimioterapia."
    ),
    "fecha_ultimo_seguimiento_l": (
        " Empieza por los eventos clínicos, no por una lista de fechas. Una fecha de creación, modificación, impresión "
        "o firma no es la del seguimiento salvo que el texto la vincule al acto clínico. Una cita futura o una anotación "
        "de agenda por sí sola no acredita una evaluación. Conserva varias candidatas si cada una remite a una evaluación "
        "documentada y plausiblemente atribuible a la primera línea, aunque siga incierto cuál es la última. "
        "Contraste sintético: «Creación 10/05/2001. Consulta prevista 12/05/2001. Se evaluó la respuesta de primera línea "
        "el 07/05/2001» solo respalda 07/05/2001."
    ),
}


REFERENCIAS_EXPERIMENTALES_V2 = {
    ("tipo_de_tratamiento1", "cu04/144/fila-342/definicion"),
    ("fecha_ultimo_seguimiento_l", "cu04/144/fila-367/definicion"),
}


def configurar(
    datos: dict, instrucciones_base: str, perfil: PerfilAsistido, *, referencia: str | None = None,
) -> str:
    variable = datos["variable"]
    identificador = variable["id"]
    if perfil == "original" or identificador not in DEFINICIONES:
        return instrucciones_base

    if perfil == "v2" and (identificador, referencia) in REFERENCIAS_EXPERIMENTALES_V2:
        return INSTRUCCIONES_V2

    criterios = {k: v for k, v in variable["criterios"].items() if k not in ("prefix", "context_prefix")}
    variable["criterios"] = {**criterios, **DEFINICIONES[identificador]}
    if perfil == "v2":
        variable["criterios"]["evidence"] += EVIDENCIA_V2[identificador]
        return INSTRUCCIONES_V2
    return INSTRUCCIONES
