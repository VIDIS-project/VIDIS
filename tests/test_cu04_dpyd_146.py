"""Verificación funcional del catálogo DPYD con un transporte sin red."""
import unittest

from tests import test_cu04_diagnostico_143 as http

GENOTIPOS = {f"genotipo_dpyd_{i}": variante for i, variante in
             enumerate(("2A", "13", "B3", "D949V"), 1)}
FENOTIPO = "fenotipo_dpyd"


class DpydAsistidoTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = http.Diagnostico143AsistidaTest.asyncSetUp
    nueva_sesion = http.Diagnostico143AsistidaTest.nueva_sesion
    get = http.Diagnostico143AsistidaTest.get
    execute = http.Diagnostico143AsistidaTest.execute
    command = http.Diagnostico143AsistidaTest.command
    confirm = http.Diagnostico143AsistidaTest.confirm
    assert_blocked_destinations = http.Diagnostico143AsistidaTest.assert_blocked_destinations

    async def test_resultados_literales_con_procedencia_y_piloto(self):
        seguimiento = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024."
        panel = (
            "Informe DPYD del paciente.\n2A: negativo.\n13: positivo en heterocigosis.\n"
            "Haplotipo B3: pendiente.\nD949V: no concluyente."
        )
        valores = dict(zip(GENOTIPOS, ("negativo", "positivo en heterocigosis", "pendiente", "no concluyente"),
                           strict=True))
        seleccion = (*GENOTIPOS, http.FIELD)

        def resolver(request):
            campo = request["variable"]["id"]
            fragmento, valor = ("12/05/2024", "12/05/2024") if campo == http.FIELD else (valores[campo], valores[campo])
            return [{"valor": valor, "bloques": http._aliases_por_subcadena(request, (fragmento,))}]

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                hibrido = "-" in mode
                texto = seguimiento + "\n" + panel
                url, resultado, solicitudes = await self.execute(
                    mode, seleccion, pdf_text=seguimiento if hibrido else texto,
                    note_text=panel if hibrido else texto, resolver=resolver,
                )
                self.assertCountEqual([r["variable"]["id"] for r in solicitudes], seleccion)
                for solicitud, chat in zip(solicitudes, self.doble.chats, strict=True):
                    self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                    self.assertEqual(set(solicitud), {"variable", "paginas"})
                    campo = solicitud["variable"]["id"]
                    if campo in GENOTIPOS:
                        self.assertIn(GENOTIPOS[campo], solicitud["variable"]["criterios"]["clinical_scope"])

                campos = {c["id"]: c for c in resultado["fields"]}
                for campo, valor in valores.items():
                    sugerencia, = campos[campo]["suggestions"]
                    self.assertEqual(sugerencia["displayValue"], valor)
                    self.assertTrue(sugerencia["reviewRequired"])
                    self.assertEqual(sugerencia["evidence"], [])
                    self.assertIsNone(campos[campo]["value"])
                    self.assertEqual(campos[campo]["clinicalState"], "ambiguo_o_insuficiente")
                    origen, = sugerencia["sourceBlocks"]
                    if mode == "pdf":
                        self.assertEqual(origen["documento_id"], "D1")
                    else:
                        self.assertEqual(origen, {"kind": "texto", "bloque_id": "T1"})
                if mode != "pdf":
                    self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], panel if hibrido else texto)
                if mode != "texto":
                    original = await self.client.get(url + "/documents/D1", headers=self.headers)
                    self.assertEqual(original.status_code, 200)
                elegido = "genotipo_dpyd_1"
                cambio = await self.confirm(url, elegido, campos[elegido]["suggestions"][0], 0)
                self.assertEqual(cambio["review"]["reviewedSet"]["assignments"], [])
                await self.assert_blocked_destinations(url, 1, mode)
                await self.client.delete(url, headers=self.headers)

    async def test_seleccion_parcial_fenotipo_y_panel_incompleto(self):
        for informe, esperado, alias in (
            ("Fenotipo DPYD del paciente: metabolizador intermedio.", "metabolizador intermedio", "1"),
            ("Genotipo DPYD del paciente documentado. Fenotipo DPYD: metabolizador intermedio.", None, "1"),
            ("Panel parcial del paciente: 2A negativo. La hermana tiene D949V positivo.", None, "1"),
            ("Fenotipo DPYD del paciente: metabolizador intermedio.", "metabolizador intermedio", "99"),
        ):
            with self.subTest(informe=informe, alias=alias):
                def resolver(_request):
                    return [] if esperado is None else [{"valor": esperado, "bloques": [alias]}]

                url, resultado, solicitudes = await self.execute(
                    "texto", (FENOTIPO,), pdf_text=informe, resolver=resolver,
                )
                solicitud, = solicitudes
                self.assertEqual(solicitud["variable"]["id"], FENOTIPO)
                alcance = solicitud["variable"]["criterios"]["clinical_scope"]
                self.assertIn("panel parcial", alcance)
                self.assertIn("genotipo disponible", alcance)
                campo, = resultado["fields"]
                self.assertEqual(campo["id"], FENOTIPO)
                self.assertIsNone(campo["value"])
                valores = [p["displayValue"] for p in campo["suggestions"]]
                self.assertEqual(valores, [esperado] if esperado and alias == "1" else [])
                await self.client.delete(url, headers=self.headers)

    async def test_resultado_negativo_solo_se_propone_para_su_variante(self):
        informe = "DPYD del paciente: 2A negativo. La hermana tiene D949V positivo. Panel parcial."
        primero = "genotipo_dpyd_1"

        def resolver(request):
            return [{"valor": "negativo", "bloques": ["1"]}] if request["variable"]["id"] == primero else []

        _, resultado, solicitudes = await self.execute("texto", list(GENOTIPOS), pdf_text=informe, resolver=resolver)
        self.assertCountEqual([r["variable"]["id"] for r in solicitudes], GENOTIPOS)
        for campo in resultado["fields"]:
            self.assertIsNone(campo["value"])
            valores = [p["displayValue"] for p in campo["suggestions"]]
            self.assertEqual(valores, ["negativo"] if campo["id"] == primero else [])
