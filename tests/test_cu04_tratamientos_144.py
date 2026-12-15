"""Recorrido asistido de tratamientos con documentos y respuestas sintéticos."""
import csv
import io
import unittest

from src.cu04.definiciones_asistidas import INSTRUCCIONES_V2
from tests import test_cu04_diagnostico_143 as http

DOSIS = ("dosis", "dosis2", "dosis3")
TOTAL = "lineas_de_quimioterapia_re"
FIN = "quimioterapia_completada"
MOTIVO = "motivo_fin_quimioterapia"
SEGUIMIENTO = "fecha_ultimo_seguimiento_l_2"
SEGUIMIENTOS = (http.FIELD, SEGUIMIENTO, "fecha_ultimo_seguimiento_l_3")
SEGUIMIENTO_SIN_COLUMNA = "fecha_seguimiento_tumoral_sin_columna"


class TratamientoAsistidoTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = http.Diagnostico143AsistidaTest.asyncSetUp
    nueva_sesion = http.Diagnostico143AsistidaTest.nueva_sesion
    get = http.Diagnostico143AsistidaTest.get
    execute = http.Diagnostico143AsistidaTest.execute
    command = http.Diagnostico143AsistidaTest.command
    confirm = http.Diagnostico143AsistidaTest.confirm
    assert_blocked_destinations = http.Diagnostico143AsistidaTest.assert_blocked_destinations

    async def test_definiciones_experimentales_en_el_intercambio_v2(self):
        tratamiento = "tipo_de_tratamiento1"
        fecha = "21/06/2025"
        informe = (
            "FOLFOX administrado para el tumor de colon. Alta oncológica del "
            "proceso tumoral el 21/06/2025, atribuida a la primera línea."
        )
        valores = {tratamiento: "Quimioterapia", http.FIELD: fecha}

        def resolver(request):
            campo = request["variable"]["id"]
            return [{"valor": valores[campo], "bloques": ["1"]}] if campo in valores else []

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                url, resultado, solicitudes = await self.execute(
                    mode, (tratamiento, http.FIELD, "tipo_tumor1"), pdf_text=informe, resolver=resolver,
                )
                try:
                    self.assertCountEqual([r["variable"]["id"] for r in solicitudes],
                                          (tratamiento, http.FIELD, "tipo_tumor1"))
                    criterios = {r["variable"]["id"]: r["variable"]["criterios"] for r in solicitudes}
                    self.assertIn("fluoropirimidinas", criterios[tratamiento]["clinical_scope"])
                    self.assertIn("proceso tumoral", criterios[http.FIELD]["clinical_scope"])
                    self.assertIn("biopsia diagnóstica no acredita cirugía terapéutica", criterios[tratamiento]["evidence"])
                    self.assertIn("sin repetir su etiqueta", criterios[tratamiento]["clinical_scope"])
                    self.assertIn("administración aislada", criterios[http.FIELD]["evidence"])
                    self.assertIn("candidata por separado", criterios[http.FIELD]["clinical_scope"])
                    for chat in self.doble.chats:
                        self.assertEqual(chat["messages"][0]["content"], INSTRUCCIONES_V2)
                        items = chat["format"]["properties"]["propuestas"]["items"]
                        self.assertEqual(set(items["required"]), {"valor", "bloques"})
                    campos = {c["id"]: c for c in resultado["fields"]}
                    for campo, valor in valores.items():
                        sugerencia, = campos[campo]["suggestions"]
                        self.assertEqual(sugerencia["displayValue"], valor)
                        self.assertTrue(sugerencia["reviewRequired"])
                        self.assertTrue(sugerencia["sourceBlocks"])
                        self.assertIsNone(campos[campo]["value"])
                    if "-" in mode:
                        self.assertEqual(campos[http.FIELD]["visibility"], "Sin condición de visibilidad definida")
                    else:
                        self.assertIsNone(campos[http.FIELD].get("visibility"))
                    if mode != "texto":
                        self.assertEqual((await self.client.get(url + "/documents/D1",
                                                                 headers=self.headers)).status_code, 200)
                    if mode != "pdf":
                        self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], informe)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_planes_y_seguimiento_sin_columna_quedan_pendientes(self):
        for campo, informe, criterio in (
            ("tipo_de_tratamiento1",
             "FOLFOX previsto para el tumor de colon. No se administró por toxicidad previa.",
             "motivo documentado de no administración"),
            (http.FIELD,
             "FOLFOX administrado para el tumor de colon. Exitus fechado el 22/06/2025. "
             "No consta a qué columna corresponde el seguimiento.",
             "Si no se distingue la columna"),
        ):
            with self.subTest(campo=campo):
                url, resultado, solicitudes = await self.execute(
                    "texto", (campo,), pdf_text=informe, resolver=lambda _: [],
                )
                try:
                    solicitud, = solicitudes
                    self.assertEqual(solicitud["variable"]["id"], campo)
                    self.assertIn(criterio, solicitud["variable"]["criterios"]["clinical_scope"])
                    fila, = resultado["fields"]
                    self.assertEqual(fila["suggestions"], [])
                    self.assertIsNone(fila["value"])
                    self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], informe)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_fechas_sin_columna_revisables_y_csv_local(self):
        catalogo = await self.get("/api/presentation?version=1.1")
        campos_catalogo = [campo for grupo in catalogo["catalog"] for campo in grupo["fields"]]
        self.assertIn(SEGUIMIENTO_SIN_COLUMNA, catalogo["uploadFieldIds"])
        self.assertNotIn(SEGUIMIENTO_SIN_COLUMNA, catalogo["fieldIds"])
        auxiliar, = (campo for campo in campos_catalogo if campo["id"] == SEGUIMIENTO_SIN_COLUMNA)
        self.assertIsNone(auxiliar["row"])
        self.assertEqual(auxiliar["status"], "experimental")
        self.assertEqual(sum(campo["row"] is not None for campo in campos_catalogo), 75)

        fechas = ("21/06/2025", "22/06/2025")
        informe = (
            "FOLFOX administrado para el tumor de colon.\n"
            "Ultima consulta oncologica: fecha discrepante entre dos notas.\n"
            "Una nota indica 21/06/2025 y otra 22/06/2025.\n"
            "No se identifica la linea a la que corresponde la consulta."
        )

        def resolver(request):
            if request["variable"]["id"] != SEGUIMIENTO_SIN_COLUMNA:
                return []
            return [{"valor": fecha, "bloques": http._aliases_por_subcadena(request, (fecha,))}
                    for fecha in fechas]

        for modo in ("pdf", "texto"):
            with self.subTest(modo=modo):
                seleccion = (*SEGUIMIENTOS, SEGUIMIENTO_SIN_COLUMNA)
                url, resultado, solicitudes = await self.execute(modo, seleccion, pdf_text=informe, resolver=resolver)
                self.assertCountEqual([solicitud["variable"]["id"] for solicitud in solicitudes], seleccion)
                for chat in self.doble.chats:
                    intercambio = chat["format"]
                    self.assertEqual(set(intercambio["properties"]), {"propuestas"})
                    self.assertEqual(set(intercambio["properties"]["propuestas"]["items"]["required"]),
                                     {"valor", "bloques"})
                campos = {campo["id"]: campo for campo in resultado["fields"]}
                for campo in campos.values():
                    self.assertIsNone(campo["value"])
                for id_campo in SEGUIMIENTOS:
                    self.assertEqual(campos[id_campo]["suggestions"], [])

                campo = campos[SEGUIMIENTO_SIN_COLUMNA]
                self.assertIsNone(campo["row"])
                self.assertEqual(campo["editor"]["kind"], "date_dmy")
                self.assertEqual(campo["preparationState"], "pendiente")
                self.assertEqual([pista["value"] for pista in campo["suggestions"]], list(fechas))
                for pista in campo["suggestions"]:
                    self.assertTrue(pista["reviewRequired"])
                    self.assertEqual(pista["evidence"], [])
                    origen, = pista["sourceBlocks"]
                    if modo == "pdf":
                        self.assertEqual((origen["documento_id"], origen["pagina"]), ("D1", 1))
                        self.assertIn(pista["value"], origen["fragmento"])
                    else:
                        self.assertEqual(origen, {"kind": "texto", "bloque_id": "T1"})
                if modo == "pdf":
                    original = await self.client.get(url + "/documents/D1", headers=self.headers)
                    self.assertEqual(original.status_code, 200)
                else:
                    self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], informe)

                await self.command(url, http.FIELD, 0, kind="leave_empty")
                previo = await self.client.post(url + "/research-csv/preview", headers=self.headers,
                                               json={"expectedVersion": 1})
                self.assertEqual(previo.status_code, 200, previo.text)
                filas = {fila["variable"]: fila for fila in csv.DictReader(io.StringIO(previo.json()["csv"]))}
                self.assertEqual(filas[SEGUIMIENTO_SIN_COLUMNA]["valor"], "")
                self.assertEqual(filas[SEGUIMIENTO_SIN_COLUMNA]["estado_revision"], "pending")

                pista = campo["suggestions"][1]
                cambio = await self.confirm(url, SEGUIMIENTO_SIN_COLUMNA, pista, 1)
                self.assertEqual(cambio["review"]["reviewedSet"]["assignments"], [])
                decision, = (item for item in cambio["review"]["decisions"]
                             if item["fieldId"] == SEGUIMIENTO_SIN_COLUMNA)
                self.assertEqual(decision["suggestionOrigins"],
                                 [{"resultId": pista["resultId"], "mentionId": pista["mentionId"]}])
                preview = await self.client.post(url + "/research-csv/preview", headers=self.headers,
                                                 json={"expectedVersion": 2})
                self.assertEqual(preview.status_code, 200, preview.text)
                descarga = await self.client.post(url + "/research-csv/download", headers=self.headers,
                                                  json={"previewId": preview.json()["previewId"]})
                self.assertEqual(descarga.status_code, 200, descarga.text)
                self.assertEqual(descarga.text, preview.json()["csv"])
                filas = {fila["variable"]: fila for fila in csv.DictReader(io.StringIO(descarga.text))}
                self.assertEqual(filas[SEGUIMIENTO_SIN_COLUMNA], {
                    "variable": SEGUIMIENTO_SIN_COLUMNA,
                    "valor": fechas[1], "codigo": "", "estado_revision": "accepted",
                    "estado_clinico": "ambiguo_o_insuficiente", "alcance": "solo_revision",
                })
                self.assertTrue(all(filas[id_campo]["valor"] == "" for id_campo in SEGUIMIENTOS))
                self.assertNotIn(fechas[0], descarga.text)
                self.assertNotIn("FOLFOX", descarga.text)
                await self.assert_blocked_destinations(url, 2, modo)
                await self.client.delete(url, headers=self.headers)

    async def test_auxiliar_independiente_excluye_fechas_no_elegibles(self):
        for nota, propuestas in (
            ("Firma administrativa el 29/06/2025. Sin visita documentada.", []),
            ("Consulta oncologica en junio de 2025, sin dia documentado.", ["06/2025"]),
            ("Ultima consulta oncologica el 21/06/2025, corresponde a la segunda linea.", []),
        ):
            with self.subTest(nota=nota):
                informe = "FOLFOX administrado para el tumor de colon. " + nota
                url, resultado, solicitudes = await self.execute(
                    "texto", (SEGUIMIENTO_SIN_COLUMNA,), pdf_text=informe,
                    resolver=lambda _: [{"valor": valor, "bloques": ["1"]} for valor in propuestas],
                )
                solicitud, = solicitudes
                self.assertEqual(solicitud["variable"]["id"], SEGUIMIENTO_SIN_COLUMNA)
                criterios = solicitud["variable"]["criterios"]
                self.assertEqual(criterios["kind"], "date_dmy")
                self.assertIn("fechas administrativas", criterios["clinical_scope"])
                self.assertIn("No completes fechas parciales", criterios["clinical_scope"])
                self.assertIn("columna inequívoca", criterios["clinical_scope"])
                campo, = resultado["fields"]
                self.assertEqual(campo["id"], SEGUIMIENTO_SIN_COLUMNA)
                self.assertIsNone(campo["value"])
                self.assertEqual(campo["suggestions"], [])
                self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], informe)
                await self.client.delete(url, headers=self.headers)

    async def test_dosis_por_linea_en_seleccion_mixta(self):
        textos = {
            http.FIELD: "Último seguimiento de la primera línea de FOLFOX el 12/05/2024.",
            "dosis": "Primera línea de colon administrada: 5-FU 300 mg/m² + oxaliplatino 80 mg/m².",
            "dosis2": "Segunda línea de colon administrada: 5-FU 250 mg/m².",
            "dosis3": "Tercera línea de colon administrada: capecitabina 800 mg.",
        }
        valores = dict(zip(textos, ("12/05/2024", "5-FU 300 mg/m² + oxaliplatino 80 mg/m²",
                                    "5-FU 250 mg/m²", "capecitabina 800 mg"), strict=True))

        def resolver(request):
            campo = request["variable"]["id"]
            valor = valores[campo]
            return [{"valor": valor, "bloques": http._aliases_por_subcadena(request, (valor,))}]

        for mode in ("pdf", "texto", "pdf-texto", "texto-pdf"):
            with self.subTest(mode=mode):
                hibrido = "-" in mode
                documento = "\n".join(textos.values())
                nota = "\n".join(textos[campo] for campo in DOSIS)
                url, resultado, solicitudes = await self.execute(
                    mode, list(textos), pdf_text=textos[http.FIELD] if hibrido else documento,
                    note_text=nota if hibrido else documento, resolver=resolver,
                )
                try:
                    self.assertCountEqual([r["variable"]["id"] for r in solicitudes], textos.keys())
                    for chat in self.doble.chats:
                        self.assertEqual(set(chat["format"]["properties"]), {"propuestas"})
                    for campo in resultado["fields"]:
                        sugerencia, = campo["suggestions"]
                        self.assertEqual(sugerencia["displayValue"], valores[campo["id"]])
                        self.assertTrue(sugerencia["reviewRequired"])
                        self.assertIsNone(campo["value"])
                        origen, = sugerencia["sourceBlocks"]
                        if mode == "texto" or hibrido and campo["id"] in DOSIS:
                            self.assertEqual(origen, {"kind": "texto", "bloque_id": "T1"})
                        else:
                            self.assertEqual(origen.get("documento_id", origen.get("documentId")), "D1")
                    if mode != "texto":
                        original = await self.client.get(url + "/documents/D1", headers=self.headers)
                        self.assertEqual(original.status_code, 200)
                    if mode != "pdf":
                        self.assertEqual((await self.get(url + "/text-blocks/T1"))["text"], nota if hibrido else documento)
                    dosis = next(campo for campo in resultado["fields"] if campo["id"] == "dosis")
                    cambio = await self.confirm(url, "dosis", dosis["suggestions"][0], 0)
                    self.assertEqual(cambio["review"]["reviewedSet"]["assignments"], [])
                    for campo in cambio["review"]["fields"]:
                        if campo["fieldId"] in DOSIS:
                            self.assertEqual(campo["visibility"]["condition"]["state"], "no_evaluable")
                    await self.assert_blocked_destinations(url, 1, mode)
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_curso_activo_y_completo_sin_motivo_de_fin_inventado(self):
        for informe, esperado in (
            ("FOLFOX para colon en curso. Recibió 4 de 8 ciclos. Presentó náuseas.", "No"),
            ("FOLFOX para colon completado: recibió los 8 ciclos previstos.", "Sí"),
        ):
            with self.subTest(esperado=esperado):
                def resolver(request):
                    return [{"valor": esperado, "bloques": ["1"]}] if request["variable"]["id"] == FIN else []

                url, resultado, solicitudes = await self.execute(
                    "texto", (FIN, MOTIVO), pdf_text=informe, resolver=resolver,
                )
                try:
                    alcance = next(r["variable"]["criterios"]["clinical_scope"]
                                    for r in solicitudes if r["variable"]["id"] == FIN)
                    self.assertIn("todos los ciclos", alcance)
                    self.assertIn("en curso", alcance)
                    campos = {c["id"]: c for c in resultado["fields"]}
                    self.assertEqual(campos[MOTIVO]["suggestions"], [])
                    sugerencia, = campos[FIN]["suggestions"]
                    self.assertEqual(sugerencia["displayValue"], esperado)
                    cambio = await self.confirm(url, FIN, sugerencia, 0)
                    motivo = next(c for c in cambio["review"]["fields"] if c["fieldId"] == MOTIVO)
                    self.assertEqual(motivo["visibility"]["condition"]["state"],
                                     "cumplida" if esperado == "No" else "incumplida")
                    self.assertEqual(motivo["validation"], "sin_valor")
                finally:
                    await self.client.delete(url, headers=self.headers)

    async def test_definiciones_para_exitus_y_cambio_de_dosis(self):
        informe = (
            "Segunda línea de colon con capecitabina administrada, reducida a 600 mg. "
            "Exitus por cáncer de colon el 23/05/2025, durante el seguimiento de la segunda línea. "
            "Consulta de oftalmología el 17/05/2025."
        )

        def resolver(request):
            return ([{"valor": "23/05/2025", "bloques": ["1"]}]
                    if request["variable"]["id"] == SEGUIMIENTO else [])

        _, resultado, solicitudes = await self.execute("texto", (TOTAL, SEGUIMIENTO), pdf_text=informe,
                                                        resolver=resolver)
        alcances = {r["variable"]["id"]: r["variable"]["criterios"]["clinical_scope"] for r in solicitudes}
        self.assertIn("cambio de dosis aislado", alcances[TOTAL])
        self.assertIn("cambio de tratamiento farmacológico", alcances[TOTAL])
        self.assertIn("proceso tumoral", alcances[SEGUIMIENTO])
        self.assertIn("exitus", alcances[SEGUIMIENTO])
        campos = {c["id"]: c for c in resultado["fields"]}
        self.assertEqual(campos[TOTAL]["suggestions"], [])
        sugerencia, = campos[SEGUIMIENTO]["suggestions"]
        self.assertEqual(sugerencia["displayValue"], "23/05/2025")
        self.assertIsNone(campos[SEGUIMIENTO]["value"])
