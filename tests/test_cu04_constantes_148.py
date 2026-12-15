"""Límite entre las constantes del estudio y el resultado documental."""
import json
import unittest

from src.cu04.evaluador_visibilidad import EstadoEvaluacion, ValorCampo, evaluar_condicion_r, evaluar_visibilidad
from tests import test_cu04_diagnostico_143 as http

ENTRADA = "entrada_por_proyecto_de_in"
CEIC = "c_digo_ceic"
USO = "utilizado_en"
OTRO = "especifica_otro_uso"
VIA_ASISTENCIAL = "entrada_por_diagn_stico"
REFERENCIA = "FOCUS, CEIC 2022/487, entrada por vía asistencial."
SEGUIMIENTO = "Último seguimiento de la primera línea de FOLFOX el 12/05/2024."


class ConstantesEstudioTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = http.Diagnostico143AsistidaTest.asyncSetUp
    nueva_sesion = http.Diagnostico143AsistidaTest.nueva_sesion
    get = http.Diagnostico143AsistidaTest.get
    execute = http.Diagnostico143AsistidaTest.execute
    command = http.Diagnostico143AsistidaTest.command
    confirm = http.Diagnostico143AsistidaTest.confirm
    assert_blocked_destinations = http.Diagnostico143AsistidaTest.assert_blocked_destinations

    async def test_constantes_no_disponibles_y_rechazo_antes_de_inferir(self):
        presentacion = await self.get("/api/presentation?version=1.1")
        catalogo = {campo["id"]: campo for grupo in presentacion["catalog"] for campo in grupo["fields"]}
        for campo in (CEIC, USO, VIA_ASISTENCIAL):
            self.assertEqual(catalogo[campo]["status"], "no_disponible")
            self.assertFalse(catalogo[campo]["available"])
        for campo in (ENTRADA, OTRO):
            self.assertNotIn(campo, catalogo)
        self.assertFalse(set((ENTRADA, CEIC, USO, OTRO, VIA_ASISTENCIAL)) & set(presentacion["uploadFieldIds"]))

        seleccion = {"singlePatient": True, "fieldIds": [http.FIELD, VIA_ASISTENCIAL]}
        pdf = ("files", ("sintetico.pdf", http.pdf_sintetico(REFERENCIA), "application/pdf"))
        texto = ("text", (None, json.dumps(REFERENCIA)))
        for ruta, argumentos in (
            ("text", {"json": {**seleccion, "schemaVersion": "1.1", "text": REFERENCIA}}),
            ("uploads", {"data": {"selection": json.dumps(seleccion)}, "files": [pdf]}),
            ("sources", {"files": [("selection", (None, json.dumps({
                **seleccion, "schemaVersion": "1.2",
            }))), pdf, texto]}),
        ):
            with self.subTest(ruta=ruta):
                respuesta = await self.client.post(f"/api/executions/{ruta}", headers=self.headers, **argumentos)
                self.assertEqual(respuesta.status_code, 422)
                self.assertEqual(respuesta.json()["detail"]["code"], "invalid_fields")
        intento = await self.client.post("/api/executions/text", headers=self.headers, json={
            "schemaVersion": "1.1", "singlePatient": True, "fieldIds": [http.FIELD],
            "text": SEGUIMIENTO, "studyRef": "FOCUS",
        })
        self.assertEqual(intento.status_code, 422)
        self.assertEqual(intento.json()["detail"]["code"], "invalid_text")
        self.assertEqual(self.doble.chats, [])

    async def test_referencia_documental_al_estudio_no_genera_constantes_ni_citas(self):
        for modalidad, referencia in (("pdf", ""), ("texto", REFERENCIA), ("pdf-texto", REFERENCIA)):
            with self.subTest(modalidad=modalidad):
                def resolver(solicitud):
                    return [{"valor": "12/05/2024", "bloques": http._aliases_por_subcadena(solicitud, ("12/05/2024",))}]

                documento = f"{SEGUIMIENTO}\n{referencia}" if modalidad != "pdf-texto" else SEGUIMIENTO
                url, resultado, solicitudes = await self.execute(
                    modalidad, (http.FIELD,), pdf_text=documento,
                    note_text=referencia if modalidad == "pdf-texto" else documento, resolver=resolver,
                )
                try:
                    solicitud, = solicitudes
                    self.assertEqual(solicitud["variable"]["id"], http.FIELD)
                    campo, = resultado["fields"]
                    self.assertEqual(campo["id"], http.FIELD)
                    self.assertEqual(campo["evidence"], [])
                    sugerencia, = campo["suggestions"]
                    self.assertEqual(sugerencia["displayValue"], "12/05/2024")
                    cambio = await self.confirm(url, http.FIELD, sugerencia, 0)
                    self.assertEqual(cambio["review"]["reviewedSet"]["assignments"], [])
                    await self.assert_blocked_destinations(url, 1, modalidad)
                finally:
                    await self.client.delete(url, headers=self.headers)


class VisibilidadConstantesTest(unittest.TestCase):
    def test_r1_no_se_cumple_con_entrada_por_via_asistencial(self):
        ausencia = ValorCampo(ENTRADA, "yesno", 0)
        visibilidad, incorporacion = evaluar_condicion_r("R1", {ENTRADA: ausencia})
        self.assertEqual(visibilidad.expresion_original, "[entrada_por_proyecto_de_in] = '1'")
        self.assertEqual(visibilidad.estado.value, "incumplida")
        self.assertEqual(incorporacion.estado, EstadoEvaluacion.NO_EVALUABLE)

        desconocida, _ = evaluar_condicion_r("R1", {})
        self.assertEqual(desconocida.estado, EstadoEvaluacion.NO_EVALUABLE)
        otro_uso = evaluar_visibilidad("[utilizado_en(777)] = '1'", {})
        self.assertEqual(otro_uso.estado, EstadoEvaluacion.NO_EVALUABLE)
