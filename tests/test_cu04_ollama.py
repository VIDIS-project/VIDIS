"""Regresiones #67 sobre HTTP y transporte Ollama sin red."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from src.cu04.adaptador_llm import AdaptadorLLM, ConfiguracionLLM, SolicitudInferencia
from src.cu04.ollama import ClienteOllama, ErrorOllama
from src.cu04.orquestacion import ejecutar
from src.cu04.web import create_app

HOST = "http://127.0.0.1:8000"


class OllamaDoble:
    def __init__(self):
        self.modelos = ["clinico:4b", "clinico:8b"]
        self.chats = []
        self.detalles = {"capabilities": ["completion"]}
        self.respuesta = None
        self.disponible = True
        self.estado_cloud = {"cloud": {"disabled": True, "source": "env"}}
        self.peticiones = []

    def __call__(self, path, payload, timeout):
        self.peticiones.append((path, payload, timeout))
        if not self.disponible:
            raise ErrorOllama("ollama_unavailable")
        if path == "/api/tags":
            return {"models": [{"name": modelo} for modelo in self.modelos]}
        if path == "/api/show":
            return self.detalles
        if path == "/api/status":
            if isinstance(self.estado_cloud, ErrorOllama):
                raise self.estado_cloud
            return self.estado_cloud
        self.chats.append(payload)
        if self.respuesta is not None:
            return self.respuesta(payload)
        datos = json.loads(payload["messages"][1]["content"])
        contenido = {"propuestas": []} if "paginas" in datos else {
            "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
            "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
        }
        return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}


class WebOllamaTest(unittest.IsolatedAsyncioTestCase):
    async def test_preferencia_efectiva_modelo_ausente_y_reglas_explicitas(self):
        doble = OllamaDoble()
        with tempfile.TemporaryDirectory() as carpeta:
            root = Path(carpeta)
            app = create_app(temp_root=root / "runs", settings_root=root / "prefs", ollama_transport=doble)
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url=HOST,
            ) as client:
                session = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
                headers = {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}
                config = (await client.get("/api/settings/preferences", headers=headers)).json()
                models = await client.get("/api/settings/ollama", headers=headers)
                self.assertEqual(models.json()["models"], doble.modelos)
                solicitud = {"exampleId": "seguimiento", "singlePatient": True, "fieldIds": ["tipo_tumor1"]}
                for modelo in doble.modelos:
                    config["inference"].update(mode="local", localModel=modelo)
                    self.assertEqual((await client.put("/api/settings/preferences", headers=headers, json=config)).status_code, 204)
                    run = await client.post("/api/executions", headers=headers, json=solicitud)
                    self.assertEqual(run.status_code, 202, run.text)
                    url = run.headers["location"]
                    for _ in range(100):
                        estado = (await client.get(url, headers=headers)).json()
                        if estado["state"] not in ("recibida", "en_curso"):
                            break
                        await asyncio.sleep(.01)
                    self.assertEqual(estado["state"], "completada_con_incidencias", estado)
                    self.assertEqual(doble.chats[-1]["model"], modelo)
                    esquema = doble.chats[-1]["format"]["properties"]["propuestas"]
                    self.assertEqual(esquema["items"]["properties"]["bloques"]["items"]["enum"], ["1", "2", "3"])
                    self.assertEqual(esquema["maxItems"], 1)
                    resultado = (await client.get(url + "/result", headers=headers)).json()
                    campo, = resultado["fields"]
                    self.assertEqual(campo["clinicalState"], "ambiguo_o_insuficiente")
                    self.assertIsNone(campo["value"])
                    self.assertEqual(campo["suggestions"], [])
                    self.assertEqual([i["code"] for i in resultado["issues"]], ["cobertura_no_acreditada_asistida"])
                    self.assertFalse(doble.chats[-1]["stream"])
                    self.assertFalse(doble.chats[-1]["truncate"])
                    self.assertFalse(doble.chats[-1]["shift"])
                    self.assertEqual(doble.chats[-1]["keep_alive"], 300)
                    self.assertEqual(doble.chats[-1]["options"]["num_ctx"], 8192)
                    self.assertEqual(doble.chats[-1]["options"]["num_predict"], 2048)
                    self.assertEqual(doble.peticiones[-1][2], 120)
                    self.assertNotIn("pdf", json.dumps(doble.chats[-1]))
                    self.assertNotIn(str(root), json.dumps(doble.chats[-1]))
                    self.assertEqual((await client.delete(url, headers=headers)).status_code, 204)

                doble.estado_cloud = {"cloud": {"disabled": False}}
                chats_previos = len(doble.chats)
                bloqueada = await client.post("/api/executions", headers=headers, json=solicitud)
                self.assertEqual(bloqueada.status_code, 503)
                self.assertEqual(bloqueada.json()["detail"]["code"], "ollama_cloud_enabled")
                catalogo = await client.get("/api/settings/ollama", headers=headers)
                self.assertEqual(catalogo.json()["status"], "cloud_blocked")
                self.assertEqual(len(doble.chats), chats_previos)
                self.assertFalse(list((root / "runs").glob("run-*")))
                doble.estado_cloud = {"cloud": {"disabled": True}}

                doble.detalles = {"capabilities": ["embedding"]}
                no_soporta = await client.post("/api/executions", headers=headers, json=solicitud)
                self.assertEqual(no_soporta.json()["detail"]["code"], "ollama_unsupported")
                catalogo = await client.get("/api/settings/ollama", headers=headers)
                self.assertEqual(catalogo.json()["status"], "unsupported")
                doble.modelos = []
                llamadas = len(doble.chats)
                run = await client.post("/api/executions", headers=headers, json=solicitud)
                self.assertEqual(run.json()["detail"]["code"], "ollama_model_missing")
                doble.disponible = False
                sin_daemon = await client.post("/api/executions", headers=headers, json=solicitud)
                self.assertEqual(sin_daemon.status_code, 503)
                estado_ollama = await client.get("/api/settings/ollama", headers=headers)
                self.assertEqual(estado_ollama.json()["status"], "unavailable")
                config["inference"]["mode"] = "rules"
                self.assertEqual((await client.put("/api/settings/preferences", headers=headers, json=config)).status_code, 204)
                run = await client.post("/api/executions", headers=headers, json=solicitud)
                self.assertEqual(run.status_code, 202)
                url = run.headers["location"]
                for _ in range(100):
                    estado = (await client.get(url, headers=headers)).json()
                    if estado["state"] not in ("recibida", "en_curso"):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(estado["state"], "completada")
                self.assertEqual(len(doble.chats), llamadas)


    async def test_revisa_valores_sin_cita_verificada_con_el_bloque_original(self):
        doble = OllamaDoble()
        doble.detalles["capabilities"] = ["completion", "thinking"]

        def responder(payload):
            datos = json.loads(payload["messages"][1]["content"])
            [pagina] = datos["paginas"]
            bloques = pagina["bloques"]
            self.texto_original = bloques[-1][1]
            self.assertEqual(len(bloques), 55)
            self.assertEqual([b[0] for b in bloques[-2:]], ["54", "55"])
            propiedades = payload["format"]["properties"]["propuestas"]["items"]["properties"]
            self.assertEqual(set(propiedades), {"valor", "bloques"})
            self.assertNotIn("maxItems", payload["format"]["properties"]["propuestas"])
            self.assertEqual(propiedades["valor"]["enum"], ["Cirugía", "Quimioterapia", "Radioterapia", "Inmunoterapia"])
            instrucciones = payload["messages"][0]["content"]
            self.assertIn("Evalúa la evidencia en dos pasos", instrucciones)
            self.assertIn("biopsia diagnóstica", datos["variable"]["criterios"]["evidence"])
            self.assertIs(payload["think"], False)
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps({
                "bloques_evaluados": [b[0] for b in bloques],
                "propuestas": [
                    {"valor": "Quimioterapia", "bloques": ["54", "55"], "cita": "PARAFRASIS_NO_DOCUMENTAL"},
                    {"valor": "Cirugía", "bloques": ["55"]},
                    {"valor": "OPCION_INVALIDA", "bloques": ["55"]},
                    {"valor": "Radioterapia", "bloques": ["NO_ENVIADO"]},
                ],
            })}}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            root = Path(carpeta)
            app = create_app(temp_root=root / "runs", settings_root=root / "prefs", ollama_transport=doble)
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url=HOST,
            ) as client:
                session = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
                headers = {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}
                config = (await client.get("/api/settings/preferences", headers=headers)).json()
                config["inference"].update(mode="local", localModel=doble.modelos[0])
                self.assertEqual((await client.put("/api/settings/preferences", headers=headers, json=config)).status_code, 204)
                campo = "tipo_de_tratamiento1"
                import fitz

                with fitz.open() as documento:
                    pagina = documento.new_page(height=1600)
                    for indice in range(53):
                        pagina.insert_text((50, 30 + indice * 27), f"Nota sintética {indice + 1}.")
                    pagina.insert_text((50, 1461), "Tratamiento administrado:")
                    pagina.insert_text((50, 1488), "Quimioterapia.")
                    pdf = documento.tobytes()
                run = await client.post("/api/executions/uploads", headers=headers, data={
                    "selection": json.dumps({"singlePatient": True, "fieldIds": [campo]}),
                }, files={"files": ("sintetico.pdf", pdf, "application/pdf")})
                self.assertEqual(run.status_code, 202)
                url = run.headers["location"]
                for _ in range(100):
                    estado = (await client.get(url, headers=headers)).json()
                    if estado["state"] not in ("recibida", "en_curso"):
                        break
                    await asyncio.sleep(.01)
                self.assertEqual(estado["state"], "completada_con_incidencias")
                response = await client.get(url + "/result", headers=headers)
                automatico = response.json()
                for marcador in ("PARAFRASIS_NO_DOCUMENTAL", "OTRA_PARAFRASIS", "OPCION_INVALIDA", "NO_ENVIADO"):
                    self.assertNotIn(marcador, response.text)
                field, = automatico["fields"]
                self.assertIsNone(field["value"])
                self.assertEqual(field["clinicalState"], "ambiguo_o_insuficiente")
                self.assertEqual(field["evidence"], [])
                pistas = {s["mentionId"]: s for s in field["suggestions"]}
                self.assertEqual(set(pistas), {"M1", "M2"})
                self.assertTrue(all(s["reviewRequired"] and not s["evidence"] for s in pistas.values()))
                self.assertEqual(pistas["M1"]["sourceBlocks"][-1]["fragmento"], self.texto_original)
                for bloque in pistas["M1"]["sourceBlocks"]:
                    x0, y0, x1, y1 = bloque["digitalBox"]
                    self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)
                self.assertEqual(pistas["M2"]["sourceBlocks"], pistas["M1"]["sourceBlocks"][-1:])
                [clinica] = field["clinicalResults"]
                self.assertEqual(clinica["coverage"]["documentIds"], [])
                self.assertEqual(clinica["coverage"]["outcome"], "interrumpida")
                self.assertEqual(clinica["mentions"], [])
                revision = (await client.get(url + "/review", headers=headers)).json()
                self.assertEqual(revision["reviewedSet"]["assignments"], [])
                origen = {key: pistas["M1"][key] for key in ("resultId", "mentionId")}
                comando = {"fieldId": campo, "kind": "confirm_suggestion", "expectedVersion": 0,
                           "suggestionOrigin": origen}
                confirmada = await client.post(url + "/review/commands", json=comando, headers=headers)
                self.assertEqual(confirmada.status_code, 200, confirmada.text)
                decision, = confirmada.json()["review"]["decisions"]
                self.assertEqual(decision["suggestionOrigins"], [origen])
                self.assertEqual(decision["value"]["options"]["2"], "si")
                self.assertTrue(all(v == "sin_determinar" for k, v in decision["value"]["options"].items() if k != "2"))
                self.assertEqual((await client.get(url + "/result", headers=headers)).json(), automatico)
                corregida = await client.post(url + "/review/commands", headers=headers, json={
                    "fieldId": campo, "kind": "correct", "expectedVersion": 1, "value": decision["value"],
                })
                self.assertEqual(corregida.status_code, 200, corregida.text)
                rechazada = await client.post(url + "/review/commands", headers=headers, json={
                    "fieldId": campo, "kind": "reject", "expectedVersion": 2,
                })
                self.assertEqual(rechazada.status_code, 200, rechazada.text)
                self.assertEqual(rechazada.json()["review"]["reviewedSet"]["assignments"], [])

    def test_contrato_asistido_rechaza_exceso_y_referencias_invalidas(self):
        from src.cu04.inferencia_asistida import leer

        refs = {str(i): {"documento_id": "D1", "pagina": 1, "elemento_id": f"B{i}"} for i in range(1, 4)}
        valido = {"valor": "Cirugía", "bloques": ["1"]}
        with self.assertRaises(ValueError):
            leer({"propuestas": [valido, valido]}, "tumor", "interrumpida", refs, ["Cirugía"], "string",
                 max_propuestas=1)
        for bloques in ([], ["99"], ["1", "1"], ["1", "2", "3"], ["1", 2]):
            with self.subTest(bloques=bloques):
                propuesta, _ = leer({"propuestas": [{**valido, "bloques": bloques}, valido]},
                                    "tratamiento", "interrumpida", refs, ["Cirugía"], "string")
                [pista] = propuesta._pistas_revision
                self.assertEqual(pista.id, "M2")
                self.assertIn("sugerencia_bloque_no_resuelto", propuesta._diagnosticos)

    async def test_integridad_por_variable_llega_a_revision_con_diagnostico_seguro(self):
        doble = OllamaDoble()
        marcadores = ("REGION_PRIVADA", "CITA_PRIVADA", "RELACION_PRIVADA")
        campos = ["tipo_tumor1", "tipo_de_tratamiento1", "fecha_ultimo_seguimiento_l"]

        def responder(payload):
            datos = json.loads(payload["messages"][1]["content"])
            variable = datos["variable"]["id"]
            indice = campos.index(variable)
            bloques = datos["bloques"]
            bloque = bloques[indice]
            propuesta = {
                "variable_id": variable, "desenlace_busqueda": "terminada",
                "bloques_evaluados": [b["referencia"] for b in bloques],
                "menciones": [{
                    "id": "M1", "rol": "candidato", "sujeto": "paciente", "polaridad": "afirmada",
                    "valor": ["Sólido", "Quimioterapia", "12/05/2024"][indice],
                    "evidencias": [{
                        "referencia": bloque["referencia"], "fragmento": bloque["texto"], "aporta": ["mencion"],
                    }],
                }],
            }
            if indice == 1:
                propuesta["bloques_evaluados"].append(marcadores[0])
                mencion, = propuesta["menciones"]
                mencion["evidencias"][0]["aporta"] = ["contexto"]
                propuesta["menciones"].append({
                    **mencion, "id": "M2", "evidencias": [{
                        "referencia": bloque["referencia"], "fragmento": marcadores[1], "aporta": ["mencion"],
                    }],
                })
                propuesta["relaciones"] = [{
                    "tipo": "contradiccion", "primera_id": "M1", "segunda_id": marcadores[2],
                }]
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(propuesta)}}

        doble.respuesta = responder
        with tempfile.TemporaryDirectory() as carpeta:
            root = Path(carpeta)
            app = create_app(temp_root=root / "runs", settings_root=root / "prefs", ollama_transport=doble, ollama_asistida=False)
            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url=HOST,
            ) as client:
                session = await client.post("/api/session", headers={"Origin": HOST, "X-CU04-Session": "new"})
                headers = {"Origin": HOST, "Authorization": "Bearer " + session.json()["token"]}
                config = (await client.get("/api/settings/preferences", headers=headers)).json()
                config["inference"].update(mode="local", localModel=doble.modelos[0])
                self.assertEqual((await client.put("/api/settings/preferences", headers=headers, json=config)).status_code, 204)
                with self.assertLogs("cu04.diagnosticos", level="INFO") as logs:
                    run = await client.post("/api/executions", headers=headers, json={
                        "exampleId": "seguimiento", "singlePatient": True, "fieldIds": campos,
                    })
                    self.assertEqual(run.status_code, 202)
                    url = run.headers["location"]
                    for _ in range(100):
                        estado = (await client.get(url, headers=headers)).json()
                        if estado["state"] not in ("recibida", "en_curso"):
                            break
                        await asyncio.sleep(.01)
                self.assertEqual(estado["state"], "completada_con_incidencias")
                result = (await client.get(url + "/result", headers=headers)).json()
                review = (await client.get(url + "/review", headers=headers)).json()
                self.assertEqual([f["value"] for f in result["fields"]], [1, None, "12/05/2024"])
                self.assertEqual([f["preparationState"] for f in result["fields"]], ["validado", "pendiente", "validado"])
                self.assertEqual([f["validation"] for f in review["fields"]], ["validado", "sin_valor", "validado"])
                self.assertEqual([i["stage"] for i in result["issues"]], ["clinica"] * 4)
                codigos = {"cobertura_referencia_no_enviada", "evidencia_mencion_ausente",
                           "cita_no_literal", "relacion_extremo_inexistente"}
                self.assertEqual({i["code"] for i in result["issues"]}, codigos)
                for record in logs.records:
                    self.assertEqual(set(record.cu04), {"ejecucion", "fase", "ordinal", "codigo"})
                    self.assertEqual(record.cu04["ordinal"], 2)
                    self.assertEqual(record.cu04["ejecucion"], result["issues"][0]["diagnosticId"])
                    self.assertIsNone(record.exc_info)
                for marcador in marcadores:
                    self.assertNotIn(marcador, str((result, review, logs.records)))


class TransporteOllamaTest(unittest.TestCase):
    def test_loopback_fijo_rechaza_redireccion_sin_seguirla(self):
        with patch("src.cu04.ollama.HTTPConnection") as conexion:
            conexion.return_value.getresponse.return_value.status = 307
            with self.assertRaisesRegex(ErrorOllama, "no admite"):
                ClienteOllama().modelos()
            conexion.assert_called_once_with("127.0.0.1", 11434, timeout=2)
            conexion.return_value.request.assert_called_once_with("GET", "/api/tags", body=None, headers={})

    def test_omite_tags_cloud_y_bloquea_alias_remoto_antes_del_chat(self):
        doble = OllamaDoble()
        doble.modelos += ["remoto:cloud", "remoto:7b-cloud"]
        cliente = ClienteOllama(doble)
        self.assertEqual(cliente.modelos(), ["clinico:4b", "clinico:8b"])
        doble.detalles["remote_host"] = "destino-externo.invalido"
        with self.assertRaisesRegex(ErrorOllama, "no admite"):
            cliente.comprobar_modelo("clinico:4b")
        self.assertEqual(doble.chats, [])

    def test_identificadores_cortos_no_acreditan_cobertura_por_si_solos(self):
        import fitz

        def responder(payload):
            datos = json.loads(payload["messages"][1]["content"])
            bloques = datos["bloques"]
            self.assertEqual(len(bloques), 55)
            cobertura = [b["referencia"] for b in bloques[:-1]]
            if declarar_parcial:
                parciales = ["55"]
            else:
                parciales = []
            return {"done": True, "done_reason": "stop", "prompt_eval_count": 700, "eval_count": 220,
                    "message": {"content": json.dumps({
                        "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
                        "bloques_evaluados": cobertura, "bloques_parciales": parciales,
                        "menciones": [{
                            "id": "M1", "rol": "contextual", "sujeto": "paciente", "polaridad": "afirmada",
                            "valor": "Quimioterapia", "evidencias": [{
                                "referencia": "55", "fragmento": bloques[-1]["texto"], "aporta": ["mencion"],
                            }, {
                                "referencia": "ID_INVENTADO", "fragmento": "TEXTO_PRIVADO", "aporta": ["contexto"],
                            }],
                        }],
                    })}}

        with tempfile.TemporaryDirectory() as carpeta:
            pdf = Path(carpeta) / "nombre_privado.pdf"
            with fitz.open() as documento:
                pagina = documento.new_page(height=1600)
                for indice in range(55):
                    pagina.insert_text((50, 30 + indice * 27), f"Nota sintética {indice + 1}.")
                documento.save(pdf)
            for declarar_parcial in (False, True):
                with self.subTest(declarar_parcial=declarar_parcial):
                    doble = OllamaDoble()
                    doble.respuesta = responder
                    config = ConfiguracionLLM("clinico:4b", modo="documentos_locales")
                    motor = AdaptadorLLM(config, ClienteOllama(doble))
                    with self.assertLogs("cu04.inferencia.metricas", level="INFO") as logs:
                        recorrido = ejecutar(
                            [pdf], Path(__file__).parent / "fixtures" / "onco_309_342_367.json",
                            True, motor=motor, field_ids=frozenset({"tipo_de_tratamiento1"}),
                        )
                    resultado, = recorrido.clinica.resultados
                    self.assertEqual(len(resultado.menciones), int(declarar_parcial))
                    self.assertEqual(len(resultado.pistas_revision), int(not declarar_parcial))
                    if declarar_parcial:
                        evidencia, = resultado.menciones[0].evidencias
                        self.assertEqual(evidencia.referencia.elemento_id, "B55")
                    registro = logs.records[0].cu04
                    self.assertEqual(set(registro), {
                        "lote", "ordinal", "bloques_disponibles", "bloques_enviados", "bloques_examinados",
                        "bloques_parciales", "limite_documental", "tokens_entrada", "tokens_salida",
                        "limite_runtime", "menciones_recibidas", "menciones_validas", "menciones_descartadas", "pistas_revision",
                        "desenlace", "codigos",
                    })
                    self.assertEqual(registro["bloques_examinados"], 54)
                    self.assertEqual(registro["bloques_parciales"], int(declarar_parcial))
                    self.assertEqual(registro["menciones_descartadas"], int(not declarar_parcial))
                    self.assertEqual(registro["pistas_revision"], int(not declarar_parcial))
                    self.assertEqual((registro["tokens_entrada"], registro["tokens_salida"]), (700, 220))
                    self.assertEqual(registro["codigos"], ["evidencia_referencia_no_examinada"])
                    for marcador in ("ID_INVENTADO", "TEXTO_PRIVADO", "nombre_privado", "Nota sintética"):
                        self.assertNotIn(marcador, str(logs.output))

    def test_timeout_truncamiento_json_invalido_y_cita_fabricada(self):
        fixtures = Path(__file__).parent / "fixtures"
        pdf = fixtures / "onco_digital_seguimiento.pdf"
        conf = fixtures / "onco_309_342_367.json"

        def fake_cite(payload):
            datos = json.loads(payload["messages"][1]["content"])
            ref = datos["bloques"][0]["referencia"]
            contenido = {
                "variable_id": datos["variable"]["id"], "desenlace_busqueda": "terminada",
                "bloques_evaluados": [b["referencia"] for b in datos["bloques"]],
                "menciones": [{
                    "id": "M1", "rol": "candidato", "sujeto": "paciente", "polaridad": "afirmada",
                    "valor": "Sólido", "evidencias": [{
                        "referencia": ref, "fragmento": "Cita sintética fabricada", "aporta": ["mencion"],
                    }],
                }],
            }
            return {"done": True, "done_reason": "stop", "message": {"content": json.dumps(contenido)}}

        def timeout(_):
            raise ErrorOllama("ollama_timeout")

        for responder, esperado in (
            (timeout, "fallida"),
            (lambda _: {"done": True, "done_reason": "length", "message": {"content": "texto cortado"}}, "truncada"),
            (lambda _: {"done": True, "done_reason": "stop", "message": {"content": "texto inválido"}}, "fallida"),
            (fake_cite, "interrumpida"),
        ):
            with self.subTest(desenlace=esperado):
                doble = OllamaDoble()
                doble.respuesta = responder
                motor = AdaptadorLLM(ConfiguracionLLM("clinico:4b"), ClienteOllama(doble))
                recorrido = ejecutar([pdf], conf, True, motor=motor)
                for resultado in recorrido.clinica.resultados:
                    self.assertEqual(resultado.cobertura.desenlace_busqueda, esperado)
                    self.assertEqual(resultado.estado, "ambiguo_o_insuficiente")
                    self.assertNotIn("texto inválido", resultado.motivo)
                    if responder is timeout:
                        self.assertIn("tiempo de espera", resultado.motivo)

    def test_contadores_ollama_distinguen_limites_de_contexto_y_salida(self):
        solicitud = SolicitudInferencia("Texto sintético", "{}", {})
        config = ConfiguracionLLM("clinico:4b")
        for motivo, tokens_entrada, limite in (
            ("stop", 700, None),
            ("stop", config.max_tokens_contexto, "contexto"),
            ("length", 700, "salida"),
        ):
            with self.subTest(limite=limite):
                doble = OllamaDoble()
                doble.respuesta = lambda _: {
                    "done": True, "done_reason": motivo, "message": {"content": "{}"},
                    "prompt_eval_count": tokens_entrada, "eval_count": 220,
                }
                respuesta = ClienteOllama(doble).inferir(solicitud, config)
                self.assertEqual(respuesta.limite, limite)
                self.assertEqual(respuesta.tokens_entrada, tokens_entrada)
                self.assertEqual(respuesta.tokens_salida, 220)
                self.assertEqual(respuesta.desenlace, "truncada" if limite else "terminada")

    def test_solo_un_booleano_positivo_del_daemon_autoriza_un_envio(self):
        doble = OllamaDoble()
        cliente = ClienteOllama(doble)
        solicitud = SolicitudInferencia(
            "Cita literalmente", '{"variable":{"id":"alfa"},"bloques":[],"texto":"Texto sintético"}', {},
        )
        config = ConfiguracionLLM("clinico:4b")
        for respuesta, codigo in (
            ({"cloud": {"disabled": False}}, "ollama_cloud_enabled"),
            ({"cloud": {"disabled": "true"}}, "ollama_cloud_unverified"),
            ({"cloud": {"disabled": 1}}, "ollama_cloud_unverified"),
            ({"disabled": True}, "ollama_cloud_unverified"),
            ({"cloud": {"source": "env"}}, "ollama_cloud_unverified"),
            (ErrorOllama("ollama_unsupported"), "ollama_cloud_unverified"),
            (ErrorOllama("ollama_timeout"), "ollama_cloud_unverified"),
        ):
            with self.subTest(respuesta=respuesta):
                doble.estado_cloud = respuesta
                doble.peticiones.clear()
                with patch.dict("os.environ", {"OLLAMA_NO_CLOUD": "1"}):
                    with self.assertRaises(ErrorOllama) as error:
                        cliente.inferir(solicitud, config)
                self.assertEqual(error.exception.codigo, codigo)
                self.assertIn(("/api/status", None, 2), doble.peticiones)
                self.assertEqual(doble.chats, [])
                self.assertNotIn("Texto sintético", repr(doble.peticiones))

    def test_desactiva_think_solo_si_el_modelo_declara_thinking(self):
        doble = OllamaDoble()
        cliente = ClienteOllama(doble)
        solicitud = SolicitudInferencia("Cita literalmente", '{"variable": {"id": "alfa"}, "bloques": []}', {})
        config = ConfiguracionLLM("clinico:4b")
        cliente.inferir(solicitud, config)
        self.assertNotIn("think", doble.chats[-1])
        doble.detalles["capabilities"].append("thinking")
        cliente.inferir(solicitud, config)
        self.assertIs(doble.chats[-1]["think"], False)

    def test_retencion_y_limites_configurables_sin_reutilizar_aprobacion_cloud(self):
        doble = OllamaDoble()
        cliente = ClienteOllama(doble, retencion_segundos=90)
        solicitud = SolicitudInferencia("Cita literalmente", '{"variable": {"id": "alfa"}, "bloques": []}', {})
        config = ConfiguracionLLM("clinico:4b", max_tokens_contexto=4096, max_tokens_salida=1024, timeout_segundos=85)
        doble.estado_cloud = {"cloud": {"disabled": True}}
        primera = cliente.inferir(solicitud, config)
        self.assertEqual(primera.desenlace, "terminada")
        self.assertEqual([peticion[0] for peticion in doble.peticiones][-2:], ["/api/status", "/api/chat"])
        self.assertEqual(doble.chats[0]["keep_alive"], 90)
        self.assertEqual(doble.chats[0]["options"], {"temperature": 0, "num_ctx": 4096, "num_predict": 1024})
        self.assertEqual(doble.peticiones[-1][2], 85)

        doble.estado_cloud = {"cloud": {"disabled": False}}
        with self.assertRaisesRegex(ErrorOllama, "nube activada"):
            cliente.inferir(solicitud, config)
        self.assertEqual(len(doble.chats), 1)
