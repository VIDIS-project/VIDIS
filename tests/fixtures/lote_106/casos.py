LINE = "l_nea_de_tratamiento_1"
CYCLE = "ciclo_n_mero"
REDUCTION = "reducci_n_dosis"
REDUCTION_CYCLE = "ciclo_reducci_n_dosis"
REDUCTION_AMOUNT = "porcentaje_reducci_n_de_do"
INCREASE = "aumento_dosis"
INCREASE_CYCLE = "ciclo_aumento_dosis"
INCREASE_AMOUNT = "porcentaje_cantidad_aument"
DELAY = "retraso_en_la_dosis"
DELAY_DETAIL = "especificar_retraso_en_la"
GRADES = {
    "grado_ctcae_anemia": "anemia",
    "grado_ctcae_leucopenia": "leucopenia",
    "grado_ctcae_trombocitopenia": "trombocitopenia",
    "grado_ctcae_nauseas": "náuseas",
    "grado_ctcae_v_mitos": "vómitos",
    "grado_ctcae_mucositis": "mucositis",
    "grado_ctcae_diarrea": "diarrea",
    "grado_ctcae_neuropat_a": "neuropatía",
    "grado_ctcae_s_ndrome_mano": "síndrome mano-pie",
    "grado_ctcae_alopecia": "alopecia",
}
DIARRHEA = "grado_ctcae_diarrea"
REDUCED = "Segunda línea, ciclo 3: se redujo la dosis un 20 %."
INCREASED = "Segunda línea, ciclo 3: se aumentó la dosis en 50 mg."
DELAYED = "Segunda línea, ciclo 3: se retrasó la dosis siete días."
POSITIVE = {
    LINE: (REDUCED, "Segunda línea"), CYCLE: (REDUCED, 3),
    REDUCTION: (REDUCED, "Sí"), REDUCTION_CYCLE: (REDUCED, "ciclo 3"),
    REDUCTION_AMOUNT: (REDUCED, "20 %"),
    INCREASE: (INCREASED, "Sí"), INCREASE_CYCLE: (INCREASED, "ciclo 3"),
    INCREASE_AMOUNT: (INCREASED, "50 mg"),
    DELAY: (DELAYED, "Sí"), DELAY_DETAIL: (DELAYED, "siete días"),
    **{field: (f"Segunda línea, ciclo 3: {effect} CTCAE grado 2.", "2")
       for field, effect in GRADES.items()},
}
