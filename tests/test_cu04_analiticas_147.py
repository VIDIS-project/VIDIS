"""Verificación asistida del lote 106 con valores y fuentes sintéticos."""
import unittest

from tests import test_cu04_diagnostico_143 as http

HEMOGLOBINA = "recuento_hemoglobina"
LEUCOCITOS = "recuento_leucocitos"
NEUTROFILOS = "recuento_neutrofilos"
TROMBOCITOS = "recuento_trombocitos"
NEUTROPENIA = "grado_ctcae_neutropenia"
RETRASO = "retraso_en_la_dosis"
DETALLE = "especificar_retraso_en_la"


class EfectosAnaliticasAsistidaTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = http.Diagnostico143AsistidaTest.asyncSetUp
    nueva_sesion = http.Diagnostico143AsistidaTest.nueva_sesion
    get = http.Diagnostico143AsistidaTest.get
    execute = http.Diagnostico143AsistidaTest.execute
    command = http.Diagnostico143AsistidaTest.command
    confirm = http.Diagnostico143AsistidaTest.confirm
    assert_blocked_destinations = http.Diagnostico143AsistidaTest.assert_blocked_destinations

    async def test_primeras_mediciones_con_unidades_y_procedencia(self):
        seguimiento = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024."
        valores = {
            HEMOGLOBINA: "8,1 g/dL (01/02/2025)",
            LEUCOCITOS: "2,3 x 10^9/L (01/02/2025)",
            NEUTROFILOS: "700 células/µL (01/02/2025)",
            TROMBOCITOS: "85 x 10^9/L (01/02/2025)",
        }
        informe = (
            "FOLFOX primera línea, ciclo 4: primera analítica con toxicidad.\n"
            f"Hemoglobina {valores[HEMOGLOBINA]}. Leucocitos {valores[LEUCOCITOS]}.\n"
            f"Neutrófilos {valores[NEUTROFILOS]}. Trombocitos {valores[TROMBOCITOS]}.\n"
            "Control de recuperación (03/02/2025): hemoglobina 9,5 g/dL."
        )
        seleccion = (*valores, http.FIELD)
        presentacion = await self.get("/api/presentation?version=1.1")
        campos_catalogo = {c["id"]: c for grupo in presentacion["catalog"] for c in grupo["fields"]}
        self.assertIn(TROMBOCITOS, presentacion["uploadFieldIds"])
        self.assertIsNone(campos_catalogo[TROMBOCITOS]["row"])
        for campo in ("dosis_recibida_por_ciclo", "grado_ctcae_neutrofilos", "recuento_neutropenia",
                      "otros_efectos_secundarios", "grado_ctcae"):
            self.assertNotIn(campo, presentacion["uploadFieldIds"])

        def resolver(request):
            campo = request["variable"]["id"]
            valor = "12/05/2024" if campo == http.FIELD else valores[campo]
            fragmento = "700 células" if campo == NEUTROFILOS else valor
            return [{"valor": valor, "bloques": http._aliases_por_subcadena(request, (fragmento,))}]

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                hibrido = "-" in mode
                texto = seguimiento + "\n" + informe
                url, resultado, solicitudes = await self.execute(
                    mode, seleccion, pdf_text=seguimiento if hibrido else texto,
                    note_text=informe if hibrido else texto, resolver=resolver,
                )
                try:
                    self.assertCountEqual([r["variable"]["id"] for r in solicitudes], seleccion)
                    for solicitud, chat in zip(solicitudes, self.doble.chats, strict=True):
                        self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                        if solicitud["variable"]["id"] in valores:
                            criterios = solicitud["variable"]["criterios"]
                            self.assertIn("primera medición", criterios["clinical_scope"])
                            self.assertEqual(criterios["kind"], "text")
                    campos = {c["id"]: c for c in resultado["fields"]}
                    for campo, valor in valores.items():
                        sugerencia, = campos[campo]["suggestions"]
                        self.assertEqual(sugerencia["displayValue"], valor)
                        self.assertTrue(sugerencia["reviewRequired"])
                        self.assertEqual(sugerencia["evidence"], [])
                        self.assertIsNone(campos[campo]["value"])
                        origen, = sugerencia["sourceBlocks"]
                        if mode == "pdf":
                            self.assertEqual(origen["documento_id"], "D1")
                        else:
                            self.assertEqual(origen, {"kind": "texto", "bloque_id": "T1"})
                    if mode != "pdf":
                        self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], informe if hibrido else texto)
                    if mode != "texto":
                        original = await self.client.get(url + "/documents/D1", headers=self.headers)
                        self.assertEqual(original.status_code, 200)
                    cambio = await self.confirm(url, HEMOGLOBINA, campos[HEMOGLOBINA]["suggestions"][0], 0)
                    self.assertEqual(cambio["review"]["reviewedSet"]["assignments"], [])
                    await self.assert_blocked_destinations(url, 1, mode)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_analiticas_sin_orden_conservan_alternativas(self):
        texto = "Toxicidad, ciclo 4: hemoglobina 8 g/dL y 84 g/L. Orden de las muestras desconocido."

        def resolver(_request):
            return [{"valor": valor, "bloques": ["1"]} for valor in ("8 g/dL", "84 g/L")]

        _, resultado, solicitudes = await self.execute("texto", (HEMOGLOBINA,), pdf_text=texto, resolver=resolver)
        solicitud, = solicitudes
        self.assertIn("alternativas", solicitud["variable"]["criterios"]["clinical_scope"])
        campo, = resultado["fields"]
        self.assertIsNone(campo["value"])
        self.assertCountEqual([s["displayValue"] for s in campo["suggestions"]], ("8 g/dL", "84 g/L"))

    async def test_retraso_explicito_con_detalle_parcial_o_completo(self):
        for detalle in ("7 días por diarrea", "7 días", "por diarrea"):
            with self.subTest(detalle=detalle):
                def resolver(request):
                    valor = "Sí" if request["variable"]["id"] == RETRASO else detalle
                    return [{"valor": valor, "bloques": ["1"]}]

                url, resultado, solicitudes = await self.execute(
                    "texto", (RETRASO, DETALLE), pdf_text=f"FOLFOX 1.ª línea, ciclo 4: se retrasó {detalle}.",
                    resolver=resolver,
                )
                try:
                    alcance = next(r["variable"]["criterios"]["clinical_scope"] for r in solicitudes
                                    if r["variable"]["id"] == DETALLE)
                    self.assertIn("duración y motivo", alcance)
                    self.assertIn("parte que consta", alcance)
                    campos = {campo["id"]: campo for campo in resultado["fields"]}
                    sugerencia, = campos[DETALLE]["suggestions"]
                    self.assertEqual(sugerencia["displayValue"], detalle)
                    cambio = await self.confirm(url, RETRASO, campos[RETRASO]["suggestions"][0], 0)
                    dependiente = next(c for c in cambio["review"]["fields"] if c["fieldId"] == DETALLE)
                    condicion = dependiente["visibility"]["condition"]
                    self.assertEqual(condicion["expression"], "[retraso_en_la_dosis] = '1'")
                    self.assertEqual(condicion["state"], "no_evaluable")
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_grados_provisionales_y_ausencia_reservada(self):
        for texto, respuesta, esperado in (
            ("Primera línea, ciclo 4: neutropenia CTCAE grado 2.", "2", ["2"]),
            ("Primera línea, ciclo 4: se descartó neutropenia grado 2.", None, []),
            ("Ciclos 4 y 5: neutropenia grado 2 en ambos sin ciclo preferente.", None, []),
            ("Revisión clínica: grado no disponible en ciclo 4.", "No disponible", []),
            ("Página parcial del ciclo 4, grado desconocido.", "555", []),
        ):
            with self.subTest(texto=texto):
                def resolver(_request):
                    return [] if respuesta is None else [{"valor": respuesta, "bloques": ["1"]}]

                url, resultado, solicitudes = await self.execute(
                    "texto", (NEUTROPENIA,), pdf_text=texto, resolver=resolver,
                )
                try:
                    solicitud, = solicitudes
                    criterios = solicitud["variable"]["criterios"]
                    self.assertEqual(criterios["options"], ["1", "2", "3", "4", "5"])
                    self.assertIn("provisional", criterios["clinical_scope"])
                    campo, = resultado["fields"]
                    self.assertIsNone(campo["value"])
                    self.assertEqual([s["displayValue"] for s in campo["suggestions"]], esperado)
                    rechazo = await self.client.post(url + "/review/commands", headers=self.headers, json={
                        "fieldId": NEUTROPENIA, "expectedVersion": 0, "kind": "correct",
                        "value": {"kind": "code", "value": "555"},
                    })
                    self.assertEqual(rechazo.status_code, 422)
                    self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], texto)
                finally:
                    await self.client.delete(url, headers=self.headers)
