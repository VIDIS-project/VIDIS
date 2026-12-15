"""Hechos sintéticos para probar el lote 101."""

OPENLIS = "c_digo_openlis"
FPGMX = "c_digo_fpgmx1"
SEXO = "sexo"
GERMINAL = "mutaci_n_germinal_identifi"
GENES = "gen_es"
EDAD = "edad_diagn_stico"
PRIMARIO = "localizaci_n_tumor"
SEGUNDO_PRIMARIO = "localizaci_n_tumor12"

OPCIONES_O7 = {
    "1": "Colon",
    "2": "mama",
    "3": "páncreas",
    "4": "cabeza y cuello",
    "5": "pulmón",
    "6": "gástrico",
    "7": "intestino delgado",
    "8": "endometrio",
    "9": "ovario",
    "10": "próstata",
    "11": "tracto urinario",
    "12": "tiroides",
    "13": "cerebro",
    "14": "melanoma",
    "15": "piel",
}

CASO_BRCA1_Y_APC_VUS = (
    "Informe genético del paciente:\n"
    "Variante germinal patogénica confirmada en BRCA1.\n"
    "Variante germinal en APC clasificada como VUS (significado incierto)."
)
CASO_VUS_UNICA = (
    "Informe genético del paciente:\n"
    "Única variante germinal en APC clasificada como VUS (significado incierto)."
)
CASO_SOMATICA = (
    "Secuenciación tumoral del paciente:\n"
    "Mutación somática patogénica en BRCA2; sin estudio germinal."
)
CASO_FAMILIAR = (
    "Antecedentes familiares:\n"
    "Madre portadora de mutación germinal patogénica en BRCA1.\n"
    "Paciente pendiente de estudio genético."
)
CASO_DOS_TUMORES_UN_FOLFOX_DIAGNOSTICO = (
    "Informe del paciente.\n"
    "Diagnóstico principal: adenocarcinoma de colon a los 62 años.\n"
    "Segundo tumor primario del paciente: carcinoma de mama a los 58 años.\n"
    "El tumor de mama se trató con cirugía sin fluoropirimidinas."
)
CASO_DOS_TUMORES_UN_FOLFOX_TRATAMIENTO = (
    "Nota oncológica:\n"
    "Para el tumor de colon se administraron 6 ciclos de FOLFOX."
)
CASO_METASTASIS = (
    "Informe del paciente:\n"
    "Adenocarcinoma de colon a los 60 años tratado con capecitabina.\n"
    "Presenta metástasis pulmonares y hepáticas."
)
CASO_DOS_TUMORES_AMBOS_FP = (
    "Informe del paciente.\n"
    "Primer primario: colon a los 58 años, tratado con capecitabina.\n"
    "Segundo tumor primario: gástrico a los 64 años, tratado con FOLFOX."
)

MUTACION = "Mutación germinal patogénica BRCA1 confirmada."
DIAGNOSTICO = "Diagnóstico del único tumor del estudio: colon, a los 62 años."
POSITIVO = {
    OPENLIS: [("Código OpenLis: A001.", "A001")],
    FPGMX: [("Código FPGMX: A001.", "A001")],
    SEXO: [("Sexo registrado: Mujer.", "Mujer")],
    GERMINAL: [(MUTACION, "Sí")],
    GENES: [(MUTACION, "BRCA1")],
    EDAD: [(DIAGNOSTICO, "62 años")],
    PRIMARIO: [(DIAGNOSTICO, "Colon")],
}

# Pasajes originales, valores que propone el doble y citas recortadas cuando proceda.
SIN_RESPALDO = (
    (OPENLIS, "Código OpenLis: 00AB-01/2.", "00AB-01", "Código OpenLis: 00AB-01"),
    (OPENLIS, "Código OpenLis: 00Ab-01/2.", "00AB-01/2", None),
    (OPENLIS, "Código de muestra OpenLis: 001.", "001", None),
    (FPGMX, "Código OpenLis: 001.", "001", None),
    (SEXO, "Se descartó: Sexo registrado: Mujer.", "Mujer", "Sexo registrado: Mujer."),
    (SEXO, "La paciente se llama Ada.", "Mujer", None),
    (GERMINAL, "Mutación germinal patogénica BRCA1 confirmada en la madre.", "Sí", MUTACION[:-1]),
    (GERMINAL, "Panel germinal parcial sin hallazgos.", "No", None),
    (GERMINAL, "Mutación somática patogénica BRCA1 confirmada.", "Sí", None),
    (GENES, "Mutación germinal probablemente patogénica en BRCA1.", "BRCA1", None),
    (GENES, "Mutación germinal patogénica BRCA1 confirmada; BRCA2 es VUS.", "BRCA2", None),
    (GENES, "Mutación germinal patogénica BRCA1 confirmada. Panel: APC.", "APC", None),
    (EDAD, "Edad actual: 62 años.", "62 años", None),
    (EDAD, "Edad al diagnóstico del único tumor del estudio: 62 años o 64 años.", "62 años",
     "Edad al diagnóstico del único tumor del estudio: 62 años"),
    (EDAD, "Diagnóstico del único tumor del estudio: colon, a los 62 años.", "63 años", None),
    (PRIMARIO, "Metástasis hepática. Se tomó biopsia de colon.", "Colon", None),
    (PRIMARIO, "Posible localización primaria del único tumor del estudio: colon.", "Colon",
     "localización primaria del único tumor del estudio: colon."),
    (PRIMARIO, "Localización primaria del único tumor del estudio: colon o mama.", "Colon",
     "Localización primaria del único tumor del estudio: colon"),
)
