import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.cu04.cli import ErrorLoteClinico, definiciones_lote
from src.cu04.config import ConfigError, load_config
from src.cu04.web import create_app
from tests.test_cu04_lotes import lote


def _campos_compartidos():
    estacion = lote("qa_station", kind="dropdown", options={"4": "Boreal"})
    verificado = lote("qa_verified", kind="yesno", options={"0": "No", "1": "Sí"})
    estacion["fields"][0]["variable_id"] = verificado["clinical"][0]["id"]
    return estacion, verificado


class CargaLotesTest(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name)

    def escribir(self, nombre, lote):
        ruta = self.ruta / nombre
        ruta.write_text(json.dumps(lote), encoding="utf-8")
        return ruta

    def test_base_asistida_cambia_solo_las_dos_definiciones_clinicas(self):
        raiz = Path(__file__).resolve().parents[1]
        piloto = load_config(raiz / "tests/fixtures/onco_309_342_367.json")
        lotes = raiz / "config/lotes"
        historica = load_config(lotes, piloto=piloto)
        asistida = load_config(lotes, piloto=piloto, asistida=True)

        self.assertEqual(asistida["fields"], historica["fields"])
        self.assertNotEqual(asistida["dictionary_ref"], historica["dictionary_ref"])
        cambios = {nueva["id"] for anterior, nueva in
                   zip(historica["clinical"], asistida["clinical"], strict=True) if anterior != nueva}
        self.assertEqual(cambios, {"tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"})

    def test_composicion_conserva_tipo_y_unidad_clinicos(self):
        datos = lote("cantidad", kind="number")
        datos["clinical"][0].update(value_type="number", unit="mmol/L")
        config = load_config(self.escribir("cantidad.json", datos))
        definicion, = definiciones_lote(config, frozenset({"cantidad"}))
        self.assertEqual(definicion.criterios["value_type"], "number")
        self.assertEqual(definicion.criterios["unit"], "mmol/L")

    def test_definiciones_compartidas_incompatibles_entre_fragmentos(self):
        for kind, options, matches in (
            ("dropdown", {"4": "Boreal"}, {}),
            ("yesno", {"0": "No", "1": "Sí"}, {"confirmado": 1}),
        ):
            with self.subTest(kind=kind):
                estacion, verificado = _campos_compartidos()
                estacion["fields"][0].update(kind=kind, options=options, matches=matches)
                self.escribir("a.json", estacion)
                self.escribir("b.json", verificado)
                with self.assertRaisesRegex(ConfigError, r"qa_station.*qa_verified"):
                    load_config(self.ruta)

    def test_definicion_compartida_compatible_y_seleccion(self):
        estacion, verificado = _campos_compartidos()
        estacion["fields"][0].update(kind="yesno", options={"1": "Sí", "0": "No"})
        self.escribir("a.json", estacion)
        self.escribir("b.json", verificado)
        configuracion = load_config(self.ruta)
        ambas = frozenset({"qa_station", "qa_verified"})
        definicion, = definiciones_lote(configuracion, ambas)
        self.assertEqual(definicion.id, "clin_qa_verified")
        self.assertEqual(definiciones_lote(configuracion, frozenset({"qa_station"})), (definicion,))
        self.assertEqual(definiciones_lote(configuracion, frozenset()), ())

        configuracion["fields"][0]["matches"] = {"confirmado": 1}
        with self.assertRaises(ErrorLoteClinico):
            definiciones_lote(configuracion, ambas)

    def test_yesno_rechaza_opciones_y_codigos_incompatibles(self):
        for reglas in (
            {"options": {"0": "No", "1": "Sí", "2": "A veces"}},
            {"options": {"0": "Sí", "1": "No"}},
            {"options": {"1": "Sí"}},
            {"negated_matches": {"descartado": 1}},
            {"negated_matches": {"Sí": 0}},
            {"absence_codes": [0]},
        ):
            with self.subTest(reglas=reglas):
                datos = lote("qa_verified", kind="yesno", options={"0": "No", "1": "Sí"})
                datos["fields"][0].update(reglas)
                ruta = self.escribir("yesno.json", datos)
                with self.assertRaisesRegex(ConfigError, "qa_verified.*yesno"):
                    load_config(ruta)

    def test_yesno_normalizado_y_radio_con_semantica_propia(self):
        ruta = self.escribir("binario.json", lote(
            "qa_verified", kind="yesno", options={"0": " NO ", "1": "SI\u0301"},
            matches={"si": 1}, negated_matches={"descartado": 0},
        ))
        campo, = load_config(ruta)["fields"]
        self.assertEqual(campo["matches"], {"si": 1})
        self.assertEqual(campo["negated_matches"], {"descartado": 0})

        ruta = self.escribir("radio.json", lote("serie", kind="radio", options={"0": "Estándar", "5": "Especial"}))
        campo, = load_config(ruta)["fields"]
        self.assertEqual(campo["options"], {"0": "Estándar", "5": "Especial"})

    def test_yesno_alias_binarios_con_y_sin_tilde(self):
        for alias in (" SÍ ", " SI ", " SI\u0301 "):
            for mapa, codigo, valido in (
                ("matches", 1, True),
                ("matches", 0, False),
                ("negated_matches", 0, False),
                ("negated_matches", 1, False),
            ):
                with self.subTest(alias=alias, mapa=mapa, codigo=codigo):
                    ruta = self.escribir("binario.json", lote(
                        "qa_verified", kind="yesno", options={"0": "No", "1": "Sí"},
                        **{mapa: {alias: codigo}},
                    ))
                    if valido:
                        campo, = load_config(ruta)["fields"]
                        self.assertEqual(list(campo[mapa].values()), [1])
                    else:
                        with self.assertRaises(ConfigError):
                            load_config(ruta)

    def test_yesno_acepta_no_en_ambos_mapas_y_dropdown_distingue_tildes(self):
        ruta = self.escribir("binario.json", lote(
            "qa_verified", kind="yesno", options={"0": "No", "1": "Sí"},
            matches={"No": 0}, negated_matches={"No": 0},
        ))
        campo, = load_config(ruta)["fields"]
        self.assertEqual((campo["matches"], campo["negated_matches"]), ({"no": 0}, {"no": 0}))

        ruta = self.escribir("categoria.json", lote(
            "qa_station", kind="dropdown", options={"0": "Sur", "1": "Sí"},
            matches={"si": 0}, negated_matches={"si": 0},
        ))
        campo, = load_config(ruta)["fields"]
        self.assertEqual((campo["matches"], campo["negated_matches"]), ({"si": 0}, {"si": 0}))

    def test_json_rechaza_miembros_duplicados_antes_de_validar_modelo(self):
        base = json.dumps(lote("qa_station", kind="dropdown", options={"4": "Boreal"}))
        ruta = self.ruta / "duplicados.json"
        for original, duplicado, clave in (
            ('"version": 2', '"version": 99, "version": 2', "'version'"),
            ('"4": "Boreal"', '"4": "descartada", "4": "Boreal"', "'4'"),
            ('"4": "Boreal"', '"clave\\n": "descartada", "clave\\n": "Boreal"', r"'clave\n'"),
        ):
            with self.subTest(clave=clave):
                ruta.write_text(base.replace(original, duplicado), encoding="utf-8")
                with self.assertRaises(ConfigError) as capturado:
                    load_config(ruta)
                mensaje = str(capturado.exception)
                self.assertIn("duplicados.json", mensaje)
                self.assertIn(clave, mensaje)
                self.assertNotIn("descartada", mensaje)
                self.assertNotIn("\n", mensaje)

    def test_lote_rechaza_id_fuera_de_la_gramatica(self):
        ruta = self.escribir("campo.json", lote("qa-tag"))
        with self.assertRaisesRegex(ConfigError, "qa-tag.*identificador"):
            load_config(ruta)

    def test_lote_rechaza_atributos_sin_efecto(self):
        for kind, atributo, valor in (
            ("text", "formula", "[qa_mass]+1"),
            ("text", "minimum", 0),
            ("text", "maximum", 0),
            ("text", "precision", 0),
            ("text", "unit", "g"),
            ("number", "max_length", 0),
            ("text", "visibility_ref", "control/visibilidad"),
            ("text", "clinical_scope", "Ámbito declarado en el lugar equivocado"),
            ("text", "omit_if_equal_to", "futuro-invalido"),
            ("checkbox", "absence", {"code": 9, "rule_ref": "control/ausencia"}),
        ):
            with self.subTest(kind=kind, atributo=atributo):
                opciones = {"options": {"9": "Ausencia"}, "absence_codes": [9]} if kind == "checkbox" else {}
                ruta = self.escribir("campo.json", lote("qa_tag", kind=kind, **opciones, **{atributo: valor}))
                with self.assertRaisesRegex(ConfigError, f"qa_tag.*{atributo}"):
                    load_config(ruta)

    def test_referencias_futuras_y_restricciones_de_revision_validas(self):
        self.escribir("a.json", lote("qa_tag", omit_if_equal_to="QA_Futuro_2"))
        self.escribir("b.json", lote("qa_mass", kind="number", review_only=True,
                                     minimum=0, maximum=12, precision=2, unit="g",
                                     visibility="[QA_Futuro_2] = 'Texto'", visibility_ref="control/visibilidad"))
        self.escribir("c.json", lote("qa_note", review_only=True, max_length=None, rule_ref=None))
        campos = load_config(self.ruta)["fields"]
        self.assertEqual(campos[0]["omit_if_equal_to"], "QA_Futuro_2")
        self.assertEqual(campos[1]["visibility"], "[QA_Futuro_2] = 'Texto'")
        self.assertEqual((campos[1]["minimum"], campos[1]["precision"], campos[1]["unit"]), (0, 2, "g"))
        self.assertTrue(campos[2]["review_only"])
        self.assertNotIn("max_length", campos[2])

    def test_lote_independiente_prepara_los_tipos_y_conserva_el_texto_revisable(self):
        import fitz
        from datetime import UTC, datetime

        from src.cu04.orquestacion import ejecutar
        from src.cu04.revision import AutomaticBase, Command
        from tests.test_cu04_categoricos import MotorControlado, _candidato, _propuesta

        casos = (
            ("etiqueta", "text", {}, "Q-42", "Q-42", "Q-42"),
            ("masa", "number", {"minimum": 0, "precision": 2}, 7.25, "7.25", 7.25),
            ("fecha", "date_dmy", {}, "17/11/2025", "17/11/2025", "17/11/2025"),
            ("estacion", "dropdown", {"options": {"4": "Boreal"}}, "Boreal", "Boreal", 4),
            ("verificado", "yesno", {"options": {"0": "No", "1": "Sí"}}, "Sí", "Sí", 1),
            ("material", "checkbox", {"options": {"3": "Cuarzo"}}, "Cuarzo", "Cuarzo", [3]),
            ("nota", "text", {"review_only": True, "max_length": None, "visibility": "[futuro] = '1'"},
             "Borde mate", "Borde mate", None),
        )
        datos = {"version": 2, "dictionary_ref": "ensayo/control", "fields": [], "clinical": []}
        for campo, kind, reglas, *_ in casos:
            fragmento = lote(campo, kind=kind, **reglas)
            datos["fields"].extend(fragmento["fields"])
            datos["clinical"].extend(fragmento["clinical"])
        ruta = self.escribir("control.json", datos)
        pdf = self.ruta / "control.pdf"
        with fitz.open() as documento:
            documento.new_page().insert_text((50, 50), " | ".join(caso[4] for caso in casos))
            documento.save(pdf)

        def propuestas(entrada):
            bloque, = entrada.entrada.documentos[0].paginas[0].elementos
            por_variable = {f"clin_{caso[0]}": caso for caso in casos}
            for variable in entrada.variables:
                _, kind, _, valor, cita, _ = por_variable[variable.id]
                fecha = {"expresion": cita, "precision": "dia"} if kind == "date_dmy" else None
                yield _propuesta(variable.id, [bloque.id], [
                    _candidato("M1", valor, bloque.id, cita, fecha_hecho=fecha),
                ])

        ids = frozenset(caso[0] for caso in casos)
        motor = MotorControlado(propuestas)
        salida = ejecutar([pdf], ruta, True, motor=motor, field_ids=ids)
        self.assertIsNone(salida.primer_impedimento())
        self.assertEqual({campo.campo_id: campo.valor_preparado for campo in salida.preparacion.campos},
                         {caso[0]: caso[-1] for caso in casos})
        self.assertEqual({campo["campo_id"]: campo["evidencias"][0]["fragmento"] for campo in salida.campos},
                         {caso[0]: caso[4] for caso in casos})
        base = AutomaticBase(salida.documental, salida.clinica, salida.preparacion,
                             salida.configuracion_completa, salida.campos)
        decision = base.apply(base.initial("control"), Command("nota", 0, "accept"),
                              actor="revisor", now=datetime.now(UTC))
        revision = base.snapshot_json(decision.review)
        self.assertEqual(revision["decisions"][0]["value"]["value"], "Borde mate")
        self.assertEqual(revision["reviewedSet"]["assignments"], [])
        nota = next(campo for campo in revision["fields"] if campo["fieldId"] == "nota")
        self.assertEqual(nota["visibility"]["condition"]["state"], "no_evaluable")

        parcial = ejecutar([pdf], ruta, True, motor=motor, field_ids=frozenset({"estacion"}))
        self.assertEqual([(campo.campo_id, campo.valor_preparado) for campo in parcial.preparacion.campos],
                         [("estacion", 4)])


class ArranqueLotesTest(unittest.IsolatedAsyncioTestCase):
    async def test_configuracion_incompatible_impide_arranque(self):
        estacion, verificado = _campos_compartidos()
        estacion["fields"] += verificado["fields"]
        estacion["clinical"] += verificado["clinical"]

        def motor(*args):
            self.fail("Se invocó el transporte clínico antes de validar el catálogo")

        for hallazgo, contenido, diagnostico in (
            ("F06", json.dumps(estacion), r"qa_station.*qa_verified"),
            ("F07", json.dumps(lote("qa_verified", kind="yesno", options={"0": "Sí", "1": "No"})), "yesno"),
            ("F08", json.dumps(lote()).replace('"version": 2', '"version": 99, "version": 2'), "version"),
            ("F09", json.dumps(lote("qa-tag")), "identificador"),
        ):
            with self.subTest(hallazgo=hallazgo), TemporaryDirectory() as temporal:
                raiz = Path(temporal)
                ruta = raiz / "conflicto.json"
                ruta.write_text(contenido, encoding="utf-8")
                app = create_app(upload_lots=ruta, temp_root=raiz / "runs",
                                 settings_root=raiz / "settings", ollama_transport=motor, ollama_asistida=False)
                with self.assertRaisesRegex(ConfigError, diagnostico):
                    async with app.router.lifespan_context(app):
                        self.fail("El catálogo incompatible habilitó las cargas")
