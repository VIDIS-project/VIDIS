"""Casos sintéticos para probar ECOG previo (341/O8) y RECIST explícito (405/O12) (#145)."""

ECOG = "ecog"
RECIST = "recist"
EVOLUCION = "evolucion_cancer"
TUMOR_PILOTO = "tipo_tumor1"

OPCIONES_O8 = {
    "0": "0",
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "4",
    "5": "5",
}

OPCIONES_O12 = {
    "1": "Complete response",
    "2": "Partial response",
    "3": "Stable disease",
    "4": "Progressive disease",
}

CASO_ECOG_VALORACION_CLINICA = (
    "Informe del paciente. Diagnóstico confirmado: adenocarcinoma de colon.\n"
    "Valoración basal el 10/01/2024 previa al inicio del esquema sistémico: ECOG 1.\n"
    "Reevaluación posterior el 20/08/2024 tras progresión tumoral: empeoramiento funcional a ECOG 2."
)
CASO_ECOG_TRATAMIENTO_FOLFOX = (
    "Nota oncológica del episodio: el 15/01/2024 inició tratamiento administrado con FOLFOX para el tumor de colon."
)

CASO_ECOG_OTRO_EPISODIO = (
    "Informe del paciente.\n"
    "Episodio previo de melanoma cutáneo en 2021 tratado exclusivamente con cirugía: ECOG 0.\n"
    "Episodio actual de adenocarcinoma de colon con capecitabina administrada desde marzo de 2024, "
    "sin grado ECOG basal consignado."
)
CASO_ECOG_SINTOMAS_SIN_ESCALA = (
    "Informe del paciente con adenocarcinoma de colon antes de iniciar FOLFOX:\n"
    "Presenta astenia leve, deambula de forma autónoma y conserva Karnofsky 80 %, sin grado ECOG registrado."
)
CASO_ECOG_RANGO_AMBIGUO = (
    "Informe del paciente con adenocarcinoma de colon previo al inicio de capecitabina:\n"
    "Estado funcional basal dudoso, consignado como ECOG 1-2."
)

CASO_RECIST_FOLFOX_TRATAMIENTO = (
    "Informe del paciente. Adenocarcinoma de colon tratado con 4 ciclos administrados de FOLFOX."
)
CASO_RECIST_FOLFOX_EVALUACION = (
    "Nota de reevaluación oncológica del tratamiento con FOLFOX: evaluación RECIST 1.1 Partial response."
)

CASO_RECIST_OTRO_TRATAMIENTO = (
    "Informe del paciente.\n"
    "Carcinoma pulmonar previo tratado con pembrolizumab en monoterapia: evaluación RECIST 1.1 Partial response.\n"
    "Adenocarcinoma gástrico actual en curso con capecitabina administrada, pendiente de primera valoración de respuesta."
)

CASO_RECIST_ORDEN_INEQUIVOCO_TRATAMIENTO = (
    "Informe del paciente. Adenocarcinoma de colon con inicio de FOLFOX administrado el 15/01/2024."
)
CASO_RECIST_ORDEN_INEQUIVOCO_EVALUACIONES = (
    "Primera evaluación de respuesta de FOLFOX el 10/04/2024 (RECIST 1.1): Partial response.\n"
    "Segunda evaluación de respuesta de FOLFOX el 18/09/2024 (RECIST 1.1): Progressive disease."
)

CASO_RECIST_ORDEN_DUDOSO = (
    "Informe del paciente con adenocarcinoma de colon tratado con capecitabina.\n"
    "Constan dos anotaciones sin fecha ni orden clínico verificable: evaluación RECIST Stable disease "
    "y evaluación RECIST Progressive disease."
)

CASO_MEDIDAS_SIN_RECIST = (
    "Informe del paciente con adenocarcinoma de colon tras 6 ciclos administrados de FOLFOX:\n"
    "En TC toracoabdominopélvica las lesiones hepáticas diana pasan de 42 mm a 27 mm (reducción del 35 %), "
    "sin categoría RECIST consignada."
)

CASO_PROGRESION_406_SIN_RECIST_405 = (
    "Informe del paciente, episodio de adenocarcinoma de colon tratado con FOLFOX:\n"
    "Se documenta progresión clínica y peritoneal del cáncer durante el seguimiento, sin evaluación RECIST."
)

CASO_FAMILIAR_AJENO = (
    "Antecedentes familiares: padre con carcinoma de colon tratado con FOLFOX, ECOG 1 basal y "
    "evaluación RECIST Complete response.\n"
    "Paciente actual pendiente de iniciar estudio y sin valoración funcional ni de respuesta."
)
