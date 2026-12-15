"""Pruebas sintéticas de contrato común para campos categóricos (issue #98)."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from src.cu04.adaptador_llm import AdaptadorLLM, ConfiguracionLLM, RespuestaInferencia
from src.cu04.cli import extraer, extraer_con_motor
from src.cu04.config import CATEGORICOS, ConfigError, diccionario_rcp, load_config
from src.cu04.contracts import clinico, documental
from src.cu04.motor_extraccion import Definicion, PropuestaVariable
from src.cu04.orquestacion import DesenlaceEtapa, RecorridoDigital, ejecutar
from src.cu04.rcp import preparar
from src.cu04.revision import AutomaticBase
from src.cu04.web.presentation import present_result
from tests.test_cu04_rcp import campo, entregas, mencion, resultado

FIXTURES = Path(__file__).parent / "fixtures"
PDF = FIXTURES / "onco_digital_seguimiento.pdf"
CONFIG_PILOTO = FIXTURES / "onco_309_342_367.json"


class MotorControlado:
    def __init__(self, generar):
        self.generar = generar

    def extraer(self, entrada):
        return tuple(self.generar(entrada))


class ClienteDoble:
    def __init__(self, responder):
        self.responder = responder
        self.llamadas = []

    def inferir(self, solicitud, config):
        self.llamadas.append((solicitud, config))
        return self.responder(json.loads(solicitud.datos_json))


def _entrada_sintetica(bloques: list[tuple[str, str]]):
    return documental.desde_datos({
        "id": "E1",
        "estado_global": "procesado_sin_incidencias_detectadas",
        "incidencias": [],
        "documentos": [{
            "id": "D1",
            "nombre_archivo": "sintetico.pdf",
            "estado_validacion": "admitido",
            "numero_paginas": 1,
            "paginas": [{
                "numero": 1,
                "naturaleza": "digital",
                "estado": "contenido_disponible",
                "elementos": [
                    {"id": bloque_id, "clase": "texto", "contenido": texto}
                    for bloque_id, texto in bloques
                ],
            }],
        }],
    })


def _propuesta(variable_id: str, bloque_ids: list[str], menciones: list[dict]) -> PropuestaVariable:
    return PropuestaVariable.model_validate({
        "variable_id": variable_id,
        "desenlace_busqueda": "terminada",
        "bloques_evaluados": [
            {"documento_id": "D1", "pagina": 1, "elemento_id": bloque_id}
            for bloque_id in bloque_ids
        ],
        "menciones": menciones,
    })


def _candidato(
    mention_id: str,
    valor,
    bloque_id: str,
    fragmento: str,
    *,
    polaridad: str = "afirmada",
    sujeto: str = "paciente",
    fecha_hecho: dict | None = None,
) -> dict:
    datos = {
        "id": mention_id,
        "rol": "candidato",
        "polaridad": polaridad,
        "sujeto": sujeto,
        "valor": valor,
        "evidencias": [{
            "referencia": {"documento_id": "D1", "pagina": 1, "elemento_id": bloque_id},
            "fragmento": fragmento,
            "aporta": ["mencion", "fecha_hecho"] if fecha_hecho else ["mencion"],
        }],
    }
    if fecha_hecho is not None:
        datos["fecha_hecho"] = fecha_hecho
    return datos


class CategoricosContratoComunTest(unittest.TestCase):
    def test_regresion_342_cirugia_y_309_linfoma_llegan_al_revisor_y_conservan_367(self):
        cfg = load_config(CONFIG_PILOTO)
        bloques = [
            ("B1", "Tipo de tumor documentado: Linfoma."),
            ("B2", "Tratamiento recibido: Cirugía."),
            ("B3", "El último seguimiento de la primera línea fue el 12/05/2024."),
        ]
        entrada = _entrada_sintetica(bloques)
        ids = [b for b, _ in bloques]

        def propuestas(_entrada):
            return [
                _propuesta("tipo_tumor1", ids, [_candidato("M1", "Linfoma", "B1", bloques[0][1])]),
                _propuesta("tipo_de_tratamiento1", ids, [_candidato("M1", "Cirugía", "B2", bloques[1][1])]),
                _propuesta(
                    "fecha_ultimo_seguimiento_l",
                    ids,
                    [_candidato(
                        "M1", "12/05/2024", "B3", bloques[2][1],
                        fecha_hecho={"expresion": "12/05/2024", "precision": "dia"},
                    )],
                ),
            ]

        clinica = extraer(entrada, cfg, motor=MotorControlado(propuestas))
        preparacion, revision = preparar(entrada, clinica, cfg)

        por_id = {c.campo_id: c for c in preparacion.campos}
        self.assertEqual((por_id["tipo_tumor1"].estado_preparacion, por_id["tipo_tumor1"].valor_preparado), ("validado", 3))
        self.assertEqual(
            (por_id["tipo_de_tratamiento1"].estado_preparacion, por_id["tipo_de_tratamiento1"].valor_preparado),
            ("validado", [1]),
        )
        self.assertEqual(
            (por_id["fecha_ultimo_seguimiento_l"].estado_preparacion, por_id["fecha_ultimo_seguimiento_l"].valor_preparado),
            ("validado", "12/05/2024"),
        )

        vista = {r["campo_id"]: r for r in revision}
        self.assertEqual(vista["tipo_tumor1"]["valor"], 3)
        self.assertEqual(vista["tipo_de_tratamiento1"]["valor"], [1])
        self.assertEqual(
            vista["tipo_de_tratamiento1"]["opciones"],
            {"1": "marcada", "2": "indeterminada", "3": "indeterminada", "4": "indeterminada"},
        )
        self.assertEqual(vista["fecha_ultimo_seguimiento_l"]["valor"], "12/05/2024")

        # Verifica también el paso por AutomaticBase y presentación web del revisor.
        base = AutomaticBase(entrada, clinica, preparacion, cfg, revision)
        campos_rev = {f["fieldId"]: f for f in base.snapshot_json(base.initial("run-98"))["fields"]}
        self.assertEqual(campos_rev["tipo_tumor1"]["validation"], "validado")
        self.assertEqual(campos_rev["tipo_de_tratamiento1"]["validation"], "validado")
        resumen = {etapa: DesenlaceEtapa("ejecutada") for etapa in ("documental", "clinica", "preparacion")}
        paquete = RecorridoDigital(
            resumen, entrada, clinica, preparacion, revision, cfg,
            configuracion_completa=cfg, seleccion=("tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"),
        )
        presentado = present_result("run-98", paquete, uploaded=False)
        campos_web = {f.id: f for f in presentado.fields}
        self.assertEqual((campos_web["tipo_tumor1"].value, campos_web["tipo_tumor1"].displayValue), (3, "Linfoma"))
        self.assertEqual(
            (campos_web["tipo_de_tratamiento1"].value, campos_web["tipo_de_tratamiento1"].displayValue),
            ([1], "Cirugía"),
        )

    def test_todas_las_opciones_ordinarias_de_campos_categoricos_configurados(self):
        cfg = load_config(CONFIG_PILOTO)
        categoricos = [f for f in cfg["fields"] if f["kind"] in CATEGORICOS]
        self.assertTrue(categoricos)

        for definicion in categoricos:
            field_id = definicion["id"]
            kind = definicion["kind"]
            for codigo_texto, etiqueta in definicion["options"].items():
                codigo = int(codigo_texto)
                with self.subTest(campo=field_id, etiqueta=etiqueta, codigo=codigo):
                    cita = f"Registro sintético de {field_id}: {etiqueta}."
                    entrada = _entrada_sintetica([("B1", cita)])
                    motor = MotorControlado(
                        lambda _e, vid=field_id, val=etiqueta, txt=cita: [
                            _propuesta(vid, ["B1"], [_candidato("M1", val, "B1", txt)])
                        ]
                    )
                    clinica = extraer(entrada, cfg, motor=motor, field_ids=frozenset({field_id}))
                    prep, revision = preparar(entrada, clinica, cfg, field_ids=frozenset({field_id}))
                    campo_prep, = prep.campos
                    esperado = [codigo] if kind == "checkbox" else codigo
                    self.assertEqual((campo_prep.estado_preparacion, campo_prep.valor_preparado), ("validado", esperado))
                    self.assertEqual(revision[0]["valor"], esperado)

    def test_seleccion_multiple_342_hasta_vista_revisor(self):
        cfg = load_config(CONFIG_PILOTO)
        bloques = [
            ("B1", "Tratamiento: Cirugía realizada."),
            ("B2", "Tratamiento: Radioterapia adyuvante."),
        ]
        entrada = _entrada_sintetica(bloques)
        motor = MotorControlado(lambda _e: [
            _propuesta("tipo_de_tratamiento1", ["B1", "B2"], [
                _candidato("M1", "Cirugía", "B1", bloques[0][1]),
                _candidato("M2", "Radioterapia", "B2", bloques[1][1]),
            ])
        ])
        clinica = extraer(entrada, cfg, motor=motor, field_ids=frozenset({"tipo_de_tratamiento1"}))
        prep, revision = preparar(entrada, clinica, cfg, field_ids=frozenset({"tipo_de_tratamiento1"}))
        campo_prep, = prep.campos
        self.assertEqual((campo_prep.estado_preparacion, campo_prep.valor_preparado), ("validado", [1, 3]))
        self.assertEqual(
            revision[0]["opciones"],
            {"1": "marcada", "2": "indeterminada", "3": "marcada", "4": "indeterminada"},
        )
        resumen = {etapa: DesenlaceEtapa("ejecutada") for etapa in ("documental", "clinica", "preparacion")}
        paquete = RecorridoDigital(
            resumen, entrada, clinica, prep, revision, {**cfg, "fields": [cfg["fields"][1]]},
            configuracion_completa=cfg, seleccion=("tipo_de_tratamiento1",),
        )
        presentado = present_result("run-98-multi", paquete, uploaded=False)
        self.assertEqual(presentado.fields[0].value, [1, 3])
        self.assertEqual(presentado.fields[0].displayValue, "Cirugía, Radioterapia")

    def test_codigos_numericos_o_textuales_directos_no_se_interpretan_como_codigos_internos(self):
        cfg = load_config(CONFIG_PILOTO)
        for field_id, valor in (
            ("tipo_de_tratamiento1", 1),
            ("tipo_de_tratamiento1", "1"),
            ("tipo_de_tratamiento1", 2),
            ("tipo_de_tratamiento1", "2"),
            ("tipo_tumor1", 3),
            ("tipo_tumor1", "3"),
            ("tipo_tumor1", "Sarcoma"),
        ):
            with self.subTest(campo=field_id, valor=valor):
                cita = f"Registro sintético con valor {valor}."
                entrada = _entrada_sintetica([("B1", cita)])
                motor = MotorControlado(
                    lambda _e, vid=field_id, val=valor, txt=cita: [
                        _propuesta(vid, ["B1"], [_candidato("M1", val, "B1", txt)])
                    ]
                )
                clinica = extraer(entrada, cfg, motor=motor, field_ids=frozenset({field_id}))
                prep, _ = preparar(entrada, clinica, cfg, field_ids=frozenset({field_id}))
                campo_prep, = prep.campos
                self.assertEqual((campo_prep.estado_preparacion, campo_prep.valor_preparado), ("pendiente", None))
                self.assertTrue(any(i.tipo == "correspondencia" for i in campo_prep.incidencias))

        # Si una etiqueta canónica tiene apariencia numérica ("01" -> código 21), se resuelve por etiqueta y no por código.
        serie = campo("serie_sintetica", "dropdown", options={"21": "01", "42": "02"})
        entrada, clinica = entregas(resultado("serie_sintetica", mencion("01")))
        prep, _ = preparar(entrada, clinica, {"version": 2, "dictionary_ref": "sintetico", "fields": [serie]})
        self.assertEqual((prep.campos[0].estado_preparacion, prep.campos[0].valor_preparado), ("validado", 21))

        for crudo in (21, "21"):
            with self.subTest(crudo=crudo):
                entrada, clinica = entregas(resultado("serie_sintetica", mencion(crudo)))
                prep, _ = preparar(entrada, clinica, {"version": 2, "dictionary_ref": "sintetico", "fields": [serie]})
                self.assertEqual((prep.campos[0].estado_preparacion, prep.campos[0].valor_preparado), ("pendiente", None))

    def test_campos_sinteticos_nuevos_sin_matches_cubren_dropdown_radio_checkbox_y_codigos_locales(self):
        campos_v2 = [
            campo("estado_funcional_nuevo", "radio", options={"1": "Activo", "2": "Limitado", "99": "Sin dato"},
                  absence_codes=[99], absence={"code": 99, "rule_ref": "sintetico/ausencia"}),
            campo("via_admin_nueva", "dropdown", options={"1": "Oral", "2": "Intravenosa"}),
            campo("modalidades_nuevas", "checkbox", options={"1": "Básica", "2": "Combinada", "3": "Experimental"}),
        ]
        cfg_v2 = {"version": 2, "dictionary_ref": "sintetico-v2", "fields": campos_v2}

        # Dos campos distintos reutilizan los códigos 1 y 2 con significados distintos sin interferirse.
        entrada, clinica = entregas(
            resultado("estado_funcional_nuevo", mencion("Activo")),
            resultado("via_admin_nueva", mencion("Intravenosa")),
            resultado("modalidades_nuevas", mencion("Básica"), mencion("Experimental")),
        )
        prep, revision = preparar(entrada, clinica, cfg_v2)
        por_id = {c.campo_id: c for c in prep.campos}
        self.assertEqual((por_id["estado_funcional_nuevo"].estado_preparacion, por_id["estado_funcional_nuevo"].valor_preparado), ("validado", 1))
        self.assertEqual((por_id["via_admin_nueva"].estado_preparacion, por_id["via_admin_nueva"].valor_preparado), ("validado", 2))
        self.assertEqual((por_id["modalidades_nuevas"].estado_preparacion, por_id["modalidades_nuevas"].valor_preparado), ("validado", [1, 3]))
        vista = {r["campo_id"]: r for r in revision}
        self.assertEqual(vista["estado_funcional_nuevo"]["valor"], 1)
        self.assertEqual(vista["via_admin_nueva"]["valor"], 2)
        self.assertEqual(vista["modalidades_nuevas"]["valor"], [1, 3])
        self.assertEqual(
            vista["modalidades_nuevas"]["opciones"],
            {"1": "marcada", "2": "indeterminada", "3": "marcada"},
        )

        # Una etiqueta de otro campo no cruza hacia otro identificador aunque compartan código 1.
        entrada_cruce, clinica_cruce = entregas(
            resultado("estado_funcional_nuevo", mencion("Oral")),
            resultado("via_admin_nueva", mencion("Activo")),
            resultado("modalidades_nuevas", estado="no_encontrado", motivo="Sin mención."),
        )
        prep_cruce, _ = preparar(entrada_cruce, clinica_cruce, cfg_v2)
        self.assertEqual(
            [(c.campo_id, c.estado_preparacion, c.valor_preparado) for c in prep_cruce.campos],
            [
                ("estado_funcional_nuevo", "pendiente", None),
                ("via_admin_nueva", "pendiente", None),
                ("modalidades_nuevas", "sin_dato", None),
            ],
        )

    def test_conserva_alias_ausencia_codigos_reservados_y_negaciones(self):
        radio = campo(
            "estado_clinico", "radio",
            options={"1": "Presente", "2": "En remisión", "99": "No consta"},
            matches={"activo": 1},
            absence_codes=[99],
            absence={"code": 99, "rule_ref": "sintetico/ausencia"},
        )
        casilla = campo("terapias", "checkbox", options={"1": "Cirugía", "2": "Quimioterapia"})
        cfg = {"version": 2, "dictionary_ref": "sintetico", "fields": [radio, casilla]}

        # Alias explícito + negación en checkbox (marca 1, descarta 2).
        entrada, clinica = entregas(
            resultado("estado_clinico", mencion("activo")),
            resultado("terapias", mencion("Cirugía"), mencion("Quimioterapia", polaridad="negada")),
        )
        prep, _ = preparar(entrada, clinica, cfg)
        self.assertEqual(prep.campos[0].valor_preparado, 1)
        self.assertEqual(prep.campos[1].valor_preparado, [1])
        self.assertEqual(
            [(o.codigo, o.estado) for o in prep.campos[1].opciones],
            [(1, "marcada"), (2, "no_marcada")],
        )

        # Código reservado propuesto como mención afirmada queda incompatible.
        entrada_res, clinica_res = entregas(
            resultado("estado_clinico", mencion("No consta")),
            resultado("terapias", estado="no_encontrado", motivo="Sin mención."),
        )
        prep_res, _ = preparar(entrada_res, clinica_res, cfg)
        self.assertEqual((prep_res.campos[0].estado_preparacion, prep_res.campos[0].valor_preparado), ("incompatible", None))
        self.assertEqual(prep_res.campos[0].incidencias[0].tipo, "validacion")

        # Ausencia documental codifica el código reservado autorizado.
        entrada_aus, clinica_aus = entregas(
            resultado("estado_clinico", estado="no_encontrado", motivo="Sin mención."),
            resultado("terapias", estado="no_encontrado", motivo="Sin mención."),
        )
        prep_aus, _ = preparar(entrada_aus, clinica_aus, cfg)
        self.assertEqual((prep_aus.campos[0].estado_preparacion, prep_aus.campos[0].valor_preparado), ("validado", 99))

        # Negación de etiqueta canónica en radio sin negated_matches no prepara el código negado.
        entrada_neg, clinica_neg = entregas(
            resultado("estado_clinico", mencion("En remisión", polaridad="negada"), estado="negacion_documentada"),
            resultado("terapias", estado="no_encontrado", motivo="Sin mención."),
        )
        prep_neg, _ = preparar(entrada_neg, clinica_neg, cfg)
        self.assertEqual((prep_neg.campos[0].estado_preparacion, prep_neg.campos[0].valor_preparado), ("pendiente", None))

    def test_colision_de_alias_o_etiquetas_duplicadas_falla_sin_resolverse_silenciosamente(self):
        casos = [
            campo("c1", "dropdown", options={"1": "Cirugía", "2": "Quimioterapia"}, matches={"Cirugía": 2}),
            campo("c2", "checkbox", options={"1": "Cirugía", "2": "Quimioterapia"}, matches={"cirugía": 2}),
            campo("c3", "checkbox", options={"1": "Cirugía", "2": "Quimioterapia"}, negated_matches={"Cirugía": 2}),
            campo("c4", "radio", options={"1": "Otro", "2": "otro"}),
        ]
        for definicion in casos:
            with self.subTest(campo=definicion["id"]):
                with self.assertRaises(ConfigError):
                    diccionario_rcp({"version": 2, "dictionary_ref": "sintetico", "fields": [definicion]})

    def test_mantiene_comprobaciones_de_sujeto_polaridad_cita_literal_y_referencia(self):
        cfg = load_config(CONFIG_PILOTO)
        cita = "La madre recibió cirugía."
        entrada = _entrada_sintetica([("B1", cita)])

        # Sujeto familiar no prepara el campo.
        motor_familiar = MotorControlado(lambda _e: [
            _propuesta("tipo_de_tratamiento1", ["B1"], [_candidato("M1", "Cirugía", "B1", cita, sujeto="familiar")])
        ])
        clinica_fam = extraer(entrada, cfg, motor=motor_familiar, field_ids=frozenset({"tipo_de_tratamiento1"}))
        prep_fam, _ = preparar(entrada, clinica_fam, cfg, field_ids=frozenset({"tipo_de_tratamiento1"}))
        self.assertEqual((prep_fam.campos[0].estado_preparacion, prep_fam.campos[0].valor_preparado), ("sin_dato", None))

        # Polaridad sospechada no prepara el campo.
        motor_sosp = MotorControlado(lambda _e: [
            _propuesta("tipo_de_tratamiento1", ["B1"], [_candidato("M1", "Cirugía", "B1", cita, polaridad="sospechada")])
        ])
        clinica_sosp = extraer(entrada, cfg, motor=motor_sosp, field_ids=frozenset({"tipo_de_tratamiento1"}))
        prep_sosp, _ = preparar(entrada, clinica_sosp, cfg, field_ids=frozenset({"tipo_de_tratamiento1"}))
        self.assertEqual((prep_sosp.campos[0].estado_preparacion, prep_sosp.campos[0].valor_preparado), ("pendiente", None))

        # Cita no literal se rechaza en CLI-001.
        motor_cita = MotorControlado(lambda _e: [
            _propuesta("tipo_de_tratamiento1", ["B1"], [_candidato("M1", "Cirugía", "B1", "Cita inventada.")])
        ])
        [resultado] = extraer(entrada, cfg, motor=motor_cita,
                              field_ids=frozenset({"tipo_de_tratamiento1"})).resultados
        self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
        self.assertEqual(resultado.menciones, [])

        # Referencia documental inexistente se rechaza en CLI-001.
        motor_ref = MotorControlado(lambda _e: [
            _propuesta("tipo_de_tratamiento1", ["B1"], [_candidato("M1", "Cirugía", "B99", cita)])
        ])
        [resultado] = extraer(entrada, cfg, motor=motor_ref,
                              field_ids=frozenset({"tipo_de_tratamiento1"})).resultados
        self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
        self.assertEqual(resultado.menciones, [])

    def test_adaptador_llm_envia_etiquetas_canonicas_sin_matches_ni_codigos_internos(self):
        def responder(datos):
            return RespuestaInferencia(json.dumps({
                "variable_id": datos["variable"]["id"],
                "desenlace_busqueda": "terminada",
                "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
                "menciones": [],
            }))

        cliente = ClienteDoble(responder)
        recorrido = ejecutar([PDF], CONFIG_PILOTO, True, motor=AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente))
        self.assertEqual(recorrido.resumen["clinica"].estado, "ejecutada")
        self.assertEqual(len(cliente.llamadas), 3)

        por_variable = {}
        for solicitud, _ in cliente.llamadas:
            datos = json.loads(solicitud.datos_json)
            por_variable[datos["variable"]["id"]] = (solicitud, datos["variable"])

        sol_309, var_309 = por_variable["tipo_tumor1"]
        self.assertEqual(var_309["criterios"]["options"], ["Sólido", "Leucemia", "Linfoma"])
        self.assertNotIn("matches", var_309["criterios"])
        self.assertEqual(
            sol_309.esquema_json["$defs"]["Mencion"]["anyOf"][0]["properties"]["valor"]["anyOf"],
            [{"type": "string", "enum": ["Sólido", "Leucemia", "Linfoma"]}, {"type": "null"}],
        )

        sol_342, var_342 = por_variable["tipo_de_tratamiento1"]
        self.assertIn("efectivamente realizado", var_342["criterios"]["clinical_scope"])
        self.assertIn("prescrito", var_342["criterios"]["clinical_scope"])
        self.assertIn("programado", var_342["criterios"]["clinical_scope"])
        self.assertIn("contexto", sol_342.instrucciones)
        self.assertEqual(
            var_342["criterios"]["options"],
            ["Cirugía", "Quimioterapia", "Radioterapia", "Inmunoterapia"],
        )
        self.assertNotIn("matches", var_342["criterios"])
        self.assertEqual(
            sol_342.esquema_json["$defs"]["Mencion"]["properties"]["valor"]["anyOf"],
            [{"type": "string", "enum": ["Cirugía", "Quimioterapia", "Radioterapia", "Inmunoterapia"]}, {"type": "null"}],
        )
        self.assertIn("etiquetas canónicas", sol_342.instrucciones)

        sol_367, var_367 = por_variable["fecha_ultimo_seguimiento_l"]
        self.assertEqual(var_367["criterios"]["kind"], "date_dmy")
        self.assertNotIn("enum", json.dumps(sol_367.esquema_json["$defs"]["Mencion"]["properties"]["valor"]))

        # También excluye códigos de ausencia reservados en campos v2 con radio.
        entrada = _entrada_sintetica([("B1", "Estado: Activo.")])
        definicion_radio = Definicion(
            "estado_nuevo",
            "sintetico/estado",
            {
                "kind": "radio",
                "options": {"1": "Activo", "2": "Inactivo", "99": "Sin dato"},
                "absence_codes": [99],
                "matches": {"activo": 1},
            },
        )
        cliente_v2 = ClienteDoble(responder)
        adaptador = AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente_v2)
        with patch("src.cu04.adaptador_llm.procedencia_acreditada", return_value=True):
            extraer_con_motor(entrada, (definicion_radio,), adaptador)
        sol_radio, _ = cliente_v2.llamadas[0]
        datos_radio = json.loads(sol_radio.datos_json)
        self.assertEqual(datos_radio["variable"]["criterios"]["options"], ["Activo", "Inactivo"])
        self.assertNotIn("matches", datos_radio["variable"]["criterios"])
        self.assertEqual(
            sol_radio.esquema_json["$defs"]["Mencion"]["anyOf"][0]["properties"]["valor"]["anyOf"],
            [{"type": "string", "enum": ["Activo", "Inactivo"]}, {"type": "null"}],
        )

    def _recorrer_respuesta(self, ids_y_criterios, menciones):
        entrada = _entrada_sintetica([("B1", "No se realizó Beta. Se realizó Delta.")])

        def responder(datos):
            propuesta = _propuesta(datos["variable"]["id"], ["B1"], menciones)
            salida = propuesta.model_dump(mode="json")
            referencia = datos["bloques"][0]["referencia"]
            salida["bloques_evaluados"] = [referencia]
            for mencion in salida["menciones"]:
                for evidencia in mencion["evidencias"]:
                    evidencia["referencia"] = referencia
            return RespuestaInferencia(json.dumps(salida))

        cliente = ClienteDoble(responder)
        adaptador = AdaptadorLLM(ConfiguracionLLM("ficticio"), cliente)
        with patch("src.cu04.adaptador_llm.procedencia_acreditada", return_value=True):
            clinica = extraer_con_motor(
                entrada, tuple(Definicion(id_, "sintetico", criterios) for id_, criterios in ids_y_criterios),
                adaptador,
            )
        return entrada, clinica, cliente.llamadas[0][0]

    def test_negaciones_explicitas_desde_el_contrato_hasta_revision(self):
        for tipo in CATEGORICOS:
            with self.subTest(tipo=tipo):
                criterios = {
                    "kind": tipo,
                    "options": {"4": "Descartado", "8": "Confirmado"},
                    "negated_matches": {"Beta": 4},
                }
                entrada, clinica, solicitud = self._recorrer_respuesta(
                    [("estado_ficticio", criterios)],
                    [_candidato("M1", "Beta", "B1", "No se realizó Beta.", polaridad="negada")],
                )
                proyectado = json.loads(solicitud.datos_json)["variable"]["criterios"]
                self.assertEqual(proyectado["negated_options"], ["Beta", "Descartado", "Confirmado"]
                                 if tipo == "checkbox" else ["Beta"])
                afirmativa, negativa = solicitud.esquema_json["$defs"]["Mencion"]["anyOf"]
                self.assertNotIn("Beta", afirmativa["properties"]["valor"]["anyOf"][0]["enum"])
                self.assertEqual(negativa["properties"]["polaridad"]["enum"], ["negada"])
                self.assertIn("Beta", negativa["properties"]["valor"]["anyOf"][0]["enum"])
                self.assertIn("evidencias", negativa["required"])
                self.assertEqual(clinica.resultados[0].estado, "negacion_documentada")
                self.assertEqual(clinica.resultados[0].menciones[0].evidencias[0].fragmento, "No se realizó Beta.")
                cfg = {"version": 2, "dictionary_ref": "sintetico",
                       "fields": [campo("estado_ficticio", tipo, options=criterios["options"],
                                        negated_matches=criterios["negated_matches"])]}
                prep, revision = preparar(entrada, clinica, cfg)
                self.assertEqual(prep.campos[0].valor_preparado, [] if tipo == "checkbox" else 4)
                if tipo == "checkbox":
                    self.assertEqual([o.estado for o in prep.campos[0].opciones], ["no_marcada", "indeterminada"])
                base = AutomaticBase(entrada, clinica, prep, cfg, revision)
                self.assertEqual(base.snapshot_json(base.initial("run-98"))["fields"][0]["validation"], "validado")

    def test_respuesta_parcial_conserva_evidencia_y_distingue_formato(self):
        _, clinica, _ = self._recorrer_respuesta(
            [("tratamientos", {"kind": "checkbox", "options": {"8": "Delta"}})],
            [_candidato("M1", "Delta", "B1", "Se realizó Delta."),
             _candidato("M2", 8, "B1", "No se realizó Beta.")],
        )
        resultado = clinica.resultados[0]
        self.assertEqual(resultado.cobertura.desenlace_busqueda, "interrumpida")
        self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
        self.assertIn("formato categórico", resultado.motivo)
        self.assertEqual([(m.valor, m.evidencias[0].fragmento) for m in resultado.menciones],
                         [("Delta", "Se realizó Delta.")])

    def test_solo_reservadas_permite_abstencion_y_no_expone_codigos(self):
        _, clinica, solicitud = self._recorrer_respuesta(
            [("reserva", {"kind": "radio", "options": {"99": "Sin dato"}, "absence_codes": [99],
                          "matches": {"no consta": 99}, "context_prefix": "Estado general"})],
            [],
        )
        criterios = json.loads(solicitud.datos_json)["variable"]["criterios"]
        self.assertEqual(criterios["options"], [])
        self.assertEqual(criterios["context_prefix"], "Estado general")
        self.assertNotIn("99", solicitud.datos_json)
        self.assertNotIn("Sin dato", solicitud.datos_json)
        self.assertEqual(solicitud.esquema_json["$defs"]["Mencion"]["properties"]["valor"]["type"], "null")
        self.assertEqual(clinica.resultados[0].estado, "no_encontrado")

    def test_normalizacion_rechaza_colisiones_y_respeta_etiquetas_numericas(self):
        for otra in (" Cafe\u0301 ", "CAFÉ"):
            cfg = {"version": 2, "dictionary_ref": "sintetico",
                   "fields": [campo("etiquetas", "radio", options={"1": "Café", "2": otra})]}
            with self.subTest(otra=otra), self.assertRaises(ConfigError):
                diccionario_rcp(cfg)
        criterios = {"kind": "dropdown", "options": {"21": "Frío", "42": "21"}}
        entrada, clinica, _ = self._recorrer_respuesta(
            [("etiquetas", criterios)], [_candidato("M1", "21", "B1", "Se realizó Delta.")],
        )
        prep, _ = preparar(entrada, clinica, {"version": 2, "dictionary_ref": "sintetico",
                                            "fields": [campo("etiquetas", "dropdown",
                                                             options=criterios["options"])]})
        self.assertEqual(prep.campos[0].valor_preparado, 42)

    def test_alias_afirmado_del_checkbox_historico_y_alternativas(self):
        cfg = load_config(CONFIG_PILOTO)
        for campo_v1 in cfg["fields"]:
            campo_v1.pop("clinical_scope", None)
        entrada, clinica = entregas(
            resultado("tipo_de_tratamiento1", mencion("  RECIBIO\u0301 QUIMIOTERAPIA.  "), mencion("Cirugía")),
        )
        prep, revision = preparar(entrada, clinica, cfg, field_ids=frozenset({"tipo_de_tratamiento1"}))
        self.assertEqual(prep.campos[0].valor_preparado, [1, 2])
        self.assertEqual(revision[0]["opciones"],
                         {"1": "marcada", "2": "marcada", "3": "indeterminada", "4": "indeterminada"})

    def test_alias_de_negacion_y_codigo_reservado_no_valen_como_afirmacion(self):
        criterios = {
            "kind": "radio", "options": {"4": "Descartado", "8": "Confirmado", "99": "Sin dato"},
            "negated_matches": {"Beta": 4, "No registrado": 99},
            "absence_codes": [99], "absence": {"code": 99, "rule_ref": "sintetico/ausencia"},
        }
        for valor, polaridad in (("Beta", "afirmada"), ("Sin dato", "afirmada"), ("No registrado", "negada")):
            with self.subTest(valor=valor, polaridad=polaridad):
                entrada, clinica, solicitud = self._recorrer_respuesta(
                    [("estado_ficticio", criterios)],
                    [_candidato("M1", valor, "B1", "No se realizó Beta.", polaridad=polaridad)],
                )
                proyectado = json.loads(solicitud.datos_json)["variable"]["criterios"]
                self.assertEqual(proyectado["negated_options"], ["Beta"])
                self.assertEqual(proyectado["options"], ["Descartado", "Confirmado"])
                r, = clinica.resultados
                self.assertEqual(r.estado, "ambiguo_o_insuficiente")
                self.assertEqual(r.cobertura.desenlace_busqueda, "interrumpida")
                cfg = {"version": 2, "dictionary_ref": "sintetico", "fields": [
                    campo("estado_ficticio", "radio", **{k: v for k, v in criterios.items() if k != "kind"}),
                ]}
                prep, _ = preparar(entrada, clinica, cfg)
                self.assertIsNone(prep.campos[0].valor_preparado)
